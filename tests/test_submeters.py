# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Measuring devices (#751): a Shelly energy meter in front of a heat pump, only read, never switched."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from openampere import submeters as submeters_module
from openampere.api import create_app
from openampere.consumers import State, SurplusControl
from openampere.devices import Devices
from openampere.evcc import Evcc
from openampere.runtime import Runtime
from openampere.storage import Storage
from openampere.submeters import STALE_S, SubMeter, SubMeters, parse_power, read_power, status_url, validate

from conftest import login

EM = {"id": 0, "a_act_power": 700.1, "b_act_power": 650.0, "c_act_power": 650.0, "total_act_power": 2000.1}
EM1 = {"id": 1, "current": 2.1, "voltage": 231.0, "act_power": 480.5}

# first generation (#778): made-up values in the form of Shelly's documentation
GEN1_3EM = {"relays": [{"ison": False}], "emeters": [{"power": 700.5, "is_valid": True}, {"power": 650.0, "is_valid": True},
            {"power": 649.5, "is_valid": True}], "total_power": 2000.0, "fs_mounted": True}
GEN1_CHANNEL = {"power": 650.0, "pf": 0.98, "current": 2.8, "voltage": 231.0, "is_valid": True, "total": 1000.0,
                "total_returned": 0.0}


class FakeShelly(BaseHTTPRequestHandler):
    paths: list[str] = []
    status = 200
    answers: dict[str, dict] = {}

    def do_GET(self):  # noqa: N802 - name given by BaseHTTPRequestHandler
        FakeShelly.paths.append(self.path)
        body = json.dumps(FakeShelly.answers.get(self.path, {"code": -105, "message": "not found"})).encode()
        self.send_response(FakeShelly.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def shelly(monkeypatch):
    FakeShelly.paths, FakeShelly.status = [], 200
    FakeShelly.answers = {"/rpc/EM.GetStatus?id=0": EM, "/rpc/EM1.GetStatus?id=1": EM1}
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeShelly)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    real = status_url
    # a Shelly answers on port 80; the fake on a free port of this machine
    monkeypatch.setattr(submeters_module, "status_url", lambda m: real(m).replace(f"//{m.host}/", f"//{m.host}:{port}/"))
    yield FakeShelly
    server.shutdown()


def meter(**kw) -> SubMeter:
    return validate([{"name": "Wärmepumpe", "host": "127.0.0.1", **kw}])[0]


def test_validate_checks_name_address_kind_and_channel():
    m = meter(channel="1", kind="shelly_em1", heat_pump=False)
    assert (m.name, m.channel, m.kind, m.heat_pump, m.enabled) == ("Wärmepumpe", 1, "shelly_em1", False, True)
    for bad, text in (({"name": " "}, "Namen"), ({"host": "192.168.1.5/rpc"}, "IP-Adresse"),
                      ({"host": "a b"}, "IP-Adresse"), ({"kind": "shelly2"}, "Unbekannte Art"),
                      ({"channel": 3}, "Kanal"), ({"channel": "x"}, "Ungültige")):
        with pytest.raises(ValueError, match=text):
            validate([{"name": "WP", "host": "192.168.1.5", **bad}])
    with pytest.raises(ValueError, match="Höchstens"):
        validate([{"name": f"M{i}", "host": "192.168.1.5"} for i in range(9)])
    with pytest.raises(ValueError, match="Ungültige"):
        validate([{"name": "A", "host": "h", "id": "x"}, {"name": "B", "host": "h", "id": "x"}])
    with pytest.raises(ValueError):
        validate({"name": "not a list"})


def test_the_address_names_the_status_of_the_chosen_component():
    assert status_url(meter()) == "http://127.0.0.1/rpc/EM.GetStatus?id=0"
    assert status_url(meter(kind="shelly_em1", channel=2)) == "http://127.0.0.1/rpc/EM1.GetStatus?id=2"


def test_parse_power_takes_the_total_and_refuses_what_is_no_power():
    assert parse_power(meter(), json.dumps(EM).encode()) == pytest.approx(2000.1)
    assert parse_power(meter(kind="shelly_em1"), json.dumps(EM1).encode()) == pytest.approx(480.5)
    with pytest.raises(ValueError, match="Einphasig"):  # an EM1 answer read as EM: says what to try
        parse_power(meter(), json.dumps(EM1).encode())
    with pytest.raises(ValueError, match="Dreiphasig"):
        parse_power(meter(kind="shelly_em1"), b"not json")
    for value in (None, True, "12", 1e9, float("nan")):
        with pytest.raises(ValueError, match="gültigen Wert"):
            parse_power(meter(), json.dumps({"total_act_power": value}).encode())


def test_reads_both_profiles_and_never_writes(shelly):
    assert read_power(meter()) == pytest.approx(2000.1)
    assert read_power(meter(kind="shelly_em1", channel=1)) == pytest.approx(480.5)
    assert shelly.paths == ["/rpc/EM.GetStatus?id=0", "/rpc/EM1.GetStatus?id=1"]  # status only, no Set


def test_errors_say_what_happened_without_the_address(shelly):
    shelly.status = 500
    with pytest.raises(ValueError, match="HTTP-Status 500"):
        read_power(meter())
    with pytest.raises(ValueError, match="nicht erreichbar") as err:
        read_power(meter(host="127.0.0.2"))  # nothing listens there
    assert "127.0.0.2" not in str(err.value)


def test_reads_a_first_generation_3em_and_one_of_its_channels(shelly):
    """#778: the first generation has no RPC API."""
    shelly.answers = {"/status": GEN1_3EM, "/emeter/1": GEN1_CHANNEL}
    assert read_power(meter(kind="shelly_3em_gen1", channel=2)) == pytest.approx(2000.0)  # the channel does not matter
    assert read_power(meter(kind="shelly_emeter_gen1", channel=1)) == pytest.approx(650.0)
    assert shelly.paths == ["/status", "/emeter/1"]  # never reset_totals


def test_a_first_generation_shelly_that_does_not_measure_is_an_error():
    total, channel = meter(kind="shelly_3em_gen1"), meter(kind="shelly_emeter_gen1")
    broken = {**GEN1_3EM, "emeters": [*GEN1_3EM["emeters"][:2], {"power": 0, "is_valid": False}]}
    for m, answer in ((total, broken), (channel, {**GEN1_CHANNEL, "is_valid": False})):
        with pytest.raises(ValueError, match="Messkanäle"):
            parse_power(m, json.dumps(answer).encode())
    assert parse_power(total, json.dumps({"total_power": 12.5}).encode()) == 12.5  # without the list of channels
    for m, answer in ((total, GEN1_CHANNEL), (channel, GEN1_3EM), (channel, [])):  # a Shelly EM has no total_power
        with pytest.raises(ValueError, match="Messart und den Kanal"):
            parse_power(m, json.dumps(answer).encode())
    with pytest.raises(ValueError, match="gültigen Wert"):
        parse_power(total, json.dumps({"total_power": None, "emeters": "x"}).encode())


def test_a_device_that_does_not_know_the_request_points_to_the_first_generation(shelly):
    """#778: a Shelly 3EM of the first generation answers the request of the newer ones with HTTP 404."""
    shelly.status = 404
    for kind in ("shelly_em", "shelly_em1"):
        with pytest.raises(ValueError, match="eigene Einträge"):
            read_power(meter(kind=kind))
    for kind in ("shelly_3em_gen1", "shelly_emeter_gen1"):  # already chosen: a newer Shelly or a missing channel
        with pytest.raises(ValueError, match="nur die Kanäle 0 und 1, neuere Shelly"):
            read_power(meter(kind=kind, channel=2))


async def test_a_meter_that_fails_counts_0_w_and_shows_why(tmp_path, shelly):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    meters = SubMeters(runtime)
    meters.save([{"name": "Wärmepumpe", "host": "127.0.0.1"}, {"name": "Sauna", "host": "127.0.0.1", "channel": 1,
                  "kind": "shelly_em1", "heat_pump": False}, {"name": "Aus", "host": "127.0.0.1", "enabled": False}])
    await meters.refresh()
    live = meters.live()
    assert [(d["name"], d["kind"], d["power_w"], d["error"]) for d in live] == [
        ("Wärmepumpe", "heat_pump", pytest.approx(2000.1), None), ("Sauna", "switch", pytest.approx(480.5), None)]
    assert len(shelly.paths) == 2  # a disabled meter is not read

    shelly.status = 503
    await meters.refresh()
    pump = meters.live()[0]
    assert pump["power_w"] == 0.0 and "HTTP-Status 503" in pump["error"]  # no old value

    shelly.status = 200
    shelly.answers["/rpc/EM.GetStatus?id=0"] = {**EM, "total_act_power": -35.0}  # fed backwards: counts 0 W
    await meters.refresh()
    assert meters.live()[0]["power_w"] == 0.0

    shelly.answers["/rpc/EM.GetStatus?id=0"] = EM
    await meters.refresh(now=time.time() - STALE_S - 1)  # the loop stalled since: the reading is too old
    assert meters.live()[0]["power_w"] == 0.0
    runtime.storage.close()


async def test_a_measured_device_joins_the_device_list_and_its_history(tmp_path, shelly):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    evcc = Evcc(runtime)
    meters = SubMeters(runtime)
    meters.save([{"name": "Wärmepumpe", "host": "127.0.0.1", "id": "wp"}])
    devices = Devices(runtime, SurplusControl(runtime, evcc), evcc, submeters=meters)
    await meters.refresh()
    assert devices.live_power() == {"m:wp": pytest.approx(2000.1)}
    assert [(d["key"], d["source"], d["override"]) for d in devices.live()] == [("m:wp", "meter", None)]
    now = time.time()
    devices.record(now)
    devices.record(now + 60)
    history = devices.power(now - 60, now + 120, step=60)
    assert history["devices"] == [{"key": "m:wp", "name": "Wärmepumpe", "kind": "heat_pump"}]
    assert devices._order("m:wp") > devices._order("c:any")  # after OpenAmpere's own devices
    runtime.storage.set_meta("consumers", [{"name": "Heizstab", "kind": "shelly2", "host": "192.168.1.9", "id": "rod"}])
    assert [d["key"] for d in devices.live()] == ["m:wp", "c:rod"]  # measured first: the energy flow shows a few only
    runtime.storage.close()


async def test_a_meter_linked_to_the_relay_of_the_heat_pump_counts_once(tmp_path, shelly):
    """#752: the SG Ready relay (entered 2000 W) and the meter in front of the same heat pump: one device, measured."""
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    evcc = Evcc(runtime)
    surplus = SurplusControl(runtime, evcc)
    runtime.storage.set_meta("consumers", [{"name": "WP-Relais", "kind": "shelly2", "host": "192.168.1.9", "id": "relay",
                                            "power_w": 2000}])
    surplus.states["relay"] = State(on=True)
    meters = SubMeters(runtime)
    meters.save([{"name": "Wärmepumpe", "host": "127.0.0.1", "id": "wp", "consumer": "relay"}])
    devices = Devices(runtime, surplus, evcc, submeters=meters)
    assert devices.live_power() == {"c:relay": 2000.0}  # no reading yet: the entered power
    await meters.refresh()
    assert devices.live_power() == {"c:relay": pytest.approx(2000.1)}  # measured, and the meter not listed again
    assert [d["key"] for d in devices.live()] == ["c:relay"]
    shelly.status = 503
    await meters.refresh()
    relay = devices.live()[0]
    assert relay["power_w"] == 2000.0 and "HTTP-Status 503" in relay["error"]  # entered power again, and why
    shelly.status = 200
    await meters.refresh()
    runtime.storage.set_meta("consumers", [{"name": "WP-Relais", "kind": "shelly2", "host": "192.168.1.9", "id": "relay",
                                            "power_w": 2000, "enabled": False}])
    assert devices.live_power() == {"m:wp": pytest.approx(2000.1)}  # the relay disabled: the meter shows it
    runtime.storage.set_meta("consumers", [])  # the relay removed: the meter shows the device on its own
    assert devices.live_power() == {"m:wp": pytest.approx(2000.1)}
    runtime.storage.close()


def test_the_app_sets_up_and_checks_a_meter(tmp_path, shelly):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    client = TestClient(create_app(runtime))
    assert client.get("/api/submeters").json() == {"meters": []}
    body = {"meters": [{"name": "Wärmepumpe", "host": "127.0.0.1"}]}
    assert client.put("/api/submeters", json=body).status_code in (401, 403)  # a change needs a login
    login(client)
    saved = client.put("/api/submeters", json=body).json()["meters"]
    assert [(m["name"], m["kind"], m["reading"]["power_w"]) for m in saved] == [("Wärmepumpe", "shelly_em", None)]
    bad = client.put("/api/submeters", json={"meters": [{"name": "WP", "host": "x/y"}]})
    assert bad.status_code == 400 and "IP-Adresse" in bad.json()["detail"]
    assert client.post("/api/submeters/test", json={"name": "WP", "host": "127.0.0.1"}).json() == {
        "power_w": pytest.approx(2000.1)}
    shelly.status = 401
    locked = client.post("/api/submeters/test", json={"name": "WP", "host": "127.0.0.1"})
    assert locked.status_code == 400 and "Passwortschutz" in locked.json()["detail"]
    shelly.status = 500
    failed = client.post("/api/submeters/test", json={"name": "WP", "host": "127.0.0.1"})
    assert failed.status_code == 400 and "HTTP-Status 500" in failed.json()["detail"]
    assert client.put("/api/submeters", json={"meters": []}).json() == {"meters": []}
    runtime.storage.close()


def test_a_broken_stored_meter_is_left_out(tmp_path):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.storage.set_meta("submeters", [{"name": "", "host": "x"}, {"name": "WP", "host": "192.168.1.5"}])
    assert [m.name for m in SubMeters(runtime).meters] == ["WP"]
    runtime.storage.set_meta("submeters", {"not": "a list"})
    assert SubMeters(runtime).meters == []
    runtime.storage.close()
