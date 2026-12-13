# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""IOmeter as the source of the meter values (#740): a fake Bridge with the documented /v1/reading, the midnight
interpolation and the sync job."""

import json
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from openampere.config import validate
from openampere.gridmeter import GridMeter, ProviderError
from openampere.gridmeter.iometer import IOmeter, parse_reading
from openampere.runtime import Runtime
from openampere.storage import Storage

TZ = ZoneInfo("Europe/Berlin")


def answer(moment: datetime, import_wh: float | None = None, export_wh: float | None = None) -> dict:
    registers = [{"obis": "01-00:10.07.00*ff", "value": 179.29, "unit": "W"}]
    if import_wh is not None:
        registers.append({"obis": "01-00:01.08.00*ff", "value": import_wh, "unit": "Wh"})
    if export_wh is not None:
        registers.append({"obis": "01-00:02.08.00*ff", "value": export_wh, "unit": "Wh"})
    stamp = moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"__typename": "iometer.reading.v1", "installationId": "x",
            "meter": {"number": "1XYZ0000000001", "reading": {"time": stamp, "registers": registers}}}


class Bridge:
    """Fake IOmeter Bridge on 127.0.0.1: answers /v1/reading with `self.reading`, or with `self.status`."""

    def __init__(self) -> None:
        self.reading: dict = answer(datetime(2026, 6, 1, 12, tzinfo=TZ), 1000, 0)
        self.status = 200
        self.paths: list[str] = []
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                bridge.paths.append(self.path)
                body = json.dumps(bridge.reading).encode() if bridge.status == 200 else b"server busy"
                self.send_response(bridge.status if self.path == "/v1/reading" else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def client(self) -> IOmeter:
        meter = IOmeter("127.0.0.1", port=self.port)
        meter.tz = TZ
        stamp = self.reading["meter"]["reading"]["time"].replace("Z", "+00:00")
        meter.now = datetime.fromisoformat(stamp).timestamp() + 60  # a minute after the reading
        return meter


@pytest.fixture
def bridge():
    b = Bridge()
    yield b
    b.server.shutdown()
    b.server.server_close()


def test_parse_reading_takes_the_counters_in_wh():
    body = json.dumps(answer(datetime(2026, 6, 1, 12, tzinfo=TZ), 6279091, 312500)).encode()
    moment, counters = parse_reading(body)
    assert moment == datetime(2026, 6, 1, 10, tzinfo=timezone.utc)
    assert counters == {"import": 6279091.0, "export": 312500.0}


def test_parse_reading_converts_kwh_and_skips_what_is_missing():
    data = answer(datetime(2026, 6, 1, 12, tzinfo=TZ))
    data["meter"]["reading"]["registers"].append({"obis": "01-00:01.08.00*FF", "value": 6279.091, "unit": "kWh"})
    data["meter"]["reading"]["registers"].append({"obis": "01-00:02.08.00*ff", "value": "x", "unit": "Wh"})
    _, counters = parse_reading(json.dumps(data).encode())
    assert counters == {"import": pytest.approx(6279091.0)}


@pytest.mark.parametrize("body", [b"not json", b"{}", json.dumps({"meter": {"reading": {"time": "2026-06-01T10:00:00"}}}).encode()])
def test_parse_reading_refuses_an_unexpected_answer(body):
    with pytest.raises(ProviderError):
        parse_reading(body)


def test_meters_lists_the_counters_the_meter_sends(bridge):
    meters = bridge.client().meters()
    assert [(m.id, m.kinds) for m in meters] == [("meter", ["import", "export"])]
    assert bridge.paths == ["/v1/reading"]
    bridge.reading = answer(datetime(2026, 6, 1, 12, 5, tzinfo=TZ), 1000)
    assert bridge.client().meters()[0].kinds == ["import"]


def test_a_reading_that_stops_moving_is_an_error(bridge):
    meter = bridge.client()
    meter.meters()
    meter.now += 2 * 3600  # the Bridge still answers with the same reading two hours later
    with pytest.raises(ProviderError, match="keinen neuen Zählerstand"):
        meter.meters()


def test_a_bridge_clock_that_jumps_back_skips_no_reading(bridge):
    """#747: a new reading counts by its changed time, and is recorded at OpenAmpere's time."""
    meter = bridge.client()
    meter.meters()
    meter.now += 300
    bridge.reading = answer(datetime(2026, 5, 1, 8, tzinfo=TZ), 1500, 0)  # the Bridge's clock jumped a month back
    meter.meters()
    assert meter.state["last"]["import"][1] == 1500
    assert datetime.fromisoformat(meter.state["last"]["import"][0]).timestamp() == meter.now


def test_a_bridge_clock_that_is_off_is_no_error(bridge):
    """#747: only a reading that stops moving by OpenAmpere's clock counts, not the Bridge's time against ours."""
    meter = bridge.client()
    meter.now += 5 * 3600  # the Bridge's clock is five hours behind
    meter.meters()
    meter.now += 300
    bridge.reading = answer(datetime(2026, 6, 1, 12, 5, tzinfo=TZ), 1000)  # moves on, still five hours behind
    assert meter.meters()[0].kinds == ["import"]


def test_a_reading_without_counters_is_an_error(bridge):
    bridge.reading = answer(datetime(2026, 6, 1, 12, tzinfo=TZ))
    with pytest.raises(ProviderError, match="keinen Zählerstand"):
        bridge.client().meters()


@pytest.mark.parametrize(("status", "text"), [(503, "ausgelastet"), (408, "ausgelastet"), (500, "Fehler 500")])
def test_error_answers(bridge, status, text):
    bridge.status = status
    with pytest.raises(ProviderError, match=text):
        bridge.client().meters()


def test_an_unreachable_bridge():
    with pytest.raises(ProviderError, match="nicht erreichbar"):
        IOmeter("127.0.0.1", port=1).meters()


def test_only_a_device_in_the_home_network(monkeypatch):
    monkeypatch.setattr("openampere.gridmeter.iometer.in_home_network", lambda host: False)
    with pytest.raises(ProviderError, match="Heimnetz"):
        IOmeter("example.org").meters()


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 6, day, hour, minute, tzinfo=TZ)


def test_midnight_is_interpolated_between_two_readings():
    meter = IOmeter("x")
    meter.tz = TZ
    meter.record(at(1, 23, 50), {"import": 1000.0, "export": 500.0})
    meter.record(at(2, 0, 10), {"import": 1200.0, "export": 500.0})  # 100 Wh up to midnight
    meter.record(at(2, 23, 55), {"import": 9100.0, "export": 2500.0})
    meter.record(at(3, 0, 5), {"import": 9300.0, "export": 2500.0})
    assert meter.state["midnights"]["import"] == {"2026-06-02": 1100.0, "2026-06-03": 9200.0}
    found = meter.daily(None, "import", date(2026, 6, 1), date(2026, 6, 4))
    assert found == {"2026-06-02": 8.1}  # 1 June and 3 June lack one of their midnights
    assert meter.daily(None, "export", date(2026, 6, 1), date(2026, 6, 4)) == {"2026-06-02": 2.0}


def test_a_gap_around_midnight_leaves_the_day_unknown():
    meter = IOmeter("x")
    meter.tz = TZ
    meter.record(at(1, 22), {"import": 1000.0})
    meter.record(at(2, 1, 30), {"import": 1500.0})  # OpenAmpere was off for 3.5 hours
    assert meter.state["midnights"]["import"] == {}


def test_the_same_reading_twice_and_a_new_meter():
    meter = IOmeter("x")
    meter.tz = TZ
    meter.record(at(1, 23, 55), {"import": 1000.0})
    meter.record(at(1, 23, 55), {"import": 1000.0})
    meter.record(at(2, 0, 5), {"import": 50.0})  # lower: a new meter, no midnight across the change
    assert meter.state["midnights"]["import"] == {}
    assert meter.state["last"]["import"][1] == 50.0


def test_old_midnights_are_dropped():
    meter = IOmeter("x")
    meter.tz = TZ
    meter.state = {"midnights": {"import": {"2024-01-01": 1.0}}, "last": {}}
    meter.record(at(1, 12), {"import": 1000.0})
    assert meter.state["midnights"]["import"] == {}


def test_address_must_be_a_host():
    assert validate({"meter.host": " 192.168.178.50 "})["meter.host"] == "192.168.178.50"
    with pytest.raises(ValueError, match="ohne http://"):
        validate({"meter.host": "http://192.168.178.50/v1"})


async def test_sync_reads_every_five_minutes_and_keeps_the_midnights(tmp_path, bridge):
    rt = Runtime({}, Storage(tmp_path / "t.db"))
    rt.config.meter.provider, rt.config.meter.host = "iometer", "127.0.0.1"

    class FakeIOmeter(IOmeter):
        @classmethod
        def create(cls, cfg):
            return cls(cfg.host, port=bridge.port)

    grid = GridMeter(rt, {"iometer": FakeIOmeter})
    assert grid.configured
    start = at(1, 23, 50).timestamp()
    bridge.reading = answer(at(1, 23, 50), 1000, 0)
    await grid.sync(now=start)
    assert grid.error is None and grid.active_ids() == ["iometer:meter"]
    bridge.reading = answer(at(2, 0, 10), 1200, 0)
    await grid.sync(now=start + 60)  # too early: no new request
    assert len(bridge.paths) == 1
    await grid.sync(now=start + 20 * 60)
    assert rt.storage.get_meta("grid_meter_state_iometer")["midnights"]["import"] == {"2026-06-02": 1100.0}

    grid = GridMeter(rt, {"iometer": FakeIOmeter})  # after a restart: the stored midnights count on
    bridge.reading = answer(at(2, 23, 55), 9100, 0)
    await grid.sync(now=start + 24 * 3600)
    bridge.reading = answer(at(3, 0, 5), 9300, 0)
    await grid.sync(now=start + 24 * 3600 + 600)
    # recorded at OpenAmpere's time (23:50 and 0:00), not the Bridge's (#747): the counter at midnight is 9300
    assert rt.storage.meter_days("import", "2026-06-01", "2026-06-04", ["iometer:meter"]) == {"2026-06-02": 8.2}

    bridge.status = 503
    await grid.sync(now=start + 24 * 3600 + 1200)
    assert "ausgelastet" in grid.error
    assert grid.view()["providers"][-1]["login"] == "host"


def test_not_configured_without_an_address(tmp_path):
    rt = Runtime({}, Storage(tmp_path / "t.db"))
    rt.config.meter.provider = "iometer"
    assert not GridMeter(rt).configured


def test_the_app_shows_the_error_in_its_language(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from conftest import login
    from openampere import i18n
    from openampere.api import create_app

    monkeypatch.setattr("openampere.gridmeter.iometer.in_home_network", lambda host: False)
    rt = Runtime({}, Storage(tmp_path / "t.db"))
    rt.config.meter.provider, rt.config.meter.host = "iometer", "meter.example.org"
    web = login(TestClient(create_app(rt), base_url="https://testserver"))
    answer = web.post("/api/gridmeter/sync", headers={"x-openampere": "1", i18n.HEADER: "en"}).json()
    assert answer["error"] == ("The IOmeter must be in the home network. Please enter its IP address in the home "
                               "network.")
    assert "Heimnetz" in web.get("/api/gridmeter").json()["error"]  # German without the header
    rt.storage.close()
