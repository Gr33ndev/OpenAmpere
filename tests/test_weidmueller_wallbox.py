# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Weidmüller AC SMART, sold by EKD as "AMPERE.Charge" (#523): the read-only check and the live view, never written."""

import asyncio
import time

import pytest

from openampere import probe
from openampere.probe import Probe
from openampere.runtime import Runtime
from openampere.simulator import SimulatedWeidmueller
from openampere.storage import Storage
from openampere.wallbox import WallboxCheck
from openampere.wallbox import modbus as wallbox_modbus
from openampere.wallbox.base import WallboxUnreachable
from openampere.wallbox.native import MODELS, NativeWallboxes
from openampere.wallbox.weidmueller import WeidmuellerAcSmartLive


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(probe, "REQUEST_GAP_S", 0)
    monkeypatch.setattr(probe, "CONNECT_SETTLE_S", 0)
    monkeypatch.setattr(wallbox_modbus, "REQUEST_GAP_S", 0)


@pytest.fixture
def runtime(tmp_path):
    rt = Runtime({}, Storage(tmp_path / "t.db"))
    yield rt
    rt.storage.close()


async def serve(wallbox):
    server = await asyncio.start_server(wallbox.serve_client, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


@pytest.fixture(autouse=True)
def no_wait_after_a_phase_switch(monkeypatch):
    monkeypatch.setattr("openampere.wallbox.native.PHASE_SETTLE_S", 0)


def test_the_values_with_the_low_word_first():
    idle = WeidmuellerAcSmartLive.interpret(SimulatedWeidmueller().regs)
    assert (idle.state, idle.connected, idle.charging, idle.power_w) == ("idle", False, False, 0.0)
    assert idle.voltage_v == [230.0, 231.0, 232.0] and idle.installed_phases == 3
    assert (idle.max_current_a, idle.steps_a[0], idle.steps_a[-1]) == (16, 6, 16)
    assert idle.firmware == "01.05.00" and idle.session_kwh is None
    charging = WeidmuellerAcSmartLive.interpret(SimulatedWeidmueller(charging=True).regs)
    assert (charging.state, charging.connected, charging.charging) == ("charging", True, True)
    assert charging.power_w == 11040 and charging.current_a == [16.0, 16.0, 16.0] and charging.active_phases == 3
    assert (charging.session_kwh, charging.session_s, charging.set_current_a) == (2.5, 1800, 16)


def test_the_energy_of_the_charge_comes_in_mwh():
    """#715: an EKD unit read about 2 kWh after about 13 minutes at about 10.5 kW; as Wh it was dropped as
    implausible and never shown."""
    from openampere.wallbox.weidmueller import WeidmuellerAcSmart
    regs = {**SimulatedWeidmueller(charging=True).regs, 430: 33_920, 431: 30}  # 2 000 000 mWh
    assert WeidmuellerAcSmartLive.interpret(regs).session_kwh == 2.0
    assert WeidmuellerAcSmart.interpret(regs)["session_kwh"] == 2.0


def test_texts_come_with_the_first_character_in_the_low_byte():
    """#703: with the high byte first an EKD unit's firmware came out swapped in pairs plus a stray character."""
    from openampere.wallbox.weidmueller import text
    values = {846: 0x3130, 847: 0x302E, 848: 0x2E35, 849: 0x3030, 850: 0x2200, 851: 0}  # "01.05.00", then 0x22 0x00
    assert text(values, 846, 6) == "01.05.00"


@pytest.mark.parametrize(("car", "evse", "state"), [("B", 3, "waiting"), ("B", 5, "plugged_in"), ("C", 12, "paused"),
                                                    ("B", 15, "fault"), ("E", 0, "fault"), ("Z", 0, "unknown")])
def test_states(car, evse, state):
    regs = {**SimulatedWeidmueller().regs, 301: ord(car), 302: evse}
    assert WeidmuellerAcSmartLive.interpret(regs).state == state


def test_values_in_the_other_word_order_are_left_out():
    """If the word order were the other way round, 230 V would read as thousands of volts, 11 kW as about 1.95 MW and
    16 A as about a million amperes: none of them is shown, and a charge with such a power is not taken as one."""
    regs = SimulatedWeidmueller(charging=True).regs
    swapped_at = (305, 400, 406, 418, 430)
    swapped = {**regs, **{a: regs[a + 1] for a in swapped_at}, **{a + 1: regs[a] for a in swapped_at}}
    reading = WeidmuellerAcSmartLive.interpret(swapped)
    assert reading.voltage_v[0] is None and reading.current_a[0] is None
    assert (reading.state, reading.charging, reading.power_w) == ("unknown", False, 0.0)
    # 2.5 kWh would read as about 164 000 kWh, half an hour as years: neither reaches car sessions or messages
    assert reading.session_kwh is None and reading.session_s is None


async def test_the_check_reads_only_and_keeps_the_energy_counter_out(runtime):
    wallbox = SimulatedWeidmueller(charging=True)
    server, port = await serve(wallbox)
    async with server:
        result = await WallboxCheck(Probe(runtime)).run("weidmueller_ac_smart", "127.0.0.1", port, None)
    assert set(wallbox.functions) == {3}
    assert (result["outcome"], result["unit"]) == ("readable", 255)
    f = result["findings"]
    assert (f["firmware"], f["car_state"], f["evse_state"], f["power_kw"]) == ("01.05.00", "C", 11, 11.04)
    assert (f["user_limit_a"], f["fallback_current_a"], f["satellite"], f["energy_plausible"]) == (16, 0, False, True)
    assert {b["start"] for b in result["blocks"]} >= {300, 317, 400, 700, 704}  # no undocumented address in a block
    energy = next(b for b in result["blocks"] if b["start"] == 457)
    assert energy["words"] == [None] * 4  # private: only whether it is plausible
    firmware = next(b for b in result["blocks"] if b["start"] == 846)
    assert [t["text"] for t in firmware["text"]] == ["01.05.00"]  # in the wallbox's byte order, as in findings (#703)


async def test_shown_as_a_wallbox_and_never_written(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(charging=True)
    server, port = await serve(wallbox)
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        runtime.config.control.enabled, runtime.config.control.dry_run = True, False  # writing allowed: still none
        monkeypatch.setattr(type(runtime.collector), "stale", property(lambda self: False))
        wallboxes = NativeWallboxes(runtime)
        wallboxes.save([{"name": "Carport", "model": "weidmueller_ac_smart", "host": "127.0.0.1", "port": port}])
        try:
            with pytest.raises(ValueError):
                wallboxes.set_mode(wallboxes.wallboxes[0].id, "pv", source="test")
            wallboxes.refresh()
            await wallboxes.wait()
            view = wallboxes.view()
        finally:
            runtime.storage.close()
    item = view["wallboxes"][0]
    assert item["read_only"] and item["modes"] == ["manual"] and item["unit"] == 255
    assert item["reading"]["charging"] and item["reading"]["power_w"] == 11040
    assert set(wallbox.functions) == {3}
    assert MODELS["weidmueller_ac_smart"].read_only and not getattr(MODELS["weidmueller_ac_smart"], "controllable", False)


async def settable_wallboxes(tmp_path, monkeypatch, wallbox, *, dry_run=False, enabled=True):
    server, port = await serve(wallbox)
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.config.control.enabled, runtime.config.control.dry_run = enabled, dry_run
    monkeypatch.setattr(type(runtime.collector), "stale", property(lambda self: False))
    wallboxes = NativeWallboxes(runtime)
    wallboxes.save([{"name": "Carport", "model": "weidmueller_ac_smart", "host": "127.0.0.1", "port": port}])
    wallboxes.refresh()
    await wallboxes.wait()
    return server, runtime, wallboxes


def wallbox_log(runtime):
    return [(e["details"]["to"]["action"], e["details"]["to"]["value"], e["dry_run"], e["result"])
            for e in reversed(runtime.storage.control_log(50)) if e["action"] == "wallbox"]


def test_the_user_limit_and_its_range():
    regs = SimulatedWeidmueller().regs
    regs.update({700: 32, 701: 20, 702: 10})
    r = WeidmuellerAcSmartLive.interpret(regs)
    assert (r.user_limit_a, r.user_limit_max_a) == (10, 20)  # the limit of the installation, not the user's own
    assert r.max_current_a == 10  # what it charges with at most now
    del regs[701]
    regs[700] = 0
    assert WeidmuellerAcSmartLive.interpret(regs).user_limit_max_a is None  # no limit told: nothing to set


async def test_the_owner_sets_the_current_limit(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb_id = wallboxes.wallboxes[0].id
        try:
            assert wallboxes.view()["wallboxes"][0]["user_limit"] and wallboxes.view()["wallboxes"][0]["restart"]
            assert await wallboxes.set_user_limit(wb_id, 10, source="test") == {"dry_run": False}
            assert wallbox.regs[702] == 10 and wallboxes.fresh(wallboxes.wallboxes[0]).user_limit_a == 10
            for wrong in (5, 1, -1, 17, 0.5, 6.5, False, True, "zehn", "0", None):
                with pytest.raises(ValueError):
                    await wallboxes.set_user_limit(wb_id, wrong)
            assert wallbox.regs[702] == 10
            log = wallbox_log(runtime)
            assert log == [("user_limit", 10, False, "ok")]
            assert runtime.storage.control_log(1)[0]["details"]["from"]["value"] == 16  # the limit before
            # 0 A pauses charging, as the Ampere.IQ app does without a surplus (#671), and back again
            assert await wallboxes.set_user_limit(wb_id, 0) == {"dry_run": False}
            reading = wallboxes.fresh(wallboxes.wallboxes[0])
            assert wallbox.regs[702] == 0 and reading.user_limit_a == 0
            assert await wallboxes.set_user_limit(wb_id, 16) == {"dry_run": False}
            assert wallbox.regs[702] == 16
            assert wallbox_log(runtime)[-2:] == [("user_limit", 0, False, "ok"), ("user_limit", 16, False, "ok")]
        finally:
            runtime.storage.close()


async def test_the_current_limit_needs_the_master_switch_and_is_only_logged_in_test_mode(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox, dry_run=True)
    async with server:
        wb_id = wallboxes.wallboxes[0].id
        try:
            assert await wallboxes.set_user_limit(wb_id, 10) == {"dry_run": True}
            assert await wallboxes.restart(wb_id) == {"dry_run": True}
            assert wallbox.regs[702] == 16 and wallbox.restarts == 0
            assert [(a, d) for a, _, d, _ in wallbox_log(runtime)] == [("user_limit", True), ("restart", True)]
            runtime.config.control.enabled = False
            with pytest.raises(ValueError, match="ausgeschaltet"):
                await wallboxes.set_user_limit(wb_id, 10)
            with pytest.raises(ValueError, match="ausgeschaltet"):
                await wallboxes.restart(wb_id)
            assert set(wallbox.functions) == {3}
        finally:
            runtime.storage.close()


async def test_the_owner_restarts_the_wallbox_but_not_while_it_charges(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True, charging=True)
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            with pytest.raises(ValueError, match="lädt gerade"):
                await wallboxes.restart(wb.id)
            assert wallbox.restarts == 0
            wallboxes.live[wb.id].reading.charging = False  # the charge ended, the car is still plugged in
            with pytest.raises(ValueError, match="Ein Auto ist angeschlossen"):  # only after a pause (#671)
                await wallboxes.restart(wb.id)
            assert wallbox.restarts == 0
            assert await wallboxes.set_user_limit(wb.id, 0) == {"dry_run": False}
            assert await wallboxes.restart(wb.id, source="test") == {"dry_run": False}
            assert wallbox.restarts == 1 and 6 in wallbox.functions  # a single register, not read back
            assert wallbox_log(runtime) == [("user_limit", 0, False, "ok"), ("restart", True, False, "ok")]
            wallboxes.live[wb.id].reading.connected = False  # unplugged: a restart needs no pause
            wallboxes.live[wb.id].reading.user_limit_a = 16
            assert await wallboxes.restart(wb.id) == {"dry_run": False}
            assert wallbox.restarts == 2
        finally:
            runtime.storage.close()


async def test_nothing_is_written_to_a_wallbox_that_does_not_answer_or_another_model(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        try:
            wb = wallboxes.wallboxes[0]
            wallboxes.live[wb.id].updated = 0  # an old reading: not answering now
            with pytest.raises(ValueError, match="antwortet gerade nicht"):
                await wallboxes.set_user_limit(wb.id, 10)
            with pytest.raises(ValueError, match="gibt es nicht"):
                await wallboxes.restart("nothere")
            wallboxes.save([{"name": "Garage", "model": "foxess_ac", "host": "127.0.0.1", "port": 1}])
            with pytest.raises(ValueError, match="nicht einstellen"):
                await wallboxes.restart(wallboxes.wallboxes[0].id)
            assert set(wallbox.functions) == {3}
        finally:
            runtime.storage.close()


async def test_a_refused_write_or_another_value_read_back(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb_id = wallboxes.wallboxes[0].id
        try:
            wallbox.settable = False  # e.g. another firmware refuses the write (920 with function code 6)
            with pytest.raises(ValueError, match="nicht angenommen") as refused:
                await wallboxes.set_user_limit(wb_id, 10)
            assert "App von Weidmüller" in str(refused.value) and "Fox" not in str(refused.value)
            with pytest.raises(ValueError, match="Neustart nicht angenommen") as refused:
                await wallboxes.restart(wb_id)  # neither app offers a restart: not sent there
            assert "Sicherungsautomaten" in str(refused.value) and "App" not in str(refused.value)

            async def other(self, address, value):
                return 12
            monkeypatch.setattr(wallbox_modbus.ModbusWallbox, "write", other)
            with pytest.raises(ValueError, match="nicht übernommen"):
                await wallboxes.set_user_limit(wb_id, 10)
            results = [r for *_, r in wallbox_log(runtime)]
            assert all(r.startswith("Fehler") for r in results[:2])
            assert results[2] == "Rücklesen abweichend: 12"
        finally:
            runtime.storage.close()


def test_the_app_sets_the_limit_and_phases_and_restarts_only_when_logged_in(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from conftest import login
    from openampere import api as api_module
    from openampere.api import create_app

    created = []

    class Wallboxes(NativeWallboxes):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

        def refresh(self, now=None):  # no background reads from a test
            pass
    monkeypatch.setattr(api_module, "NativeWallboxes", Wallboxes)

    async def run():
        wallbox = SimulatedWeidmueller(settable=True)
        wallbox.regs.update({317: 1, 318: 1})  # three phases
        server, port = await serve(wallbox)
        async with server:
            runtime = Runtime({}, Storage(tmp_path / "t.db"))
            runtime.config.control.enabled, runtime.config.control.dry_run = True, False
            web = login(TestClient(create_app(runtime), base_url="https://testserver"))
            saved = await asyncio.to_thread(web.put, "/api/wallboxes", json={"wallboxes": [
                {"name": "Carport", "model": "weidmueller_ac_smart", "host": "127.0.0.1", "port": port}]})
            wb = saved.json()["wallboxes"][0]
            assert wb["user_limit"] and wb["restart"]
            await created[0].read(created[0].wallboxes[0])  # what the poll does: a write needs a fresh reading
            guest = TestClient(create_app(runtime), base_url="https://testserver")
            r = await asyncio.to_thread(guest.post, f"/api/wallboxes/{wb['id']}/limit", json={"current_a": 10})
            assert r.status_code in (401, 403)
            r = await asyncio.to_thread(guest.post, f"/api/wallboxes/{wb['id']}/restart")
            assert r.status_code in (401, 403) and wallbox.regs[702] == 16 and wallbox.restarts == 0
            r = await asyncio.to_thread(web.post, f"/api/wallboxes/{wb['id']}/limit", json={"current_a": 10})
            assert r.status_code == 200, r.text
            assert r.json()["dry_run"] is False and wallbox.regs[702] == 10
            r = await asyncio.to_thread(web.post, f"/api/wallboxes/{wb['id']}/limit", json={"current_a": 40})
            assert r.status_code == 400 and "zwischen 6 und 16 A" in r.json()["detail"]
            r = await asyncio.to_thread(web.post, f"/api/wallboxes/{wb['id']}/restart")
            assert r.status_code == 200, r.text
            assert wallbox.restarts == 1
            r = await asyncio.to_thread(guest.post, f"/api/wallboxes/{wb['id']}/phases", json={"phases": 1})
            assert r.status_code in (401, 403) and wallbox.writes[-1][0] != 317
            await created[0].read(created[0].wallboxes[0])
            r = await asyncio.to_thread(web.post, f"/api/wallboxes/{wb['id']}/phases", json={"phases": 1})
            assert r.status_code == 200, r.text
            assert wallbox.regs[317] == 0 and r.json()["wallboxes"][0]["phases"]
            r = await asyncio.to_thread(web.post, f"/api/wallboxes/{wb['id']}/phases", json={"phases": 2})
            assert r.status_code == 400 and "1 oder 3" in r.json()["detail"]
            r = await asyncio.to_thread(web.post, "/api/wallboxes/nothere/restart")
            assert r.status_code == 400
            runtime.storage.close()
    asyncio.run(run())


def test_the_phases_the_owner_set():
    regs = SimulatedWeidmueller().regs
    regs.update({317: 1, 318: 1, 319: 1})
    assert WeidmuellerAcSmartLive.interpret(regs).phases_set == 3
    assert not WeidmuellerAcSmartLive.interpret(regs).phases_temporary
    regs[318] = 0  # the load management's phases hold one phase (not stored, #671): one phase until a restart
    reading = WeidmuellerAcSmartLive.interpret(regs)
    assert reading.phases_set == 1 and reading.phases_temporary
    regs.update({317: 0, 318: 1})
    reading = WeidmuellerAcSmartLive.interpret(regs)
    assert reading.phases_set == 1 and not reading.phases_temporary
    regs[319] = 0  # a wallbox connected to one phase cannot switch
    assert WeidmuellerAcSmartLive.interpret(regs).phases_set is None


async def test_the_owner_switches_the_phases_while_idle(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    wallbox.regs.update({317: 1, 318: 1})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            assert wallboxes.view()["wallboxes"][0]["phases"]
            assert wallboxes.fresh(wb).phases_set == 3
            assert await wallboxes.set_phases(wb.id, 1, source="test") == {"dry_run": False, "paused": False}
            assert (wallbox.regs[317], wallbox.regs[702]) == (0, 16)  # no pause needed without a charge
            assert wallbox_log(runtime) == [("phases", 1, False, "ok")]
            assert runtime.storage.control_log(1)[0]["details"]["from"]["value"] == 3
            # three phases also set the load management's phases, which may still hold one phase
            wallbox.regs[318] = 0
            assert await wallboxes.set_phases(wb.id, 3) == {"dry_run": False, "paused": False}
            assert (wallbox.regs[317], wallbox.regs[318]) == (1, 1)
            assert [w[:2] for w in wallbox.writes] == [(317, 0), (317, 1), (318, 1)]  # 318 only after 317
            for wrong in (2, 0, "3", None, True, 3.5):
                with pytest.raises(ValueError, match="1 oder 3"):
                    await wallboxes.set_phases(wb.id, wrong)
        finally:
            runtime.storage.close()


async def test_a_running_charge_pauses_for_the_switch_and_goes_on(tmp_path, monkeypatch):
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    wallbox = SimulatedWeidmueller(settable=True, charging=True)
    wallbox.regs.update({317: 1, 318: 1, 702: 13})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            assert await wallboxes.set_phases(wb.id, 1, source="test") == {"dry_run": False, "paused": True}
            # 0 A first, the phases while nothing is offered to the car, then the owner's current again
            assert wallbox.writes == [(702, 0, 16), (317, 0, 0), (702, 13, 0)]
            assert wallbox.regs[702] == 13
            assert wallbox_log(runtime) == [
                ("user_limit", 0, False, "ok: Ladepause für die Phasenumschaltung"),
                ("user_limit", 13, False, "ok: Ladung nach der Phasenumschaltung fortgesetzt"), ("phases", 1, False, "ok")]
        finally:
            runtime.storage.close()


async def until_written(wallbox, register):
    async with asyncio.timeout(5):
        while register not in [w[0] for w in wallbox.writes]:
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("limit", [13, 0])
async def test_no_current_until_the_wallbox_had_time_to_switch(tmp_path, monkeypatch, limit):
    """#769: an owner saw the new phases on the wallbox only 3 to 5 s after the write. Until then no current is set,
    neither the one from before the pause nor one the owner chooses meanwhile."""
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    monkeypatch.setattr("openampere.wallbox.native.PHASE_SETTLE_S", 0.4)
    wallbox = SimulatedWeidmueller(settable=True)
    wallbox.regs.update({301: ord("B"), 317: 1, 318: 1, 702: limit})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            switch = asyncio.create_task(wallboxes.set_phases(wb.id, 1))
            await until_written(wallbox, 317)
            chosen = asyncio.create_task(wallboxes.set_user_limit(wb.id, 8))
            await asyncio.sleep(0.2)
            assert wallbox.writes[-1][0] == 317 and wallbox.regs[702] == 0
            assert (await switch)["paused"] is bool(limit)
            await chosen
            assert [w[:2] for w in wallbox.writes] == (
                [(702, 0), (317, 0), (702, 13), (702, 8)] if limit else [(317, 0), (702, 8)])
        finally:
            runtime.storage.close()


async def test_a_lost_answer_to_the_switch_waits_too(tmp_path, monkeypatch):
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    monkeypatch.setattr("openampere.wallbox.native.PHASE_SETTLE_S", 0.3)
    wallbox = SimulatedWeidmueller(settable=True, charging=True)
    wallbox.regs.update({317: 1, 318: 1, 702: 13})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb, lost, make = wallboxes.wallboxes[0], [], wallboxes._setting_writer

        def losing(*args):
            writer = make(*args)
            write = writer.set

            async def written_but_no_answer(values):
                back = await write(values)
                if 317 not in values:
                    return back
                lost.append(time.monotonic())
                raise WallboxUnreachable("keine Antwort")
            writer.set = written_but_no_answer
            return writer
        monkeypatch.setattr(wallboxes, "_setting_writer", losing)
        try:
            with pytest.raises(ValueError, match="keine Antwort"):
                await wallboxes.set_phases(wb.id, 1)
            assert time.monotonic() - lost[0] >= 0.3 and wallbox.regs[702] == 13
        finally:
            runtime.storage.close()


async def test_a_stop_after_the_switch_does_not_shorten_the_wait(tmp_path, monkeypatch):
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    monkeypatch.setattr("openampere.wallbox.native.PHASE_SETTLE_S", 0.4)
    wallbox = SimulatedWeidmueller(settable=True, charging=True)
    wallbox.regs.update({317: 1, 318: 1, 702: 13})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            switch = asyncio.create_task(wallboxes.set_phases(wb.id, 1))
            await until_written(wallbox, 317)
            await asyncio.sleep(0.1)
            switch.cancel()
            await asyncio.sleep(0.1)
            assert wallbox.regs[702] == 0
            with pytest.raises(asyncio.CancelledError):
                await switch
            assert wallbox.regs[702] == 13 and runtime.storage.get_meta("wallbox_phase_pause") == {}
            assert wallbox_log(runtime) == [
                ("user_limit", 0, False, "ok: Ladepause für die Phasenumschaltung"),
                ("user_limit", 13, False, "ok: Ladung nach der Phasenumschaltung fortgesetzt"), ("phases", 1, False, "ok")]
            # killed right after the switch and started again: the rest of the wait counts too
            monkeypatch.setattr("openampere.wallbox.native.PHASE_SETTLE_S", 15)
            runtime.storage.set_meta("wallbox_phase_pause", {wb.id: {"limit": 13, "at": time.time()}})
            wallbox.regs[702] = 0
            await wallboxes.read(wb)
            await wallboxes.retire()
            assert wallbox.regs[702] == 0 and wb.id in runtime.storage.get_meta("wallbox_phase_pause")
        finally:
            runtime.storage.close()


async def test_a_plugged_in_car_pauses_too_and_an_unknown_current_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    wallbox = SimulatedWeidmueller(settable=True)
    wallbox.regs.update({317: 1, 318: 0})  # one phase until a restart
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            assert not wallboxes.live[wb.id].reading.connected  # no car in the last reading
            wallbox.regs[301] = ord("B")  # plugged in since: read again right before the switch
            assert await wallboxes.set_phases(wb.id, 1) == {"dry_run": False, "paused": True}  # stores one phase
            assert [w[:2] for w in wallbox.writes] == [(702, 0), (317, 0), (702, 16)]
            wallbox.regs.update({700: 0, 701: 0})  # the limits are not plausible: no current known to go back to
            with pytest.raises(ValueError, match="nennt gerade ihren Ladestrom nicht"):
                await wallboxes.set_phases(wb.id, 3)
            assert len(wallbox.writes) == 3
        finally:
            runtime.storage.close()


async def test_no_switch_while_the_car_still_draws_current_after_the_pause(tmp_path, monkeypatch):
    """#748: the pause is read back and the current measured again before the phases switch."""
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    wallbox = SimulatedWeidmueller(charging=True, settable=True)
    wallbox.regs.update({317: 1, 318: 1})
    wallbox.ignores_pause = True  # e.g. another client or the firmware: the car goes on drawing 16 A
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            with pytest.raises(ValueError, match="lädt trotz der Ladepause"):
                await wallboxes.set_phases(wb.id, 1)
            assert [w[:2] for w in wallbox.writes] == [(702, 0), (702, 16)]  # no phase write, the charge goes on
            assert wallbox.regs[317] == 1
            assert runtime.storage.get_meta("wallbox_phase_pause") == {}
        finally:
            runtime.storage.close()


async def test_no_switch_while_current_flows_though_the_wallbox_reports_the_pause(tmp_path, monkeypatch):
    """#748: the currents as measured count, not the reading that sets them to 0 once the wallbox reports a pause."""
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    wallbox = SimulatedWeidmueller(charging=True, settable=True)
    wallbox.regs.update({317: 1, 318: 1})
    wallbox.ignores_pause = True  # reports the pause (302 = 12), the car still draws 16 A
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            with pytest.raises(ValueError, match="lädt trotz der Ladepause"):
                await wallboxes.set_phases(wb.id, 1)
            assert wallbox.regs[317] == 1
        finally:
            runtime.storage.close()


async def test_a_leftover_pause_waits_for_a_poll(tmp_path, monkeypatch):
    """#748: no extra connection while the wallbox is away: the resume waits until a poll found it answering."""
    wallbox = SimulatedWeidmueller(settable=True)
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            runtime.storage.set_meta("wallbox_phase_pause", {wb.id: {"limit": 13, "at": time.time()}})
            wallbox.regs[702] = 0
            wallboxes.live[wb.id].updated = 0  # the last poll is old: the wallbox may be away
            await wallboxes.retire()
            assert wallbox.regs[702] == 0 and wb.id in runtime.storage.get_meta("wallbox_phase_pause")
        finally:
            runtime.storage.close()


async def test_a_pause_cut_short_by_a_stop_is_resumed(tmp_path, monkeypatch):
    """#748: OpenAmpere stops during the pause: the resume still runs, and one left over is finished after a start,
    only while the wallbox still holds the pause."""
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 30)
    wallbox = SimulatedWeidmueller(charging=True, settable=True)
    wallbox.regs.update({317: 1, 318: 1})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            switch = asyncio.create_task(wallboxes.set_phases(wb.id, 1))
            while not wallbox.writes:
                await asyncio.sleep(0.01)
            switch.cancel()  # OpenAmpere stops during the pause
            with pytest.raises(asyncio.CancelledError):
                await switch
            assert wallbox.regs[702] == 16 and wallbox.regs[317] == 1  # resumed, not switched

            # one left over from a stop the resume did not survive: finished after the start
            pending = {wb.id: {"limit": 13, "at": time.time() - 60}}
            runtime.storage.set_meta("wallbox_phase_pause", pending)
            wallbox.regs[702] = 0
            await wallboxes.read(wb)  # resumed only after a poll found it answering
            await wallboxes.retire()
            assert wallbox.regs[702] == 13 and runtime.storage.get_meta("wallbox_phase_pause") == {}
            # a current the owner chose since stays
            runtime.storage.set_meta("wallbox_phase_pause", pending)
            wallbox.regs[702] = 10
            await wallboxes.read(wb)  # resumed only after a poll found it answering
            await wallboxes.retire()
            assert wallbox.regs[702] == 10 and runtime.storage.get_meta("wallbox_phase_pause") == {}
            # after an hour a 0 A may be the owner's own pause: it stays
            runtime.storage.set_meta("wallbox_phase_pause", {wb.id: {"limit": 13, "at": time.time() - 3700}})
            wallbox.regs[702] = 0
            await wallboxes.read(wb)  # resumed only after a poll found it answering
            await wallboxes.retire()
            assert wallbox.regs[702] == 0 and runtime.storage.get_meta("wallbox_phase_pause") == {}
            # a pause the owner sets through OpenAmpere wins over one still to be resumed
            runtime.storage.set_meta("wallbox_phase_pause", pending)
            wallbox.regs[702] = 16
            await wallboxes.read(wb)
            await wallboxes.set_user_limit(wb.id, 0)
            assert runtime.storage.get_meta("wallbox_phase_pause") == {}
            await wallboxes.read(wb)  # resumed only after a poll found it answering
            await wallboxes.retire()
            assert wallbox.regs[702] == 0
            # a reading from before the pause (it still shows the owner's current) decides nothing
            await wallboxes.read(wb)
            runtime.storage.set_meta("wallbox_phase_pause", {wb.id: {"limit": 13, "at": time.time() + 1}})
            await wallboxes.retire()
            assert wb.id in runtime.storage.get_meta("wallbox_phase_pause")
            # with the master switch off it switches nothing on: the pause stays until the owner sets a current
            runtime.storage.set_meta("wallbox_phase_pause", pending)
            runtime.config.control.enabled = False
            await wallboxes.read(wb)
            await wallboxes.retire()
            assert wallbox.regs[702] == 0 and wb.id in runtime.storage.get_meta("wallbox_phase_pause")
        finally:
            runtime.storage.close()


async def test_a_refused_switch_still_resumes_the_charge(tmp_path, monkeypatch):
    monkeypatch.setattr("openampere.wallbox.native.PHASE_PAUSE_S", 0)
    wallbox = SimulatedWeidmueller(settable=True, charging=True)
    wallbox.regs.update({317: 0, 318: 0})
    wallbox.SETTABLE = (318, 702)  # 317 refused, as a firmware might
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        wb = wallboxes.wallboxes[0]
        try:
            with pytest.raises(ValueError, match="nicht angenommen"):
                await wallboxes.set_phases(wb.id, 3)
            assert (wallbox.regs[317], wallbox.regs[702]) == (0, 16)  # unchanged, and charging again at 16 A
            assert [e[0] for e in wallbox_log(runtime)] == ["user_limit", "user_limit", "phases"]
            assert wallbox_log(runtime)[-1][3].startswith("Fehler")
        finally:
            runtime.storage.close()


async def test_the_phases_need_the_master_switch_and_only_log_in_test_mode(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    wallbox.regs.update({317: 1, 318: 1})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox, dry_run=True)
    async with server:
        wb_id = wallboxes.wallboxes[0].id
        try:
            assert await wallboxes.set_phases(wb_id, 1) == {"dry_run": True}
            assert wallbox.regs[317] == 1 and wallbox.writes == []
            assert wallbox_log(runtime) == [("phases", 1, True, "nicht gesendet (Testmodus)")]
            runtime.config.control.enabled = False
            with pytest.raises(ValueError, match="ausgeschaltet"):
                await wallboxes.set_phases(wb_id, 1)
        finally:
            runtime.storage.close()


async def test_no_switch_on_a_wallbox_connected_to_one_phase(tmp_path, monkeypatch):
    wallbox = SimulatedWeidmueller(settable=True)
    wallbox.regs.update({317: 0, 319: 0})
    server, runtime, wallboxes = await settable_wallboxes(tmp_path, monkeypatch, wallbox)
    async with server:
        try:
            with pytest.raises(ValueError, match="einphasig angeschlossen"):
                await wallboxes.set_phases(wallboxes.wallboxes[0].id, 3)
            assert wallbox.writes == []
        finally:
            runtime.storage.close()
