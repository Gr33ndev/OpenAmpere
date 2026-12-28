# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
import asyncio
import re
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from openampere.api import create_app
from openampere.config import build_config, validate
from openampere.drivers.foxess.registers import H3_NEW
from openampere.runtime import Runtime
from openampere.simulator import SimulatedInverter
from openampere.storage import Storage
from waiting import TIMEOUT_S, wait_for


def test_precedence_and_locking(monkeypatch):
    monkeypatch.setenv("OPENAMPERE_INVERTER_PORT", "1502")
    config, locked = build_config({"inverter": {"host": "a", "port": 1}}, {"inverter.host": "b", "inverter.port": 2})
    assert config.inverter.host == "b"  # saved settings beat the file
    assert config.inverter.port == 1502  # environment beats everything
    assert locked == {"inverter.port"}


def test_validate():
    assert validate({"inverter.port": "502", "control.enabled": "true"}) == {"inverter.port": 502, "control.enabled": True}
    for bad in ({"inverter.port": 70000}, {"inverter.register_map": "x"}, {"storage.path": "/etc"}):
        with pytest.raises(ValueError):
            validate(bad)


async def start_sim():
    sim = SimulatedInverter(H3_NEW, "H3-10.0-Smart", "SN1", strict_function=False, max_connections=3)
    sim.energy.step(datetime(2026, 6, 21, 13, 0), 600)
    sim.update_registers()
    server = await asyncio.start_server(sim.serve_client, "127.0.0.1", 0)
    return sim, server, server.sockets[0].getsockname()[1]


async def wait_connected(runtime, seconds=TIMEOUT_S, cleanup=None):
    """cleanup: for a caller outside its try/finally, so a timeout never leaves the collector running (#668)."""
    for _ in range(int(seconds * 10)):
        if runtime.collector.connected and runtime.collector.latest:
            return
        await asyncio.sleep(0.1)
    error = runtime.collector.last_error
    if cleanup is not None:
        await cleanup()
    raise AssertionError(f"not connected: {error}")


async def test_settings_reconnect_and_battery_control(tmp_path):
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await _reconnect_and_control(runtime, sim, port)
        finally:
            await runtime.collector.stop()


async def _reconnect_and_control(runtime, sim, port):
    """Body of test_settings_reconnect_and_battery_control (collector is stopped by the caller)."""
    assert not runtime.collector.configured
    await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2})
    await wait_connected(runtime)
    assert runtime.storage.get_settings()["inverter.host"] == "127.0.0.1"

    from openampere.control import BatteryControl, ControlDisabled
    battery = BatteryControl(runtime)
    assert (await battery.read())["work_mode"] == "self_use"
    with pytest.raises(ControlDisabled):
        await battery.write({"min_soc_on_grid": 30})

    await runtime.update_settings({"control.enabled": True})  # dry run stays on by default
    result = await battery.write({"min_soc_on_grid": 30})
    assert result["dry_run"] and sim.energy.min_soc_on_grid == 10

    await runtime.update_settings({"control.dry_run": False})
    result = await battery.write({"min_soc_on_grid": 30, "work_mode": "backup"})
    assert result["result"] == "ok"
    assert sim.energy.min_soc_on_grid == 30 and sim.energy.work_mode.value == "backup"
    with pytest.raises(ValueError):
        await battery.write({"max_soc": 25})  # below the reserve
    log = [e for e in runtime.storage.control_log() if e["action"] == "battery_settings"]
    assert [e["dry_run"] for e in log] == [False, True]

    # the battery may be emptied completely during an outage, and a floor of 0 % must not block other changes (#69)
    assert (await battery.write({"min_soc": 0}))["result"] == "ok" and sim.energy.min_soc == 0
    assert (await battery.write({"min_soc_on_grid": 24}))["result"] == "ok" and sim.energy.min_soc_on_grid == 24
    switches = [e["details"]["to"] for e in runtime.storage.control_log() if e["action"] == "control_switches"]
    assert switches == [{"control.dry_run": False}, {"control.enabled": True}]  # newest first


async def test_setup_endpoints(tmp_path, monkeypatch):
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        from openampere import discovery
        ok = await discovery.test_connection(runtime, "127.0.0.1", port, 247)
        assert ok["ok"] and ok["device"]["model"] == "H3-10.0-Smart"
        bad = await discovery.test_connection(runtime, "127.0.0.1", 1, 247)
        assert not bad["ok"] and "Keine Verbindung" in bad["error"]
        monkeypatch.setattr(discovery.probe, "browse", lambda services, seconds: [])  # no multicast from tests
        found = await discovery.scan(runtime, "127.0.0", port=port)
        hit = next(d for d in found if d["host"] == "127.0.0.1")
        assert (hit["model"], hit["driver"], hit["unit"]) == ("H3-10.0-Smart", "foxess", 247)
        with pytest.raises(ValueError):
            discovery.parse_prefix("8.8.8")


def test_settings_api(tmp_path, authed):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    client = TestClient(create_app(runtime))
    assert client.get("/api/status").json()["configured"] is False
    authed(client)
    view = client.get("/api/settings").json()
    assert view["values"]["control.enabled"] is False
    assert client.put("/api/settings", json={"tariff.feed_in_ct": 7.9}).json()["values"]["tariff.feed_in_ct"] == 7.9
    assert client.put("/api/settings", json={"storage.path": "/x"}).status_code == 400
    assert client.put("/api/battery/settings", json={"min_soc": 20}).status_code in (403, 503)
    assert client.get("/api/backup").status_code == 200


def test_soc_limits():
    from openampere.control import check_limits
    check_limits({"min_soc": 0, "min_soc_on_grid": 24, "max_soc": 100})  # empty during an outage is allowed (#69)
    for values, message in (({"min_soc": -1}, "zwischen 0 und 100"), ({"min_soc_on_grid": 5}, "zwischen 10 und 100"),
                            ({"min_soc": 30, "min_soc_on_grid": 20}, "nicht unter der Untergrenze"),
                            ({"min_soc_on_grid": 50, "max_soc": 50}, "über der Notstrom-Reserve")):
        with pytest.raises(ValueError, match=message):
            check_limits(values)


def test_a_low_reserve_is_only_allowed_when_asked_for():
    """A backup reserve below 10 % only after a confirmation (#313), never below 0 % or under the outage floor."""
    from openampere.control import check_limits
    check_limits({"min_soc": 0, "min_soc_on_grid": 5, "max_soc": 100}, low_reserve=True)
    check_limits({"min_soc": 0, "min_soc_on_grid": 0, "max_soc": 100}, low_reserve=True)
    for values, message in (({"min_soc_on_grid": -1}, "zwischen 0 und 100"),
                            ({"min_soc": 8, "min_soc_on_grid": 5}, "nicht unter der Untergrenze")):
        with pytest.raises(ValueError, match=message):
            check_limits(values, low_reserve=True)


async def test_a_backup_reserve_below_10_needs_a_confirmation_every_time(tmp_path):
    from openampere.control import BatteryControl, ConfirmationRequired
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2, "control.enabled": True,
                                           "control.dry_run": False})
            await wait_connected(runtime)
            battery = BatteryControl(runtime)
            await battery.write({"min_soc": 0})
            with pytest.raises(ConfirmationRequired, match="unter 10 % bitte ausdrücklich bestätigen"):
                await battery.write({"min_soc_on_grid": 5})
            assert sim.energy.min_soc_on_grid == 10  # nothing written

            assert (await battery.write({"min_soc_on_grid": 5}, confirm_low_reserve=True))["result"] == "ok"
            assert sim.energy.min_soc_on_grid == 5
            entry = runtime.storage.control_log()[0]
            assert entry["details"]["low_reserve_confirmed"] is True and entry["details"]["to"] == {"min_soc_on_grid": 5}

            # a low reserve that is already set does not block other changes
            assert (await battery.write({"max_soc": 90}))["result"] == "ok"
            assert "low_reserve_confirmed" not in runtime.storage.control_log()[0]["details"]
            # each new value below 10 % is asked for again, back to 10 % and above without asking
            with pytest.raises(ConfirmationRequired):
                await battery.write({"min_soc_on_grid": 7})
            assert (await battery.write({"min_soc_on_grid": 15}))["result"] == "ok" and sim.energy.min_soc_on_grid == 15
        finally:
            await runtime.collector.stop()


def test_the_app_api_passes_the_confirmation_of_a_low_reserve(tmp_path, authed, monkeypatch):
    from openampere import control
    calls = []

    async def fake_write(self, changes, source=None, confirm_low_reserve=False):
        calls.append((changes, confirm_low_reserve))
        if changes.get("min_soc_on_grid", 10) < 10 and not confirm_low_reserve:
            raise control.ConfirmationRequired("Notstrom-Reserve unter 10 % bestätigen")
        return {"dry_run": False, "written": changes}

    monkeypatch.setattr(control.BatteryControl, "write", fake_write)
    client = TestClient(create_app(Runtime({}, Storage(tmp_path / "t.db"))))
    authed(client)
    response = client.put("/api/battery/settings", json={"min_soc_on_grid": 5})
    assert response.status_code == 428 and response.json()["detail"] == "Notstrom-Reserve unter 10 % bestätigen"
    assert client.put("/api/battery/settings", json={"min_soc_on_grid": 5, "confirm_low_reserve": True}).status_code == 200
    assert client.put("/api/battery/settings", json={"min_soc_on_grid": 5, "confirm_low_reserve": "ja"}).status_code == 428
    assert calls == [({"min_soc_on_grid": 5}, False), ({"min_soc_on_grid": 5}, True), ({"min_soc_on_grid": 5}, False)]


async def test_a_value_the_inverter_takes_a_few_seconds_later_is_no_mismatch(tmp_path, monkeypatch):
    """While controlled remotely, the inverter takes a new reserve a few seconds later (#322): read again."""
    from openampere import control as control_module
    from openampere.control import BatteryControl
    monkeypatch.setattr(control_module, "READ_BACK_WAITS_S", (0, 0, 0))
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2, "control.enabled": True,
                                           "control.dry_run": False})
            await wait_connected(runtime)
            battery = BatteryControl(runtime)
            reads = []
            original = battery._read

            async def late():
                state = await original()
                reads.append(state["min_soc_on_grid"])
                if len(reads) == 2:  # the read back right after writing still shows the old value
                    state = {**state, "min_soc_on_grid": 10}
                return state
            monkeypatch.setattr(battery, "_read", late)
            assert (await battery.write({"min_soc_on_grid": 30}))["result"] == "ok"
            entry = runtime.storage.control_log()[0]
            assert entry["result"] == "ok" and isinstance(entry["details"]["soc"], int)  # with the state of charge
        finally:
            await runtime.collector.stop()


def test_write_order_keeps_every_step_valid():
    from openampere.control import write_order
    current = {"min_soc": 10, "min_soc_on_grid": 20, "max_soc": 30}
    # raising everything: the upper limit has to move first
    assert write_order(current, {"min_soc": 40, "min_soc_on_grid": 50, "max_soc": 90}) == ["max_soc", "min_soc_on_grid", "min_soc"]
    # lowering everything: the lower limit first
    current = {"min_soc": 40, "min_soc_on_grid": 50, "max_soc": 90}
    assert write_order(current, {"min_soc": 10, "min_soc_on_grid": 15, "max_soc": 20}) == ["min_soc", "min_soc_on_grid", "max_soc"]


async def test_battery_write_detects_second_master_and_partial_writes(tmp_path, monkeypatch):
    from openampere import control as control_module
    from openampere.control import BatteryControl, WriteFailed
    monkeypatch.setattr(control_module, "VERIFY_AFTER_S", (0.3,))
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2, "control.enabled": True,
                                           "control.dry_run": False})
            await wait_connected(runtime)
            battery = BatteryControl(runtime)
            assert (await battery.write({"min_soc_on_grid": 40}))["result"] == "ok"

            # another energy manager writes its own reserve back
            sim.regs[sim.map.settings["min_soc_on_grid"].address] = 15
            sim.on_write(sim.map.settings["min_soc_on_grid"].address)
            await wait_for(lambda: battery.external_change, "the check after the write")
            state = await battery.read()
            assert state["external_change"] == {"expected": {"min_soc_on_grid": 40}, "found": {"min_soc_on_grid": 15}}
            assert runtime.storage.control_log()[0]["action"] == "battery_settings_check"

            # the work mode gets through, the SoC write is refused: the log records what the inverter holds
            original = sim.handle
            def refuse_soc(pdu):
                if pdu[0] in (6, 16) and int.from_bytes(pdu[1:3], "big") == sim.map.settings["max_soc"].address:
                    return bytes([pdu[0] | 0x80, 4])
                return original(pdu)
            sim.handle = refuse_soc
            with pytest.raises(WriteFailed):
                await battery.write({"work_mode": "backup", "max_soc": 90})
            entry = runtime.storage.control_log()[0]
            assert entry["action"] == "battery_settings" and "Fehler" in entry["result"]
            assert "Rücklesen abweichend" in entry["result"] and "max_soc" in entry["result"]
            assert sim.energy.work_mode.value == "backup"
        finally:
            await runtime.collector.stop()


async def test_a_smartbox_overwriting_after_the_first_check_is_found_by_the_second(tmp_path, monkeypatch):
    """An old smartbox writes its values about every 100 s: one check 45 s after a write missed most of them."""
    from openampere import control as control_module
    from openampere.control import BatteryControl
    monkeypatch.setattr(control_module, "VERIFY_AFTER_S", (0.2, 0.8))
    after_write, without_finding, overwritten = control_module.after_write, [], asyncio.Event()

    async def in_order():
        """The second check only after the overwrite, however slow the runner is."""
        turn = 0
        async for _ in after_write():
            turn += 1
            if turn == 2:
                await overwritten.wait()
            yield
            without_finding.append(turn)
    monkeypatch.setattr(control_module, "after_write", in_order)
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2, "control.enabled": True,
                                           "control.dry_run": False})
            await wait_connected(runtime)
            battery = BatteryControl(runtime)
            assert (await battery.write({"min_soc_on_grid": 40}))["result"] == "ok"
            await wait_for(lambda: without_finding, "the first check after the write")
            assert battery.external_change is None  # the first check found our value
            sim.regs[sim.map.settings["min_soc_on_grid"].address] = 15
            sim.on_write(sim.map.settings["min_soc_on_grid"].address)
            overwritten.set()
            await wait_for(lambda: battery.external_change, "the second check after the write")
            assert battery.external_change == {"expected": {"min_soc_on_grid": 40}, "found": {"min_soc_on_grid": 15}}
            assert without_finding == [1]
            assert runtime.storage.last_overwrite(0)["settings"] == ["min_soc_on_grid"]
        finally:
            await runtime.collector.stop()


async def test_foxess_has_no_reserve_of_its_own_for_the_backup_mode(tmp_path):
    """#380: only a device that keeps one (SAJ) offers it; on FoxESS it is neither unreadable nor writable."""
    from openampere.control import BatteryControl
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2, "control.enabled": True,
                                           "control.dry_run": False})
            await wait_connected(runtime)
            battery = BatteryControl(runtime)
            state = await battery.read()
            assert state["backup_soc"] is None and state["unreadable"] == []
            with pytest.raises(ValueError, match="gibt es bei diesem Gerät nicht"):
                await battery.write({"backup_soc": 50})
        finally:
            await runtime.collector.stop()


async def test_rediscovery_finds_inverter_after_ip_change(tmp_path, monkeypatch):
    """The router hands out a new address: the app finds the device by its serial number."""
    from openampere import discovery
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2})
            await wait_connected(runtime)
            rediscovery = discovery.Rediscovery(runtime)
            rediscovery.remember()
            assert runtime.storage.get_meta("known_device") == {"serial": "SN1", "host": "127.0.0.1"}

            # simulate: device gone from the old address since 5 minutes, found at 127.0.0.2
            runtime.collector.connected = False
            runtime.collector.disconnected_since = 1000.0
            async def fake_find(rt, prefix, p, serial):
                assert (prefix, p, serial) == ("127.0.0", port, "SN1")
                return "127.0.0.2"
            monkeypatch.setattr(discovery, "find_by_serial", fake_find)
            assert await rediscovery.check(1000.0 + 60) is None  # too early
            assert await rediscovery.check(1000.0 + 300) == "127.0.0.2"
            assert runtime.config.inverter.host == "127.0.0.2"
            assert runtime.storage.get_meta("relocated")["from"] == "127.0.0.1"
        finally:
            await runtime.collector.stop()


async def test_find_by_serial(tmp_path):
    from openampere import discovery
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        assert await discovery.find_by_serial(runtime, "127.0.0", port, "SN1") == "127.0.0.1"
        assert await discovery.find_by_serial(runtime, "127.0.0", port, "OTHER") is None


def test_settings_conflict_between_two_devices(tmp_path, authed):
    client = authed(TestClient(create_app(Runtime({}, Storage(tmp_path / "t.db")))))
    revision = client.get("/api/settings").json()["revision"]
    assert client.put("/api/settings", json={"tariff.feed_in_ct": 7.5, "_revision": revision}).status_code == 200
    # a second device still shows the old form
    stale = client.put("/api/settings", json={"tariff.feed_in_ct": 9, "_revision": revision})
    assert stale.status_code == 409 and "anderen Gerät" in stale.json()["detail"]
    assert client.put("/api/settings", json={"timezone": "Mars/Olympus"}).status_code == 400


async def test_diagnostics_report(tmp_path):
    from openampere.diagnostics import Diagnostics, report_markdown
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2})
            await wait_connected(runtime)
            report = await Diagnostics(runtime).run(connection_test=True)
            checks = {c["id"]: c for c in report["checks"]}
            assert checks["blocks"]["status"] == "ok"
            assert checks["block_37609"]["status"] == "ok"
            assert checks["meter2"]["summary"] == "nicht eingerichtet"  # the simulator has no second PV inverter (#635)
            assert checks["export_limit"]["summary"] == "etwa 6000 W"
            assert checks["connections"]["details"]["main_connection_survived"]
            assert report["device"]["serial"] != "SN1"  # masked unless asked
            assert "OpenAmpere-Diagnose" in report_markdown(report)
            # readable texts (#19): yes/no instead of a raw value, temperature in °C, plural only for several
            assert checks["bms1"]["summary"] == "ja"
            assert checks["temp_scale"]["status"] == "ok" and "°C" in checks["temp_scale"]["summary"]
            assert checks["night"]["summary"].startswith(("0 Abbrüche", "1 Abbruch,", "2 Abbrüche"))
            warn = {**report, "checks": report["checks"] + [{"id": "x", "title": "Beispiel (1)", "status": "warn",
                                                             "summary": "bitte prüfen"}]}
            assert report_markdown(warn).index("### Zu prüfen") < report_markdown(warn).index("### Alle Prüfungen")
        finally:
            await runtime.collector.stop()


async def test_diagnostics_report_hides_addresses_and_times(tmp_path):
    """#149: the report is shared in public issues. Addresses and local host names are pseudonymised (the same value
    always the same way), times of the user's actions become durations, the export limit is rounded."""
    import time

    from openampere.diagnostics import Diagnostics, report_markdown
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2})
            await wait_connected(runtime)
            now = time.time()
            runtime.storage.set_meta("connection_events", [
                {"ts": now - 7200, "event": "getrennt", "detail": f"Not connected[AsyncModbusTcpClient 127.0.0.1:{port}]"},
                {"ts": now - 3600, "event": "getrennt", "detail": "proxy 192.168.178.20 (AA:BB:CC:DD:EE:FF) unreachable"},
                {"ts": now - 1800, "event": "getrennt", "detail": "proxy 192.168.178.20 via nas.fritz.box at 12:34:56"}])
            runtime.storage.set_meta("counter_glitches", [{"ts": now - 600, "kind": "Zähler rückwärts"}])
            runtime.storage.set_meta("remote_command", {"ts": now - 5400, "power_w": -3000, "released": now - 5000})
            sim._put("export_limit", 7209, sim.map.settings)

            report = await Diagnostics(runtime).run()
            text = report_markdown(report)
            for secret in ("127.0.0.1", "192.168.178.20", "AA:BB:CC:DD:EE:FF", "nas.fritz.box", str(int(now))[:6]):
                assert secret not in text, secret
            # the exact export limit as a number of its own: the simulator's random port may contain it (e.g. 37209)
            assert not re.search(r"(?<!\d)7209(?!\d)", text)
            checks = {c["id"]: c for c in report["checks"]}
            assert checks["night"]["details"]["last_errors"] == [
                f"Not connected[AsyncModbusTcpClient <Wechselrichter>:{port}]", "proxy <IP-1> (<MAC-1>) unreachable",
                "proxy <IP-1> via <Host-1> at 12:34:56"]
            assert checks["night"]["details"]["glitches"][0].keys() == {"kind", "hour"}
            assert checks["export_limit"]["summary"] == "etwa 7200 W"
            assert checks["remote"]["details"]["openampere_last_command_min_ago"] == 90

            # a report stored by an older version is pseudonymised when it is shown again
            runtime.storage.set_meta("diagnostics_report", {**report, "checks": [
                {"id": "night", "title": "x", "status": "info", "summary": "", "hint": "",
                 "details": {"last_errors": ["timeout 127.0.0.1:502"]}}]})
            assert "127.0.0.1" not in report_markdown(Diagnostics(runtime).last)
        finally:
            await runtime.collector.stop()


async def test_diagnostics_explain_who_uses_remote_control(tmp_path):
    """#126: the check says whether nobody, OpenAmpere itself or another device controls the battery, with values."""
    from openampere.diagnostics import Diagnostics
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2})
            await wait_connected(runtime)

            async def remote():
                return next(c for c in (await Diagnostics(runtime).run())["checks"] if c["id"] == "remote")

            check = await remote()
            assert check["status"] == "ok" and check["summary"].startswith("aus")

            # another device (e.g. the previous smartbox) commands 3000 W charging
            settings = sim.map.settings
            sim._put("remote_timeout", 180, settings)
            sim._put("remote_power", -3000, settings)
            sim._put("remote_enable", 1, settings)
            check = await remote()
            assert check["status"] == "warn" and "anderes Gerät" in check["summary"]
            # 1 = target AC (#509): the setpoint applies to the inverter's AC side, not to the battery
            assert "3000 W Bezug am Wechselrichter-Ausgang" in check["summary"] and "180 s" in check["summary"]
            assert "Wert 1 = Ziel Wechselrichter-Ausgang" in check["summary"] and check["details"]["target"] == "ac"
            # the watchdog countdown (46007) is 0 although it is on: left on after the time limit (#141)
            assert check["details"]["countdown_s"] == 0 and "Zeitlimit ist abgelaufen" in check["hint"]
            assert "Seit mindestens" not in check["summary"]
            assert "Smartbox" in check["hint"] and check["details"]["power_w"] == -3000
            assert "noch nie aus dem Netz geladen" in check["hint"]

            # #135: held at 0 W for a while, seen by the background job; OpenAmpere charged once, long ago
            sim._put("remote_power", 0, settings)
            diagnostics = Diagnostics(runtime)
            await diagnostics.watch_remote(now=time.time() - 3 * 3600)
            await diagnostics.watch_remote(now=time.time())
            runtime.storage.log_control("grid_charging", {}, False, "Laden gestartet (im Ladefenster)")
            runtime.storage.log_control("grid_charging", {}, True, "würde laden – Testmodus")
            check = await remote()
            assert check["status"] == "warn" and "kein Strom vom Wechselrichter ins Haus" in check["summary"]
            assert "Seit mindestens 3 Stunden durchgehend an" in check["summary"]
            assert "zuletzt vor weniger als einer Minute aus dem Netz geladen" in check["hint"]  # a duration, no time (#149)
            assert " Uhr " not in check["hint"]
            # target AC with 0 W: the house runs from the grid, PV is curtailed once the battery is full (evcc, #509)
            assert "regelt der Wechselrichter die Solaranlage ab" in check["hint"]
            assert "dauerhaft bei 0 W" not in check["hint"]
            # the countdown runs although OpenAmpere sends nothing: someone writes it, or the inverter restored it
            sim._put("remote_countdown", 120, settings)
            check = await remote()
            assert "noch 120 s" in check["hint"] and "obwohl OpenAmpere gerade nichts sendet" in check["hint"]
            sim._put("remote_countdown", 0, settings)

            # #141: a leftover of OpenAmpere's own charging (on = 1, its timeout), also long after the last command:
            # the watchdog may leave the switch on, so it is not another device, and OpenAmpere switches it off
            for ago in (30, 3 * 24 * 3600):
                runtime.storage.set_meta("remote_command", {"ts": time.time() - ago, "power_w": -3000})
                check = await remote()
                assert check["status"] == "info" and "Rest des Ladens aus dem Netz von OpenAmpere" in check["summary"]
                assert "anderes Gerät" not in check["summary"] and "schaltet sie" in check["hint"]
            # a leftover within the time limit of OpenAmpere's last command (e.g. after a restart mid-charge): a running
            # countdown is OpenAmpere's own, not another device's
            runtime.storage.set_meta("remote_command", {"ts": time.time() - 60, "power_w": -3000})
            sim._put("remote_countdown", 120, settings)
            check = await remote()
            assert check["status"] == "info" and "vom letzten Befehl von OpenAmpere (noch 120 s)" in check["hint"]
            assert "anderes Gerät" not in check["hint"]
            sim._put("remote_countdown", 0, settings)
            # the previous smartbox uses other values (on = 5, 30 s): another device, even though OpenAmpere charged
            sim._put("remote_enable", 5, settings)
            sim._put("remote_timeout", 30, settings)
            check = await remote()
            assert check["status"] == "warn" and "anderes Gerät" in check["summary"] and "Wert 5" in check["summary"]
            assert "Smartbox" in check["hint"] and "OpenAmpere war es nicht" in check["hint"]
            # 5 = target battery: with 0 W the battery rests
            assert "Ziel Speicher" in check["summary"] and "weder Laden noch Entladen" in check["summary"]
            assert "dauerhaft bei 0 W" in check["hint"] and "Solaranlage ab" not in check["hint"]
            # bit 1 set: consumer sign, + is taken in, so +3000 W charges the battery
            sim._put("remote_enable", 7, settings)
            sim._put("remote_power", 3000, settings)
            check = await remote()
            assert "3000 W Laden" in check["summary"] and check["details"]["power_w"] == 3000
            sim._put("remote_power", 0, settings)
            # OpenAmpere's values although it switched its own command off: no blaming of the smartbox
            sim._put("remote_enable", 1, settings)
            sim._put("remote_timeout", 180, settings)
            runtime.storage.set_meta("remote_command", {"ts": time.time() - 3600, "power_w": -3000,
                                                        "timeout_s": 180, "released": time.time() - 3500})
            check = await remote()
            assert check["status"] == "warn" and "dieselben Werte" in check["hint"] and "Smartbox" not in check["hint"]
            # switched off and confirmed, then on again within the time limit (#143): not the countdown of OpenAmpere's
            # last command
            runtime.storage.set_meta("remote_command", {"ts": time.time() - 60, "power_w": -3000, "timeout_s": 180,
                                                        "released": time.time() - 50})
            sim._put("remote_countdown", 120, settings)
            hint = (await remote())["hint"]
            assert "vom letzten Befehl von OpenAmpere" not in hint and "obwohl OpenAmpere gerade nichts sendet" in hint
            sim._put("remote_countdown", 0, settings)
            hint = (await remote())["hint"]
            assert "Zeitlimit ist abgelaufen" in hint and "zählt ihn offenbar nicht" not in hint

            # the same, but OpenAmpere started it (charging from the grid)
            driver = getattr(runtime.collector.driver, "_driver", runtime.collector.driver)
            driver._remote_owned = 180
            check = await remote()
            assert check["status"] == "ok" and "OpenAmpere lädt aus dem Netz" in check["summary"]
            # a counter that stays 0 while OpenAmpere sends: not "expired", it does not count on this device
            assert "zählt ihn offenbar nicht" in check["hint"] and "abgelaufen" not in check["hint"]
            sim._put("remote_countdown", 170, settings)
            assert "OpenAmpere erneuert die Vorgabe" in (await remote())["hint"]
            # target AC with a fallback: the control log has the reason, except for a device that did not answer once
            driver.remote_target, driver.remote_fallback = "ac", "no_countdown"
            assert "siehe Steuerungsprotokoll" in (await remote())["hint"]
            driver.remote_fallback = "unanswered"
            hint = (await remote())["hint"]
            assert "kurz nicht geantwortet" in hint and "Steuerungsprotokoll" not in hint
            driver.remote_target, driver.remote_fallback = None, None
            # a device that refuses 46007: the check still works, without the countdown
            del sim.regs[sim.map.settings["remote_countdown"].address]
            check = await remote()
            assert check["status"] == "ok" and check["details"]["countdown_s"] is None
            assert check["details"]["countdown_error"] == "abgelehnt" and "Zeitlimit" not in check["hint"]

            # switched off: the background job forgets since when it was on
            sim._put("remote_enable", 0, settings)
            await diagnostics.watch_remote(now=time.time() + 600)
            assert runtime.storage.get_meta("remote_seen")["on_since"] is None
        finally:
            await runtime.collector.stop()


async def test_an_unreadable_battery_value_is_no_change_by_another_device(tmp_path, monkeypatch):
    """#219: one read timeout after a write (value None) must not report "overwritten by another device"."""
    from openampere import control as control_module
    from openampere.control import BatteryControl
    monkeypatch.setattr(control_module, "VERIFY_AFTER_S", (0.1,))
    sim, server, port = await start_sim()
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2, "control.enabled": True,
                                           "control.dry_run": False})
            await wait_connected(runtime)
            battery = BatteryControl(runtime)
            assert (await battery.write({"min_soc_on_grid": 40}))["result"] == "ok"
            original = battery._read

            async def timed_out():
                return {**await original(), "min_soc_on_grid": None}
            monkeypatch.setattr(battery, "_read", timed_out)
            await asyncio.sleep(0.4)
            assert battery.external_change is None
            assert runtime.storage.control_log()[0]["action"] == "battery_settings"
        finally:
            await runtime.collector.stop()
