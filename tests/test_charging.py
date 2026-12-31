# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
import asyncio
from datetime import datetime

import pytest

from openampere.charging import GridCharging
from openampere.diagnostics import Diagnostics
from openampere.runtime import Runtime
from openampere.storage import QUARTER, Storage

from test_settings_control import start_sim, wait_connected
from waiting import wait_for


async def connected(tmp_path):
    sim, server, port = await start_sim()
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2,
                                   "control.enabled": True})
    async def cleanup():
        await runtime.collector.stop()
        server.close()
    await wait_connected(runtime, cleanup=cleanup)
    return sim, server, runtime


async def test_window_charging_respects_test_mode_and_stops(tmp_path):
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            charging = GridCharging(runtime)
            with pytest.raises(ValueError, match="rechtlichen"):
                charging.save({"enabled": True, "mode": "window"})
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            # window 0-0 covers the whole day; test mode: only logged
            await charging.tick()
            assert not sim.energy.remote_enabled
            assert runtime.storage.control_log()[0]["dry_run"]
            assert runtime.storage.last_control("grid_charging", "Laden gestartet") is None  # test mode does not count
            assert runtime.storage.get_meta("remote_command") is None

            await runtime.update_settings({"control.dry_run": False})
            await charging.tick()
            assert charging.active and sim.energy.remote_enabled and sim.energy.remote_power_w == -3000
            # remembered beyond a restart, so the diagnostics can tell OpenAmpere's command from another device's (#135)
            assert runtime.storage.get_meta("remote_command")["power_w"] == -3000
            assert runtime.storage.last_control("grid_charging", "Laden gestartet") is not None

            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert not charging.active and not sim.energy.remote_enabled
            results = [e["result"] for e in runtime.storage.control_log() if e["action"] == "grid_charging"]
            assert results[0].startswith("Laden beendet") and results[1].startswith("Laden gestartet")
        finally:
            await runtime.collector.stop()


async def test_cheapest_quarters_are_chosen(tmp_path):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
    now = datetime(2026, 6, 1, 20, 0, tzinfo=runtime.tz).timestamp()
    # prices for the night: cheapest at 2-3 o'clock
    rows = [(int(now) + i * QUARTER, 100.0 - (40 if 24 <= i < 28 else 0)) for i in range(40)]
    runtime.storage.save_prices(rows)
    charging = GridCharging(runtime)
    charging.save({"enabled": False, "mode": "cheapest", "ready_by": 6, "target_soc": 60, "battery_kwh": 10,
                   "power_w": 4000})
    plan = charging.plan(now, 50)  # 1 kWh / 0.92 -> 1087 Wh -> 2 quarters at 4 kW
    assert plan["quarters"] == [int(now) + 24 * QUARTER, int(now) + 25 * QUARTER]
    assert charging.plan(now, 60)["quarters"] == []
    charging.save({**charging.view(now)["settings"], "max_price_ct": 10})
    assert charging.plan(now, 50)["reason"] == "Kein Zeitraum unter deinem Höchstpreis"


async def test_every_quarter_below_the_maximum_price_is_chosen(tmp_path):
    """#749: on request, every quarter hour at or below the maximum price, not only the cheapest ones needed."""
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
    now = datetime(2026, 6, 1, 20, 0, tzinfo=runtime.tz).timestamp()
    # two price valleys (about 27 ct) between quarter hours of about 32 ct
    valleys = [*range(4, 8), *range(24, 28)]
    runtime.storage.save_prices([(int(now) + i * QUARTER, 60.0 if i in valleys else 100.0) for i in range(40)])
    charging = GridCharging(runtime)
    settings = {"enabled": False, "mode": "cheapest", "ready_by": 6, "target_soc": 60, "battery_kwh": 10,
                "power_w": 4000, "max_price_ct": 28}
    charging.save(settings)
    assert charging.plan(now, 50)["quarters"] == [int(now) + 4 * QUARTER, int(now) + 5 * QUARTER]  # only as needed

    charging.save({**settings, "every_below_max": True})
    plan = charging.plan(now, 50)
    assert plan["quarters"] == [int(now) + i * QUARTER for i in valleys]
    assert plan["reason"] == "jede Viertelstunde bis zu deinem Höchstpreis"
    assert charging.plan(now, 60)["quarters"] == []  # the target still ends it
    # without a maximum price there is nothing to compare with: the cheapest quarter hours as before
    charging.save({**settings, "every_below_max": True, "max_price_ct": None})
    assert len(charging.plan(now, 50)["quarters"]) == 2
    with pytest.raises(ValueError, match="Ungültige"):
        charging.save({**settings, "every_below_max": "true"})  # only a real yes/no


@pytest.mark.parametrize("mode", ["window", "cheapest"])
async def test_a_reached_target_starts_charging_again_only_well_below_it(tmp_path, mode):
    """#700: one percent the house takes after the target must not start charging again; on SAJ each start writes the
    stored time slot."""
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
    now = datetime(2026, 6, 1, 20, 0, tzinfo=runtime.tz).timestamp()
    runtime.storage.save_prices([(int(now) + i * QUARTER, 100.0) for i in range(40)])
    charging = GridCharging(runtime)
    charging.save({"enabled": False, "mode": mode, "window_start": 0, "window_end": 0, "ready_by": 6,
                   "target_soc": 80, "battery_kwh": 10, "power_w": 4000})
    assert charging.plan(now, 79)["quarters"]  # not reached yet: one percent missing is charged
    assert charging.plan(now, 80)["reason"] == "Ladeziel 80 % erreicht"
    for soc in (79, 76):
        assert charging.plan(now, soc) == {"quarters": [], "reason": "Ladeziel 80 % erreicht"}, soc
    assert charging.plan(now, 75)["quarters"]
    assert charging.plan(now, 79)["quarters"]  # charging again: on up to the target
    assert charging.plan(now, 80)["quarters"] == []
    charging.save({**charging.view(now)["settings"], "target_soc": 90})
    assert charging.plan(now, 80)["quarters"]  # a new target is not reached yet


async def test_charging_power_is_limited_by_the_battery(tmp_path):
    """A 6.6 kWh battery allows 5.5 kW even on a 12 kW inverter (datasheet, #23)."""
    from openampere.charging import validate
    with pytest.raises(ValueError, match="5500 W"):
        validate({"power_w": 6000}, 12_000, 5_500)
    assert validate({"power_w": 5500}, 12_000, 5_500).power_w == 5500
    assert validate({"power_w": 12000}, 12_000, None).power_w == 12000  # battery limit unknown: the inverter's
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    await runtime.update_settings({"battery.max_charge_kw": 5.5})
    with pytest.raises(ValueError, match="zulässige Ladeleistung"):
        GridCharging(runtime).save({"power_w": 8000})


async def test_grid_charging_stays_within_section_14a(tmp_path):
    """#834: with the setting never above 4.2 kW; the owner's power is kept and counts again without it."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 6000})
            await charging.tick()
            assert sim.energy.remote_power_w == -6000
            await runtime.update_settings({"grid.section_14a": True})  # also while it charges
            await charging.tick()
            assert charging.active and sim.energy.remote_power_w == -4200
            assert charging.view()["settings"]["power_w"] == 6000
            await runtime.update_settings({"grid.section_14a": False})
            await charging.tick()
            assert sim.energy.remote_power_w == -6000
            charging.save({**charging.view()["settings"], "power_w": 3000})
            await runtime.update_settings({"grid.section_14a": True})  # a lower power stays as it is
            await charging.tick()
            assert sim.energy.remote_power_w == -3000
        finally:
            await charging.stop("Test")
            await runtime.collector.stop()


async def test_a_quarter_hour_that_started_charging_is_charged_to_its_end(tmp_path):
    """#816: up to 10 % below the target one quarter hour is enough here, below that two. With a little more in the
    battery the current one was not needed any more, so charging ended, the battery lost it and charging started again,
    every minute; on SAJ each time with writes to stored registers."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
            night = datetime(2026, 12, 7, 4, 0, tzinfo=runtime.tz).timestamp()
            # the second quarter hour is the cheapest, the first one the next
            runtime.storage.save_prices([(int(night) + i * QUARTER, p) for i, p in enumerate((60, 50, 90, 90, 90, 90))])
            charging = GridCharging(runtime)
            settings = {"enabled": True, "legal_confirmed": True, "mode": "cheapest", "ready_by": 5.5,
                        "target_soc": 98, "battery_kwh": 9.2, "power_w": 4000}
            charging.save(settings)
            for minute in range(8):
                await reading(runtime, sim, soc=87 if minute % 2 == 0 else 89, battery_w=-4000, pv_w=0, house_w=500)
                await charging.tick(now=night + minute * 60)
                assert charging.active, minute
            assert [r for r in grid_results(runtime) if r.startswith("Laden")] == ["Laden gestartet (günstigste Viertelstunden)"]
            charging.save({**settings, "max_price_ct": 1})  # new settings apply at once
            await charging.tick(now=night + 600)
            assert not charging.active
        finally:
            await runtime.collector.stop()


async def test_cheapest_quarters_with_a_time_tariff(tmp_path):
    """A night tariff without exchange prices: charging picks the night window (#24)."""
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "time", "price_ct": 32, "feed_in_ct": 8,
                           "windows": [{"from": "02:00", "to": "04:00", "price_ct": 10}]}])
    now = datetime(2026, 6, 1, 20, 0, tzinfo=runtime.tz).timestamp()
    charging = GridCharging(runtime)
    charging.save({"enabled": False, "mode": "cheapest", "ready_by": 6, "target_soc": 60, "battery_kwh": 10,
                   "power_w": 4000})
    night = datetime(2026, 6, 2, 2, 0, tzinfo=runtime.tz).timestamp()
    assert charging.plan(now, 50)["quarters"] == [int(night), int(night) + QUARTER]


async def test_leftover_remote_control_is_switched_off_later(tmp_path):
    """#141: the watchdog may leave the remote control on. A switch-off that was skipped (restart, new driver object
    after an IP change) or failed is done later, but only for OpenAmpere's own values, never the smartbox's."""
    from openampere.drivers.modbus import ModbusTransientError
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert charging.active and sim._get_setting("remote_enable") == 5  # target battery (#509)
            driver = getattr(runtime.collector.driver, "_driver", runtime.collector.driver)

            # switching off fails once: logged, and done on the next tick
            write = driver._write
            async def broken(reg, value):
                raise ModbusTransientError("timeout")
            driver._write = broken
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert not charging.active and sim._get_setting("remote_enable") == 5
            assert runtime.storage.control_log()[0]["result"].startswith("Beenden fehlgeschlagen")
            # why charging ended is in the entry as well (#322)
            assert "Grund für das Ende: Laden aus dem Netz ist aus" in runtime.storage.control_log()[0]["result"]
            driver._write = write
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0
            assert runtime.storage.get_meta("remote_command")["released"]

            # restart (or a new driver object): the in-memory flag is gone, the inverter still has 5 / 180 s
            charging.save({**charging.view()["settings"], "enabled": True})
            await charging.tick()
            assert sim._get_setting("remote_enable") == 5 and sim._get_setting("remote_timeout") == 180
            driver._remote_owned = None
            charging = GridCharging(runtime)
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0 and not sim.energy.remote_enabled
            assert runtime.storage.control_log()[0]["result"].startswith("Fernsteuerung nachträglich abgeschaltet")
            await charging.tick()  # nothing left to do: no further entries
            assert runtime.storage.control_log()[0]["result"].startswith("Fernsteuerung nachträglich abgeschaltet")

            # a leftover of an older version (1 = target AC, 180 s) is OpenAmpere's as well (#509)
            runtime.storage.set_meta("remote_command", {**runtime.storage.get_meta("remote_command"), "released": None})
            settings = sim.map.settings
            sim._put("remote_timeout", 180, settings)
            sim._put("remote_enable", 1, settings)
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0

            # the smartbox took over (on = 5, 30 s): never switched off by OpenAmpere
            runtime.storage.set_meta("remote_command", {**runtime.storage.get_meta("remote_command"), "released": None})
            sim._put("remote_timeout", 30, settings)
            sim._put("remote_enable", 5, settings)
            await charging.tick()
            assert sim._get_setting("remote_enable") == 5
            assert runtime.storage.get_meta("remote_command")["released"]
        finally:
            await runtime.collector.stop()


async def test_charging_falls_back_to_target_ac_and_says_so(tmp_path):
    """#509: without a readable 46007 grid charging goes on with 1 (target AC) as before, and the control log says
    why and what it means in the sun, also when it happens during a charge. With target battery there is no such
    entry, nor for a 46007 that does not answer once."""
    from openampere.drivers.modbus import ModbusTransientError
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert charging.active and sim._get_setting("remote_enable") == 5
            assert not any("Ziel" in e["result"] for e in runtime.storage.control_log())
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()

            driver = getattr(runtime.collector.driver, "_driver", runtime.collector.driver)
            # 46007 does not answer for now: target AC for this command only, nothing logged
            read_reg = driver._read_reg

            async def no_answer(reg, function=3):
                if reg.address == 46007:
                    raise ModbusTransientError("timeout")
                return await read_reg(reg, function)
            driver._read_reg, driver._battery_target = no_answer, None
            charging.save({**charging.view()["settings"], "enabled": True})
            await charging.tick()
            assert charging.active and sim._get_setting("remote_enable") == 1
            assert not any("Ziel" in e["result"] for e in runtime.storage.control_log())
            driver._read_reg = read_reg
            await charging.tick()
            assert sim._get_setting("remote_enable") == 5

            # later in the same charge a new connection finds no countdown: logged then, not only at the start
            del sim.regs[46007]
            driver._battery_target = None
            await charging.tick()
            assert charging.active and sim._get_setting("remote_enable") == 1
            note = runtime.storage.control_log()[0]["result"]
            assert note.startswith("Lädt mit Ziel Wechselrichter-Ausgang statt Speicher: Der Wechselrichter meldet "
                                   "keinen Zähler der Zeitbegrenzung (46007)")
            assert "regelt der Wechselrichter die Solaranlage ab" in note
            # the app's headline says what it means, the note below it only why (#509)
            from openampere.i18n import log_note
            assert log_note(note, "en").startswith("The inverter reports no countdown of the time limit (46007)")
            await charging.tick()  # once per charge
            assert sum("Ziel" in e["result"] for e in runtime.storage.control_log()) == 1
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0
        finally:
            await runtime.collector.stop()


async def test_values_brought_back_after_an_inverter_restart_are_switched_off(tmp_path):
    """#143: the inverter may restore OpenAmpere's values (1 / 180 s) after its own restart, after OpenAmpere had
    switched them off. For a few minutes after a new connection they are switched off again, others' never."""
    import time

    from openampere.charging import AFTER_CONNECT_S
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0 and runtime.storage.get_meta("remote_command")["released"]
            entries = len(runtime.storage.control_log())
            settings, collector = sim.map.settings, runtime.collector

            def restore(enable, timeout):
                sim._put("remote_power", 0, settings)
                sim._put("remote_timeout", timeout, settings)
                sim._put("remote_enable", enable, settings)

            # long-standing connection: read only, nothing written
            collector.connected_at = time.time() - 2 * AFTER_CONNECT_S
            restore(1, 180)
            await charging.tick()
            assert sim._get_setting("remote_enable") == 1

            # new connection (the inverter restarted): OpenAmpere's values are switched off and logged
            collector.connected_at = time.time()
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0
            assert len(runtime.storage.control_log()) == entries + 1
            assert "wieder eingeschaltet" in runtime.storage.control_log()[0]["result"]
            await charging.tick()  # nothing left to do: no further entries
            assert len(runtime.storage.control_log()) == entries + 1
            # the same for this version's values (5 = target battery, #509)
            restore(5, 180)
            await charging.tick()
            assert sim._get_setting("remote_enable") == 0

            # the smartbox's values are never touched
            restore(5, 30)
            await charging.tick()
            assert sim._get_setting("remote_enable") == 5
            # OpenAmpere never sent a command: not its values, even with 1 / 180 s
            runtime.storage.set_meta("remote_command", None)
            restore(1, 180)
            await charging.tick()
            assert sim._get_setting("remote_enable") == 1
        finally:
            await runtime.collector.stop()


# #218: a normal end of charge is not a fault
async def battery(runtime, sim, soc, power_w):
    """Sets what the simulated inverter reports and waits until OpenAmpere has read it."""
    sim.energy.soc, sim.energy.battery_w = soc, power_w
    sim.update_registers()
    def updated():
        snap = runtime.collector.latest
        return snap and snap.battery_soc == pytest.approx(soc, abs=0.5) and snap.battery_power == pytest.approx(power_w, abs=50)
    await wait_for(updated, f"reading with {soc} % and {power_w} W")


async def charging_session(tmp_path, max_soc=100):
    sim, server, runtime = await connected(tmp_path)
    sim.energy.max_soc = max_soc
    sim._sync_settings_to_registers()
    await runtime.update_settings({"control.dry_run": False})
    charging = GridCharging(runtime)
    charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0, "window_end": 0,
                   "target_soc": 100, "power_w": 3000})
    return sim, server, runtime, charging


async def test_charging_that_tapers_near_full_is_not_a_fault(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 90, -3000)
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)  # charges: checked once
            await battery(runtime, sim, 97, -80)  # the battery management tapers near full
            await charging.tick(now=10_200)
            await charging.tick(now=10_300)
            assert charging.active and charging.last_error is None and charging.settings.enabled
        finally:
            await runtime.collector.stop()


async def test_the_inverters_charge_limit_pauses_grid_charging_without_switching_it_off(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path, max_soc=80)
    async with server:
        try:
            await battery(runtime, sim, 78, 0)  # below the target of 100 %, but the inverter stops at 80 %
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)
            assert not charging.active and charging.last_error is None and charging.settings.enabled
            assert not sim.energy.remote_enabled
            assert "keine Ladung mehr an" in runtime.storage.control_log()[0]["result"]
            await charging.tick(now=10_130)
            assert not charging.active  # does not start again at the same level
            await battery(runtime, sim, 70, 400)  # the house used some of it: grid charging tries again
            await charging.tick(now=10_160)
            assert charging.active and sim.energy.remote_enabled
        finally:
            await runtime.collector.stop()


async def test_a_battery_at_its_reserve_gets_longer_to_wake_up(tmp_path):
    """Some batteries switch themselves off at the reserve and need a few minutes to take a charge again (#666)."""
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 12, 0)  # the simulator's reserve is 10 %
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)
            await charging.tick(now=10_300)
            assert charging.active and charging.last_error is None and charging.settings.enabled
            await battery(runtime, sim, 13, -3000)  # awake: charges
            await charging.tick(now=10_400)
            assert charging.active and charging.verified
        finally:
            await runtime.collector.stop()


async def test_a_battery_at_its_reserve_that_never_charges_still_stops_grid_charging(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 12, 0)
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)
            assert charging.active
            await charging.tick(now=10_700)
            assert not charging.active and "lädt trotz Befehl nicht" in (charging.last_error or "")
            assert not charging.settings.enabled
        finally:
            await runtime.collector.stop()


async def test_a_battery_that_does_not_charge_at_all_still_stops_grid_charging(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 50, 0)
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)
            assert not charging.active and "lädt trotz Befehl nicht" in (charging.last_error or "")
            assert not charging.settings.enabled
            seen = runtime.storage.get_meta("grid_charging_failed")["main"]  # for the diagnostics (#801)
            assert (seen["after_s"], seen["wanted_w"], round(seen["soc"])) == (100, 3000, 50) and "command" not in seen
        finally:
            await runtime.collector.stop()


# #242: the inverter does not respect its charge limit while it is charged by remote control
async def test_grid_charging_stops_at_the_inverters_charge_limit(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path, max_soc=80)
    async with server:
        try:
            await battery(runtime, sim, 70, -3000)
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)  # charges: checked
            assert charging.active and sim.energy.remote_enabled
            await battery(runtime, sim, 80.5, -3000)  # past the limit, the inverter would go on to 100 %
            await charging.tick(now=10_200)
            assert not charging.active and not sim.energy.remote_enabled
            assert charging.settings.enabled and charging.last_error is None
            assert charging.view(now=10_200)["plan"]["reason"] == "Ladegrenze des Wechselrichters (80 %) erreicht"
        finally:
            await runtime.collector.stop()


async def test_grid_charging_does_not_start_above_the_inverters_charge_limit(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path, max_soc=80)
    async with server:
        try:
            await battery(runtime, sim, 82, 0)
            await charging.tick(now=10_000)
            assert not charging.active and not sim.energy.remote_enabled
        finally:
            await runtime.collector.stop()


async def test_the_pause_at_the_limit_is_shown_and_ends_with_new_settings(tmp_path):
    sim, server, runtime, charging = await charging_session(tmp_path, max_soc=100)
    async with server:
        try:
            await battery(runtime, sim, 97, 0)  # full: takes no more
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)
            assert charging.full_at_soc is not None
            assert "keine Ladung mehr an" in charging.view(now=10_100)["plan"]["reason"]
            charging.save({**charging.view()["settings"], "target_soc": 90})
            assert charging.full_at_soc is None
        finally:
            await runtime.collector.stop()


@pytest.mark.parametrize("field", ["enabled", "legal_confirmed"])
@pytest.mark.parametrize("value", ["false", "0", 1, None])
def test_only_real_yes_or_no_switches_grid_charging(field, value):
    from openampere.charging import validate
    with pytest.raises(ValueError):
        validate({"enabled": False, "legal_confirmed": True, field: value}, 10_000)


async def test_a_refused_command_shows_a_sentence_for_the_owner_not_the_technical_error(tmp_path):
    """The inverter's own error text goes to the log; the app gets a German sentence (code scanning)."""
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 50, 0)

            async def refused(*args):
                raise RuntimeError("Traceback: internal detail 0xdeadbeef")
            runtime.collector.driver.set_remote_power = refused
            await charging.tick(now=10_000)
            error = charging.view(now=10_000)["last_error"]
            assert error.startswith("Befehl abgelehnt: ") and "0xdeadbeef" not in error
        finally:
            await runtime.collector.stop()


async def test_a_command_that_half_worked_is_switched_off_at_once(tmp_path):
    """The remote control was switched on, but the power was refused (e.g. a gateway that rejects writing several
    registers): the inverter must not stay under remote control with whatever power is set in it."""
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 50, 0)
            driver = getattr(runtime.collector.driver, "_driver", runtime.collector.driver)
            write = driver._write

            async def refuse_power(reg, value):
                if reg is driver.map.settings["remote_power"]:
                    raise RuntimeError("illegal function")
                await write(reg, value)
            driver._write = refuse_power
            await charging.tick(now=10_000)
            assert sim._get_setting("remote_enable") == 0 and not charging.active
            assert charging.view(now=10_000)["last_error"].startswith("Befehl abgelehnt: ")
            results = [e["result"] for e in runtime.storage.control_log() if e["action"] == "grid_charging"]
            assert any(r.startswith("Befehl abgelehnt") for r in results)

            entries = len(runtime.storage.control_log())
            await charging.tick(now=10_030)  # not again in the same quarter
            assert sim._get_setting("remote_enable") == 0 and len(runtime.storage.control_log()) == entries
        finally:
            await runtime.collector.stop()


async def test_switching_off_during_a_tick_does_not_leave_the_remote_control_on(tmp_path):
    """The owner switches grid charging off while a tick is writing the command: the stop must come after it."""
    sim, server, runtime, charging = await charging_session(tmp_path)
    async with server:
        try:
            await battery(runtime, sim, 50, 0)
            set_power = runtime.collector.driver.set_remote_power
            writing, go_on = asyncio.Event(), asyncio.Event()

            async def slow(power_w, timeout_s, **kwargs):
                writing.set()
                await go_on.wait()
                await set_power(power_w, timeout_s, **kwargs)
            runtime.collector.driver.set_remote_power = slow
            tick = asyncio.create_task(charging.tick(now=10_000))
            await writing.wait()
            charging.save({**charging.view(now=10_000)["settings"], "enabled": False})
            stop = asyncio.create_task(charging.stop("Laden aus dem Netz ist aus"))
            await asyncio.sleep(0.2)
            go_on.set()
            await asyncio.gather(tick, stop)
            assert not charging.active and sim._get_setting("remote_enable") == 0
        finally:
            await runtime.collector.stop()


# #320: 0.23.1 raised the backup reserve for grid charging (#315); a reserve it left raised is set back
async def raised_by_0_23_1(tmp_path, raised=61, original=20, current=61):
    sim, server, runtime = await connected(tmp_path)
    sim._put("min_soc_on_grid", current, sim.map.settings)
    sim.on_write(sim.map.settings["min_soc_on_grid"].address)
    runtime.storage.set_meta("grid_charging_reserve", {"original": original, "raised": raised, "target": 61, "ts": 1})
    runtime.storage.set_meta("grid_charging_stops_at_reserve", {"since": 1})
    await runtime.update_settings({"control.enabled": False})  # set back also with the master switch off
    return sim, server, runtime, GridCharging(runtime)


async def test_a_reserve_raised_by_0_23_1_is_set_back(tmp_path):
    sim, server, runtime, charging = await raised_by_0_23_1(tmp_path)
    async with server:
        try:
            await charging.tick(now=10_000)
            assert sim._get_setting("min_soc_on_grid") == 20
            assert runtime.storage.get_meta("grid_charging_reserve") is None
            assert runtime.storage.get_meta("grid_charging_stops_at_reserve") is None
            entry = runtime.storage.control_log()[0]
            assert entry["action"] == "grid_charging_reserve" and entry["result"] == "ok"
            assert entry["details"] == {"from": {"min_soc_on_grid": 61}, "to": {"min_soc_on_grid": 20}}
            await charging.tick(now=10_100)  # nothing left to do
            assert len([e for e in runtime.storage.control_log() if e["action"] == "grid_charging_reserve"]) == 1
        finally:
            await runtime.collector.stop()


async def test_a_reserve_changed_since_0_23_1_raised_it_stays(tmp_path):
    sim, server, runtime, charging = await raised_by_0_23_1(tmp_path, current=35)
    async with server:
        try:
            await charging.tick(now=10_000)
            assert sim._get_setting("min_soc_on_grid") == 35
            entry = runtime.storage.control_log()[0]
            assert entry["details"]["kept"] is True and "nicht zurückgestellt" in entry["result"]
            assert runtime.storage.get_meta("grid_charging_reserve") is None
        finally:
            await runtime.collector.stop()


async def test_grid_charging_does_not_touch_the_reserve_any_more(tmp_path):
    """The raising of 0.23.1 is rolled back (#320): a battery that takes no charge at 50 % ends as before #315."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await battery(runtime, sim, 50, 0)
            await charging.tick(now=10_000)
            await charging.tick(now=10_100)
            assert not charging.active and "lädt trotz Befehl nicht" in (charging.last_error or "")
            assert sim._get_setting("min_soc_on_grid") == 10
            assert not [e for e in runtime.storage.control_log() if e["action"] == "grid_charging_reserve"]
        finally:
            await runtime.collector.stop()


# #322: the control log explains what happened around grid charging
async def test_changes_of_grid_charging_are_logged_with_the_state_of_charge(tmp_path):
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            await battery(runtime, sim, 30, 0)
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 45, "power_w": 3000})
            switch = next(e for e in runtime.storage.control_log() if e["action"] == "grid_charging_switch")
            assert switch["details"]["soc"] == 30
            await charging.tick(now=10_000)
            started = next(e for e in runtime.storage.control_log()
                           if e["action"] == "grid_charging" and e["result"].startswith("Laden gestartet"))
            assert started["details"]["soc"] == 30 and started["details"]["to"]["target_soc"] == 45

            # "Laden bis" changed during the session: logged, so "Ladeziel 35 % erreicht" is explained
            await battery(runtime, sim, 33, -3000)
            charging.save({**charging.view()["settings"], "target_soc": 35}, source="Home Assistant (Zugang für Apps)")
            entry = runtime.storage.control_log()[0]
            assert entry["action"] == "grid_charging_settings"
            assert entry["details"] == {"from": {"target_soc": 45}, "to": {"target_soc": 35}, "soc": 33,
                                        "source": "Home Assistant (Zugang für Apps)"}
            count = len(runtime.storage.control_log())
            charging.save({**charging.view()["settings"]})  # nothing changed: nothing logged
            assert len(runtime.storage.control_log()) == count
        finally:
            await runtime.collector.stop()


def grid_results(runtime) -> list[str]:
    return [e["result"] for e in reversed(runtime.storage.control_log(0)) if e["action"] == "grid_charging"]


async def test_the_battery_is_held_after_the_target_until_the_window_ends(tmp_path):
    """#702: in the window the battery does not discharge into the house after the target; the remote control goes on
    with 0 W and the watchdog, and is switched off when the window ends."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                           "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True})
            at = lambda hour, minute=0: datetime(2026, 12, 7, hour, minute, tzinfo=runtime.tz).timestamp()  # noqa: E731
            assert charging.view(at(3))["hold_possible"]
            await battery(runtime, sim, 70, 0)
            await charging.tick(now=at(2))
            assert charging.active and sim.energy.remote_power_w == -3000
            await battery(runtime, sim, 80, -3000)
            await charging.tick(now=at(3))  # target reached: held, not released
            assert not charging.active and charging.holding and sim.energy.remote_enabled
            assert sim.energy.remote_power_w == 0
            assert runtime.storage.get_meta("remote_command")["hold"] and charging.pending()
            assert charging.view(at(3))["plan"]["reason"].startswith("Ladeziel erreicht, der Speicher wird")
            await charging.tick(now=at(3, 15))  # renewed for the watchdog, logged once
            await battery(runtime, sim, 76, 0)  # a little taken meanwhile (the PV of the morning, a measurement)
            await charging.tick(now=at(4))
            assert charging.holding and sim.energy.remote_power_w == 0
            await charging.tick(now=at(5))  # the window ends
            assert not charging.holding and not sim.energy.remote_enabled
            assert runtime.storage.get_meta("remote_command")["released"]
            results = grid_results(runtime)
            assert results[0].startswith("Laden gestartet") and results[1].startswith("Laden beendet: Ladeziel 80 %")
            assert results[2].startswith("Speicher wird bis zum Ende des Ladefensters gehalten")
            assert results[3].startswith("Halten des Speichers beendet: Ladefenster 2–5 Uhr zu Ende") and len(results) == 4
            end = runtime.storage.control_log(1)[0]["details"]
            assert end["to"]["held"] and end["from"] == {}  # not shown as charged from the start of the charge
        finally:
            await runtime.collector.stop()


async def test_holding_only_when_asked_in_the_window_and_logged_in_test_mode(tmp_path):
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            charging = GridCharging(runtime)
            settings = {"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                        "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True}
            charging.save(settings)
            at = lambda hour: datetime(2026, 12, 7, hour, 0, tzinfo=runtime.tz).timestamp()  # noqa: E731
            await battery(runtime, sim, 85, 0)
            await charging.tick(now=at(3))  # test mode: only logged
            assert not sim.energy.remote_enabled and not charging.holding
            entry = runtime.storage.control_log(1)[0]
            assert entry["dry_run"] and entry["result"].startswith("würde den Speicher bis zum Ende")
            await runtime.update_settings({"control.dry_run": False})
            await charging.tick(now=at(6))  # outside the window: nothing
            assert not sim.energy.remote_enabled and not charging.holding
            charging.save({**settings, "hold_in_window": False})
            await charging.tick(now=at(3))  # not asked for: as before
            assert not sim.energy.remote_enabled and not charging.holding
            charging.save({**settings, "mode": "cheapest"})
            await charging.tick(now=at(3))
            assert not sim.energy.remote_enabled
            with pytest.raises(ValueError):
                charging.save({**settings, "hold_in_window": "true"})
        finally:
            await runtime.collector.stop()


async def test_a_device_that_cannot_hold_and_a_switched_off_hold(tmp_path, monkeypatch):
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            settings = {"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                        "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True}
            charging.save(settings)
            at = lambda hour: datetime(2026, 12, 7, hour, 0, tzinfo=runtime.tz).timestamp()  # noqa: E731
            await battery(runtime, sim, 85, 0)
            driver = runtime.collector.driver._driver
            monkeypatch.setattr(type(driver), "holds_battery", False)  # e.g. a SAJ
            assert not charging.view(at(3))["hold_possible"]
            await charging.tick(now=at(3))
            assert not sim.energy.remote_enabled and not charging.holding
            monkeypatch.undo()
            await charging.tick(now=at(3))
            assert charging.holding and sim.energy.remote_enabled
            charging.save({**settings, "hold_in_window": False})  # the owner switches it off in the window
            await charging.tick(now=at(4))
            assert not charging.holding and not sim.energy.remote_enabled
            assert grid_results(runtime)[-1].startswith("Halten des Speichers beendet: Ladeziel 80 %")
        finally:
            await runtime.collector.stop()


async def test_a_refused_hold_is_switched_off_and_not_tried_again_this_quarter(tmp_path):
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                           "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True})
            at = lambda hour, minute=0: datetime(2026, 12, 7, hour, minute, tzinfo=runtime.tz).timestamp()  # noqa: E731
            await battery(runtime, sim, 85, 0)
            driver = runtime.collector.driver._driver
            calls = []

            async def refused(watts, timeout_s, restore=None):
                calls.append(watts)
                raise ConnectionError("refused")
            driver.set_remote_power = refused
            await charging.tick(now=at(3))
            await charging.tick(now=at(3, 5))
            assert calls == [0] and not charging.holding and charging.last_error.startswith("Halten abgelehnt")
            assert not sim.energy.remote_enabled
            assert grid_results(runtime)[0].startswith("Halten abgelehnt: ")  # logged, not only in the app
        finally:
            await runtime.collector.stop()


async def test_no_hold_with_the_target_ac(tmp_path):
    """#702: 0 W at the AC side curtails PV once the battery is full; only the target battery holds it."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                           "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True})
            at = lambda hour: datetime(2026, 12, 7, hour, 0, tzinfo=runtime.tz).timestamp()  # noqa: E731
            await battery(runtime, sim, 85, 0)
            driver = runtime.collector.driver._driver
            driver._no_battery_target("readback")  # a firmware that does not take the target battery
            assert not driver.holds_battery and not charging.view(at(3))["hold_possible"]
            await charging.tick(now=at(3))
            assert not charging.holding and not sim.energy.remote_enabled
        finally:
            await runtime.collector.stop()


async def test_a_fallback_to_the_target_ac_is_logged_as_a_refused_hold(tmp_path):
    """#702: an inverter that does not take the target battery falls back to the target AC; the hold is logged as
    refused with the reason. A read-back without answer is no refusal: switched off, tried again next quarter."""
    from openampere.drivers.modbus import ModbusTransientError
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                           "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True})
            at = lambda hour, minute=0: datetime(2026, 12, 7, hour, minute, tzinfo=runtime.tz).timestamp()  # noqa: E731
            await battery(runtime, sim, 85, 0)
            driver = runtime.collector.driver._driver
            enable = driver.map.settings["remote_enable"].address
            read_reg = driver._read_reg

            async def no_answer(reg, function=3):  # only the read-back of the target, the release reads again
                if reg.address == enable:
                    driver._read_reg = read_reg
                    raise ModbusTransientError("timeout")
                return await read_reg(reg, function)
            driver._read_reg, driver._battery_target = no_answer, None
            await charging.tick(now=at(3))
            assert not charging.holding and not sim.energy.remote_enabled
            assert charging.last_error is None and charging.view(at(3))["hold_possible"]
            assert grid_results(runtime) == ["Halten verschoben: Der Wechselrichter hat nicht bestätigt, dass er das "
                                             "Ziel Speicher übernommen hat. OpenAmpere versucht es in der nächsten "
                                             "Viertelstunde wieder"]
            await charging.tick(now=at(3, 5))  # not again in the same quarter
            assert len(grid_results(runtime)) == 1 and not sim.energy.remote_enabled

            async def not_taken(reg, value):
                return False
            driver._battery_target, driver._reads_back = None, not_taken
            await charging.tick(now=at(3, 15))
            assert not charging.holding and not sim.energy.remote_enabled
            assert not any(r.startswith("Fernsteuerung") for r in grid_results(runtime))
            assert grid_results(runtime)[-1] == ("Halten abgelehnt: Der Wechselrichter hält den Speicher nur mit dem "
                                                 "Ziel Speicher, das er nicht übernommen hat")
            assert not charging.view(at(3, 15))["hold_possible"]
        finally:
            await runtime.collector.stop()


async def test_a_hold_from_before_a_restart_ends_as_a_hold(tmp_path):
    """#702: after a restart in the window the hold is only in the stored command; its end is logged as the end of a
    hold, not as a remote control left on by a charge."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            settings = {"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 2,
                        "window_end": 5, "target_soc": 80, "power_w": 3000, "hold_in_window": True}
            charging = GridCharging(runtime)
            charging.save(settings)
            at = lambda hour, minute=0: datetime(2026, 12, 7, hour, minute, tzinfo=runtime.tz).timestamp()  # noqa: E731
            await battery(runtime, sim, 85, 0)
            await charging.tick(now=at(4, 55))
            assert charging.holding and sim.energy.remote_enabled
            restarted = GridCharging(runtime)  # nothing in memory, the command stored
            await restarted.tick(now=at(5, 10))
            assert not sim.energy.remote_enabled
            results = grid_results(runtime)
            assert results[-1] == "Halten des Speichers beendet: Ladefenster 2–5 Uhr zu Ende"
            assert not any(r.startswith("Fernsteuerung") for r in results)
        finally:
            await runtime.collector.stop()


async def reading(runtime, sim, *, soc, battery_w, pv_w, house_w):
    """What the simulated inverter reports, PV and house included, once OpenAmpere has read it."""
    sim.energy.soc, sim.energy.battery_w, sim.energy.pv_w, sim.energy.house_w = soc, battery_w, pv_w, house_w
    sim.update_registers()

    def updated():
        snap = runtime.collector.latest
        return (snap and snap.battery_soc == pytest.approx(soc, abs=0.5)
                and snap.battery_power == pytest.approx(battery_w, abs=50)
                and snap.pv_power == pytest.approx(pv_w, abs=50))
    await wait_for(updated, f"reading with {battery_w} W from the battery and {pv_w} W PV")


async def test_the_battery_is_held_while_electricity_is_cheap(tmp_path):
    """#725: with a dynamic tariff the battery does not discharge while electricity costs at most the owner's price;
    with a PV surplus it is let go, so it charges from the sun, and held again only after a pause."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
            noon = datetime(2026, 12, 7, 12, 0, tzinfo=runtime.tz).timestamp()
            # cheap at noon, expensive from 13 o'clock
            runtime.storage.save_prices([(int(noon) + i * QUARTER, 5.0 if i < 4 else 30.0) for i in range(8)])
            cheap = runtime.tariffs.price_at(noon, runtime.tz)
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "cheapest", "target_soc": 50,
                           "power_w": 3000, "hold_below_ct": cheap + 1})
            at = lambda minute: noon + minute * 60  # noqa: E731
            await reading(runtime, sim, soc=80, battery_w=0, pv_w=1500, house_w=1500)
            await charging.tick(now=at(0))  # the battery rests: nothing to hold
            assert not charging.holding and not sim.energy.remote_enabled
            await reading(runtime, sim, soc=80, battery_w=1000, pv_w=500, house_w=1500)
            await charging.tick(now=at(1))  # it would discharge into the house: held
            assert charging.holding and charging.hold_kind == "price" and sim.energy.remote_enabled
            assert sim.energy.remote_power_w == 0
            assert charging.view(at(1))["plan"]["reason"] == "Strom ist gerade günstig, der Speicher wird gehalten"
            await reading(runtime, sim, soc=80, battery_w=0, pv_w=500, house_w=1500)
            await charging.tick(now=at(2))  # held at 0 W: stays held, logged once
            assert charging.holding and sim.energy.remote_enabled
            # PV covers the house: let go, so the battery takes the sun's surplus; with zero feed-in the inverter
            # curtails PV to the house load during the hold, so no surplus above it shows
            await reading(runtime, sim, soc=80, battery_w=0, pv_w=1500, house_w=1500)
            await charging.tick(now=at(3))
            assert not charging.holding and not sim.energy.remote_enabled
            await reading(runtime, sim, soc=80, battery_w=1000, pv_w=500, house_w=1500)
            await charging.tick(now=at(4))  # within the pause: not held again
            assert not charging.holding and not sim.energy.remote_enabled
            await charging.tick(now=at(10))  # after it
            assert charging.holding
            await charging.tick(now=at(60))  # electricity got expensive
            assert not charging.holding and not sim.energy.remote_enabled
            def ct(v):
                return f"{round(v, 2):g}".replace(".", ",")
            limit = ct(cheap + 1)
            results = grid_results(runtime)
            assert results == [
                f"Speicher wird gehalten, solange der Strom höchstens {limit} ct kostet (jetzt {ct(cheap)} ct)",
                "Halten des Speichers beendet: Die Solaranlage deckt jetzt den Verbrauch des Hauses: Der Speicher nimmt "
                "wieder Solarstrom auf",
                results[2],
                f"Halten des Speichers beendet: Strom kostet jetzt mehr als {limit} ct"]
            assert results[2].startswith("Speicher wird gehalten, solange")
            starts = [e for e in runtime.storage.control_log(20) if e["result"].startswith("Speicher wird gehalten")]
            assert all(e["details"]["to"]["below_ct"] == cheap + 1 for e in starts) and len(starts) == 2
        finally:
            await runtime.collector.stop()


async def test_no_hold_by_price_with_a_fixed_tariff_or_in_test_mode(tmp_path):
    """#725: a fixed tariff has no cheap moments; test mode only logs what OpenAmpere would do."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "cheapest", "target_soc": 50,
                           "power_w": 3000, "hold_below_ct": 100})
            noon = datetime(2026, 12, 7, 12, 0, tzinfo=runtime.tz).timestamp()
            await reading(runtime, sim, soc=80, battery_w=1000, pv_w=0, house_w=1000)
            runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "fixed", "price_ct": 30, "feed_in_ct": 8}])
            await runtime.update_settings({"control.dry_run": False})
            await charging.tick(now=noon)
            assert not charging.holding and not sim.energy.remote_enabled
            runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
            runtime.storage.save_prices([(int(noon), 5.0)])
            await runtime.update_settings({"control.dry_run": True})
            await charging.tick(now=noon)
            assert not charging.holding and not sim.energy.remote_enabled
            assert grid_results(runtime) == ["würde den Speicher halten, solange der Strom höchstens 100 ct kostet "
                                             "– Testmodus"]
        finally:
            await runtime.collector.stop()


def test_the_price_for_holding_is_checked():
    from openampere.charging import validate
    assert validate({"hold_below_ct": "12.5"}, None).hold_below_ct == 12.5
    assert validate({"hold_below_ct": ""}, None).hold_below_ct is None
    for wrong in (150, -60, "abc", float("nan")):
        with pytest.raises(ValueError):
            validate({"hold_below_ct": wrong}, None)


async def test_a_hold_by_price_goes_on_after_a_restart_and_ends_without_a_price(tmp_path):
    """#725: after a restart a running hold goes on without a second start in the log; it ends when no price is known
    for the quarter hour, and with a fixed tariff it says that one is needed."""
    sim, server, runtime = await connected(tmp_path)
    async with server:
        try:
            await runtime.update_settings({"control.dry_run": False})
            runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "dynamic", "surcharge_ct": 20, "feed_in_ct": 8}])
            noon = datetime(2026, 12, 7, 12, 0, tzinfo=runtime.tz).timestamp()
            runtime.storage.save_prices([(int(noon) + i * QUARTER, 5.0) for i in range(2)])  # none after 12:30
            settings = {"enabled": True, "legal_confirmed": True, "mode": "cheapest", "target_soc": 50,
                        "power_w": 3000, "hold_below_ct": 50}
            charging = GridCharging(runtime)
            charging.save(settings)
            await reading(runtime, sim, soc=80, battery_w=1000, pv_w=0, house_w=1000)
            await charging.tick(now=noon)
            assert charging.holding
            restarted = GridCharging(runtime)  # nothing in memory, the command stored
            await reading(runtime, sim, soc=80, battery_w=0, pv_w=0, house_w=1000)
            await restarted.tick(now=noon + 60)
            assert restarted.holding and restarted.hold_kind == "price" and sim.energy.remote_enabled
            assert len(grid_results(runtime)) == 1
            await restarted.tick(now=noon + 2 * QUARTER)  # no price for this quarter hour
            assert not restarted.holding and not sim.energy.remote_enabled
            assert grid_results(runtime)[-1] == "Halten des Speichers beendet: Für jetzt ist kein Strompreis bekannt"

            restarted._hold_pause_until = 0
            await reading(runtime, sim, soc=80, battery_w=1000, pv_w=0, house_w=1000)
            await restarted.tick(now=noon + 120)
            assert restarted.holding
            runtime.tariffs.save([{"valid_from": "2020-01-01", "kind": "fixed", "price_ct": 30, "feed_in_ct": 8}])
            await restarted.tick(now=noon + 180)
            assert not restarted.holding
            assert grid_results(runtime)[-1] == ("Halten des Speichers beendet: Braucht einen dynamischen oder "
                                                 "zeitvariablen Stromtarif (Mehr → Stromtarif)")
        finally:
            await runtime.collector.stop()


def test_times_in_quarter_hours():
    """The window and "full by" in quarter hours (#732); whole hours from older settings stay as they were."""
    from openampere.charging import clock, validate
    s = validate({"window_start": 22.25, "window_end": "5.75", "ready_by": 6}, None)
    assert (s.window_start, s.window_end, s.ready_by) == (22.25, 5.75, 6) and isinstance(s.ready_by, int)
    assert (clock(22.25), clock(5.75), clock(6), clock(0.5)) == ("22:15", "5:45", "6", "0:30")
    for wrong in (22.1, 24, -0.25, 23.9, True, "nan", "abc"):
        with pytest.raises(ValueError):
            validate({"window_start": wrong}, None)


@pytest.mark.parametrize(("start", "end", "inside", "outside"), [
    (22.25, 5.75, [(22, 15), (23, 59), (0, 0), (5, 44)], [(22, 14), (5, 45), (12, 0)]),
    (1.5, 3.25, [(1, 30), (3, 14)], [(1, 29), (3, 15), (23, 0)]),
    (0, 0, [(0, 0), (12, 30)], []),  # the whole day
])
def test_window_in_quarter_hours(tmp_path, start, end, inside, outside):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    charging = GridCharging(runtime)
    at = lambda h, m: datetime(2026, 6, 1, h, m, tzinfo=runtime.tz).timestamp()  # noqa: E731
    assert all(charging._in_window(at(h, m), start, end) for h, m in inside)
    assert not any(charging._in_window(at(h, m), start, end) for h, m in outside)
    charging.save({"enabled": False, "mode": "window", "window_start": start, "window_end": end, "target_soc": 80,
                   "power_w": 3000})
    if outside:
        assert charging.plan(at(*outside[0]), 50)["reason"].startswith("Ladefenster ")


def test_ready_by_a_quarter_hour(tmp_path):
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    charging = GridCharging(runtime)
    now = datetime(2026, 6, 1, 20, 0, tzinfo=runtime.tz).timestamp()
    assert charging._deadline(now, 5.75) == datetime(2026, 6, 2, 5, 45, tzinfo=runtime.tz).timestamp()
    assert charging._deadline(now, 20.25) == datetime(2026, 6, 1, 20, 15, tzinfo=runtime.tz).timestamp()


@pytest.mark.parametrize("hangs", [False, True])
async def test_a_report_that_cannot_be_read_does_not_keep_charging_on(tmp_path, monkeypatch, hangs):
    """#801: what is kept for the diagnostics must never get in the way of switching off."""
    sim, server, runtime, charging = await charging_session(tmp_path)

    monkeypatch.setattr("openampere.charging.REPORT_WITHIN_S", 0.1)

    async def no_answer():
        if hangs:
            await asyncio.sleep(3600)
        raise ConnectionError("no answer")
    async with server:
        try:
            await battery(runtime, sim, 50, 0)
            await charging.tick(now=10_000)
            monkeypatch.setattr(runtime.collector.driver, "charge_report", no_answer, raising=False)
            await charging.tick(now=10_100)
            assert not charging.active and not charging.settings.enabled
            assert runtime.storage.get_meta("grid_charging_failed")["main"]["command_error"]
            kept = runtime.storage.get_meta("grid_charging_failed")
            runtime.storage.set_meta("grid_charging_failed", {**kept, "second": kept["main"]})  # one per inverter
            first, second = Diagnostics(runtime)._not_charging()
            assert "nicht lesbar" in first.summary and (first.id, second.id) == ("not_charging", "not_charging_second")
            assert "second" in second.title
        finally:
            await runtime.collector.stop()
