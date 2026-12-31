# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Control of SAJ H2/HS2 (#377): battery settings, export limit and grid charging through a charge slot that ends
by itself."""

import asyncio
from datetime import datetime

import pytest

from openampere import control as control_module
from openampere.charging import REMOTE_COMMAND, GridCharging
from openampere.config import validate
from openampere.control import BatteryControl, ExportLimitControl
from openampere.diagnostics import Diagnostics
from openampere.drivers import registry
from openampere.drivers.base import DeviceInfo
from openampere.drivers.modbus import ModbusTransientError
from openampere.drivers.saj import registers as saj
from openampere.drivers.saj.driver import NotSupported, charge_slot, minutes_left
from openampere.runtime import Runtime
from openampere.simulator import SajSimulatedInverter
from openampere.storage import Storage

from test_detection import serve
from waiting import TIMEOUT_S, wait_for

MONDAY_10 = datetime(2026, 10, 12, 10, 0)  # a Monday
SLOT = saj.CHARGE_SLOT_ADDRESS
BIT = 1 << (saj.CHARGE_SLOT - 1)


def hhmm(hour: int, minute: int) -> int:
    return hour << 8 | minute


async def driver_for(sim):
    server, port = await serve(sim)
    driver = registry.create("saj", "127.0.0.1", port, 1, timeout=3)
    await driver.connect()
    return server, driver


async def connected_runtime(tmp_path, sim, timeout: float = TIMEOUT_S):
    """A runtime connected to the simulator with a first reading. Fails here, with the collector stopped, when it does
    not connect in time: a later NotConnected in the test would look like a bug in the control (#668)."""
    server, port = await serve(sim)
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2,
                                   "control.enabled": True, "control.dry_run": False})
    async def cleanup():
        await runtime.collector.stop()
        runtime.storage.close()
        server.close()
        await server.wait_closed()
    await wait_for(lambda: runtime.collector.connected and runtime.collector.latest, "no connection to the simulator",
                   timeout=timeout, cleanup=cleanup)
    return server, runtime


async def test_the_helper_fails_at_once_without_a_connection(tmp_path):
    """#668: it used to return unconnected after 15 s, and the test failed later with NotConnected."""
    sim = SajSimulatedInverter(max_connections=0)  # refuses every connection
    with pytest.raises(pytest.fail.Exception, match="no connection to the simulator"):
        await connected_runtime(tmp_path, sim, timeout=1)


def slot_words(sim) -> list[int]:
    return [sim.regs[SLOT + i] for i in range(3)]


def test_the_slot_is_short_today_only_and_never_past_midnight():
    assert charge_slot(MONDAY_10, 30) == [hhmm(10, 0), hhmm(10, 10), 0x01 << 8 | 30]
    late_sunday = datetime(2026, 10, 18, 23, 55)
    assert charge_slot(late_sunday, 100) == [hhmm(23, 55), hhmm(23, 59), 0x40 << 8 | 100]
    slot = charge_slot(MONDAY_10, 30)
    assert minutes_left(MONDAY_10.replace(minute=6), slot) == 4
    assert minutes_left(datetime(2026, 10, 13, 10, 5), slot) == 0  # another day


async def test_battery_settings_are_written_and_read_back(tmp_path):
    sim = SajSimulatedInverter(max_connections=3)
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            battery = BatteryControl(runtime)
            result = await battery.write({"min_soc_on_grid": 30, "max_soc": 90, "work_mode": "backup"})
            assert result["result"] == "ok"
            assert [sim.regs[0x3644 + i] for i in range(4)] == [30, 5, 90, 2]
            assert runtime.collector.device.work_modes == ("self_use", "backup")
            with pytest.raises(ValueError, match="gibt es bei SAJ-Geräten nicht"):
                await battery.write({"work_mode": "feed_in_first"})
            assert sim.regs[saj.APP_MODE_ADDRESS] == 2
        finally:
            await runtime.collector.stop()


async def test_export_limit_in_per_mille_of_the_rated_power(tmp_path):
    sim = SajSimulatedInverter(max_connections=3)
    sim.regs[saj.EXPORT_MODE_ADDRESS] = 0  # switched off: no limit, up to the rated power
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            control = ExportLimitControl(runtime)
            current = await control.read()
            assert current["supported"] and current["limit_w"] == 10000 and current["step_w"] == 10
            # lowering needs no confirmation; rounded down to the step, and the mode switched on so it applies
            result = await control.write(4321)
            assert result["result"] == "ok" and result["limit_w"] == 4320
            assert sim.regs[saj.EXPORT_LIMIT_ADDRESS] == 432 and sim.regs[saj.EXPORT_MODE_ADDRESS] == 1
            assert sim.energy.export_limit_w == 4320
            sim.regs[saj.EXPORT_MODE_ADDRESS] = 2  # by phase current: not a power OpenAmpere can show or set
            assert not (await control.read())["supported"]
        finally:
            control._verify_task and control._verify_task.cancel()
            await runtime.collector.stop()


@pytest.mark.parametrize(("device_type", "rated_w", "checked"), [
    (0x005B, 10000, True), (0x005B, 5000, True), (0x005B, 800, False), (0x005A, 8000, False),
    (0x005E, 10000, False),  # no power class in the name
])
async def test_a_rated_power_that_does_not_fit_the_type_is_unchecked(device_type, rated_w, checked):
    """#492: 0x8F01 as rated power has no source; it counts only within the power class of the type."""
    server, port = await serve(SajSimulatedInverter(device_type=device_type, rated_w=rated_w))
    async with server:
        info = await registry.detect("127.0.0.1", port, timeout=2)
    assert info.rated_power_w == rated_w
    assert info.rated_power_unchecked_w == (None if checked else rated_w)


def test_a_confirmed_rated_power_counts_only_for_the_value_it_was_confirmed_for():
    info = DeviceInfo(manufacturer="SAJ", model="H2", rated_power_w=800, rated_power_unchecked_w=800)
    info.confirm_rated_power(800, 8000)
    assert info.rated_power_w == 8000 and info.rated_power_confirmed
    info.confirm_rated_power(900, 8000)  # the device reports another value now
    assert info.rated_power_w == 800 and not info.rated_power_confirmed
    checked = DeviceInfo(manufacturer="SAJ", model="H2", rated_power_w=8000)
    checked.confirm_rated_power(8000, 6000)  # a rated power that fits its type is not replaced
    assert checked.rated_power_w == 8000 and not checked.rated_power_confirmed


async def test_a_new_rated_power_after_a_write_is_no_change_by_another_device(tmp_path, monkeypatch):
    """#492: the same per-mille value is another limit with another base; the check after the write must not report
    it as overwritten."""
    monkeypatch.setattr(control_module, "VERIFY_AFTER_S", (0.5,))
    sim = SajSimulatedInverter(max_connections=3, rated_w=800)
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            await runtime.update_settings({"grid.rated_power_w": 8000, "grid.rated_power_reported_w": 800})
            control = ExportLimitControl(runtime)
            assert (await control.write(4000))["result"] == "ok"
            await runtime.update_settings({"grid.rated_power_w": 10000})  # corrected from the type plate
            await control._verify_task
            assert control.external_change is None
            assert not [e for e in runtime.storage.control_log() if e["action"] == "export_limit_check"]
        finally:
            await runtime.collector.stop()


def test_a_tiny_rated_power_is_not_accepted():
    """#492: a tiny base would turn a small export limit into full feed-in, read back as "ok"."""
    with pytest.raises(ValueError, match="mindestens 1000 W"):
        validate({"grid.rated_power_w": 10, "grid.rated_power_reported_w": 800})
    assert validate({"grid.rated_power_w": 0})["grid.rated_power_w"] == 0  # not confirmed
    assert validate({"grid.rated_power_w": 1000})["grid.rated_power_w"] == 1000


async def test_no_export_limit_before_an_unchecked_rated_power_is_confirmed(tmp_path):
    """#492: the limit is written in per mille of the rated power; with a wrong one, also a lower limit is wrong."""
    sim = SajSimulatedInverter(max_connections=3, rated_w=800)  # does not fit an H2 5-10K
    sim.regs[saj.EXPORT_MODE_ADDRESS] = 0
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            control = ExportLimitControl(runtime)
            with pytest.raises(ValueError, match="Typenschild"):
                await control.write(500)
            assert sim.regs[saj.EXPORT_LIMIT_ADDRESS] == 1000 and sim.regs[saj.EXPORT_MODE_ADDRESS] == 0  # untouched
            current = await control.read(shared=True)  # the app's shared reading, kept for a few seconds
            assert current["rated_power_reported_w"] == 800 and not current["rated_power_confirmed"]
            await runtime.update_settings({"grid.rated_power_w": 8000, "grid.rated_power_reported_w": 800})
            current = await control.read(shared=True)  # not the reading kept from before the confirmation
            assert current["rated_power_confirmed"] and current["rated_power_w"] == 8000 and current["step_w"] == 8
            assert (await control.write(4000))["result"] == "ok"
            assert sim.regs[saj.EXPORT_LIMIT_ADDRESS] == 500  # per mille of the confirmed rated power
            entry = runtime.storage.control_log(1)[0]
            assert entry["action"] == "export_limit"
            logged = [e for e in runtime.storage.control_log() if e["action"] == "control_switches"]
            assert logged[0]["details"]["to"] == {"grid.rated_power_w": 8000}
        finally:
            control._verify_task and control._verify_task.cancel()
            await runtime.collector.stop()
            runtime.storage.close()
    server, runtime = await connected_runtime(tmp_path, sim)  # restarted: the confirmation is kept
    async with server:
        try:
            assert runtime.collector.device.rated_power_w == 8000
            assert runtime.collector.device.rated_power_confirmed
        finally:
            await runtime.collector.stop()


async def test_charging_through_a_slot_that_ends_by_itself():
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    sim.regs[saj.TOU_OUTSIDE_ADDRESS] = 0
    owner_slot = [hhmm(2, 0), hhmm(5, 0), 0x7F << 8 | 50]  # the owner's slot 7, switched off
    for i, word in enumerate(owner_slot):
        sim.regs[SLOT + i] = word
    sim.regs[saj.CHARGE_ENABLE_ADDRESS] = 0b1  # the owner's own slot 1 stays as it is
    server, driver = await driver_for(sim)
    async with server:
        try:
            restore = await driver.set_remote_power(-3000, 180)
            assert slot_words(sim) == [hhmm(10, 0), hhmm(10, 10), 0x01 << 8 | 30]
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0b1 | BIT
            assert sim.regs[saj.APP_MODE_ADDRESS] == saj.APP_MODE_TIME and sim.regs[saj.TOU_OUTSIDE_ADDRESS] == 1
            assert sim.energy.remote_enabled and sim.energy.remote_power_w == -3000
            assert restore["app_mode"] == 0 and restore["outside"] == 0 and restore["slot"] == owner_slot
            # the owner's mode while OpenAmpere charges, not "time-of-use"
            assert (await driver.read_settings()).work_mode.value == "self_use"

            sim.clock = lambda: MONDAY_10.replace(minute=3)
            await driver.set_remote_power(-3000, 180)
            assert slot_words(sim)[1] == hhmm(10, 10)  # enough time left: nothing written
            sim.clock = lambda: MONDAY_10.replace(minute=6)
            await driver.set_remote_power(-3000, 180)
            assert slot_words(sim)[:2] == [hhmm(10, 0), hhmm(10, 16)]  # extended, the start stays

            # OpenAmpere stops writing: the inverter stops charging at the end of the slot by itself
            sim.clock = lambda: MONDAY_10.replace(minute=16)
            await driver.read()
            assert not sim.energy.remote_enabled

            assert await driver.release_remote_power(180)
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0b1 and slot_words(sim) == owner_slot
            assert sim.regs[saj.APP_MODE_ADDRESS] == 0 and sim.regs[saj.TOU_OUTSIDE_ADDRESS] == 0
            assert not await driver.release_remote_power(180)  # nothing of OpenAmpere's left
        finally:
            await driver.close()


async def test_a_new_day_gets_a_new_slot():
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: datetime(2026, 10, 12, 23, 56)
    server, driver = await driver_for(sim)
    async with server:
        try:
            await driver.set_remote_power(-3000, 180)
            assert slot_words(sim)[:2] == [hhmm(23, 56), hhmm(23, 59)]
            sim.clock = lambda: datetime(2026, 10, 13, 0, 0)  # Tuesday
            await driver.set_remote_power(-3000, 180)
            assert slot_words(sim) == [hhmm(0, 0), hhmm(0, 10), 0x02 << 8 | 30]
            assert sim.energy.remote_enabled
        finally:
            await driver.close()


async def test_never_takes_over_a_slot_in_use_and_never_releases_someone_elses():
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    sim.regs[saj.CHARGE_ENABLE_ADDRESS] = BIT  # the owner uses slot 7
    server, driver = await driver_for(sim)
    async with server:
        try:
            with pytest.raises(NotSupported, match="schon belegt"):
                await driver.set_remote_power(-3000, 180)
            assert sim.regs[saj.APP_MODE_ADDRESS] == 0

            sim.regs[saj.CHARGE_ENABLE_ADDRESS] = 0
            restore = await driver.set_remote_power(-3000, 180)
            sim.regs[SLOT + 1] = hhmm(12, 0)  # someone else changed the slot
            assert not await driver.release_remote_power(180, restore=restore)
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == BIT and sim.regs[saj.APP_MODE_ADDRESS] == 1
        finally:
            await driver.close()


async def test_takes_over_again_and_keeps_the_owners_values():
    """#382: another device (e.g. the old IQ box) switches the mode or the slot off while OpenAmpere charges."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    sim.regs[saj.APP_MODE_ADDRESS] = 2  # the owner's backup mode
    server, driver = await driver_for(sim)
    async with server:
        try:
            await driver.set_remote_power(-3000, 180)
            sim.regs[saj.APP_MODE_ADDRESS] = 0  # someone sets self-use: the slot no longer charges
            sim.regs[saj.CHARGE_ENABLE_ADDRESS] = 0  # and switches the slot off
            sim.on_write(saj.APP_MODE_ADDRESS)
            await driver.read()
            assert not sim.energy.remote_enabled
            restore = await driver.set_remote_power(-3000, 180)
            assert sim.regs[saj.APP_MODE_ADDRESS] == saj.APP_MODE_TIME and sim.regs[saj.CHARGE_ENABLE_ADDRESS] == BIT
            assert sim.energy.remote_enabled
            assert restore["app_mode"] == 2  # still the owner's, not what was found in between
            sim.regs[SLOT + 1] = hhmm(11, 0)  # the slot changed while switched off: written again
            sim.regs[saj.CHARGE_ENABLE_ADDRESS] = 0
            await driver.set_remote_power(-3000, 180)
            assert slot_words(sim) == [hhmm(10, 0), hhmm(10, 10), 0x01 << 8 | 30]
            assert await driver.release_remote_power(180)
            assert sim.regs[saj.APP_MODE_ADDRESS] == 2 and sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0
        finally:
            await driver.close()


async def test_released_after_a_restart_with_what_was_kept():
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    sim.regs[saj.APP_MODE_ADDRESS] = 2
    server, driver = await driver_for(sim)
    async with server:
        try:
            restore = await driver.set_remote_power(-2000, 180)
        finally:
            await driver.close()
    second, restarted = await driver_for(sim)  # a new driver object knows nothing
    async with second:
        try:
            assert not await restarted.release_remote_power(180)  # without what was kept: left alone
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == BIT
            # the kept values carry on charging, then put the owner's backup mode back
            assert await restarted.set_remote_power(-2000, 180, restore=restore) == restore
            assert await restarted.release_remote_power(180, restore=restore)
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0 and sim.regs[saj.APP_MODE_ADDRESS] == 2
        finally:
            await restarted.close()


def answer_times_out(driver, address: int) -> None:
    """The write to address reaches the inverter, but its answer does not come back in time."""
    write = driver._write

    async def written_then_timeout(reg, value):
        await write(reg, value)
        if reg.address == address:
            driver._write = write  # once: the next write is answered again
            raise ModbusTransientError("no answer in time")

    driver._write = written_then_timeout


async def test_a_slot_write_that_applied_but_timed_out_is_still_released():
    """#491: extending the slot reaches the inverter, the answer times out; the slot is still OpenAmpere's."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    sim.regs[saj.APP_MODE_ADDRESS] = 2
    owner_slot = [hhmm(2, 0), hhmm(5, 0), 0x7F << 8 | 50]
    for i, word in enumerate(owner_slot):
        sim.regs[SLOT + i] = word
    server, driver = await driver_for(sim)
    async with server:
        try:
            restore = await driver.set_remote_power(-3000, 180)
            sim.clock = lambda: MONDAY_10.replace(minute=6)
            answer_times_out(driver, SLOT + 1)
            with pytest.raises(ModbusTransientError):
                await driver.set_remote_power(-3000, 180)
            assert slot_words(sim)[1] == hhmm(10, 16)  # applied, but not confirmed
            assert await driver.release_remote_power(180, restore=restore)
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0 and slot_words(sim) == owner_slot
            assert sim.regs[saj.APP_MODE_ADDRESS] == 2
        finally:
            await driver.close()


async def test_a_first_slot_write_cut_off_is_put_back_after_a_restart(tmp_path):
    """#491: the first slot write times out half way and OpenAmpere restarts before it lets go: the kept values put
    the owner's slot back."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    owner_slot = [hhmm(2, 0), hhmm(5, 0), 0x7F << 8 | 50]
    for i, word in enumerate(owner_slot):
        sim.regs[SLOT + i] = word
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            driver = runtime.collector.driver._driver  # the detected driver behind the automatic detection
            answer_times_out(driver, SLOT + 1)
            driver.release_remote_power = None  # OpenAmpere stops before it can let go
            await charging.tick()
            assert slot_words(sim) != owner_slot  # half of OpenAmpere's slot is in the inverter
            kept = runtime.storage.get_meta(REMOTE_COMMAND)["restore"]
            assert kept["slot"] == owner_slot and kept["slot_before"] == owner_slot
        finally:
            await runtime.collector.stop()
    second, restarted = await driver_for(sim)  # a new driver object knows only what was kept
    async with second:
        try:
            assert not await restarted.release_remote_power(180, restore=kept)  # the slot was never switched on
            assert slot_words(sim) == owner_slot and sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0
        finally:
            await restarted.close()


async def test_grid_charging_keeps_what_to_put_back(tmp_path):
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            assert runtime.collector.device.charging_continues_min == 10
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert charging.active and sim.energy.remote_enabled
            kept = runtime.storage.get_meta(REMOTE_COMMAND)["restore"]
            assert kept["slot_ours"] == slot_words(sim) and kept["app_mode"] == 0
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert not charging.active and not sim.energy.remote_enabled
            assert sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0 and sim.regs[saj.APP_MODE_ADDRESS] == 0
        finally:
            await runtime.collector.stop()


async def test_section_14a_counts_with_the_whole_percent_of_the_slot(tmp_path):
    """#834: the slot takes whole percent, rounded up; 4.2 kW must not become a little more by that."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            runtime.config.grid.section_14a = True
            charging = GridCharging(runtime)
            for rated in (8_000, 9_999, 12_000):
                runtime.collector.device.rated_power_w = runtime.collector.driver.info.rated_power_w = rated
                charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                               "window_end": 0, "target_soc": 100, "power_w": 6000})
                await charging.tick()
                assert charging.active
                percent = slot_words(sim)[2] & 0xFF
                assert 4100 < percent * rated / 100 <= 4200, rated
                await charging.stop("Test")
        finally:
            await runtime.collector.stop()


async def test_a_released_slot_is_not_checked_again_after_a_new_connection(tmp_path):
    """#711: the SAJ never brings OpenAmpere's slot back by itself; checking it after every new connection took the
    inverter's single connection again and again (the FoxESS case is in test_charging, #143)."""
    import time

    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()
            assert runtime.storage.get_meta(REMOTE_COMMAND)["released"]
            calls = []
            driver = runtime.collector.driver
            release = driver.release_remote_power

            async def counting(*args, **kwargs):
                calls.append(args)
                return await release(*args, **kwargs)
            driver.release_remote_power = counting
            runtime.collector.connected_at = time.time()  # a new connection
            await charging.tick()
            assert calls == []
        finally:
            await runtime.collector.stop()


async def test_a_work_mode_chosen_while_charging_survives_a_restart(tmp_path):
    """#493: the new mode is kept for the end of charging; stored right away, a release after a restart puts it back."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert charging.active and runtime.storage.get_meta(REMOTE_COMMAND)["restore"]["app_mode"] == 0
            battery = BatteryControl(runtime)
            result = await battery.write({"work_mode": "backup"})
            assert result["result"] == "ok" and sim.regs[saj.APP_MODE_ADDRESS] == saj.APP_MODE_TIME
            kept = runtime.storage.get_meta(REMOTE_COMMAND)["restore"]
            assert kept["app_mode"] == 2
        finally:
            battery._verify_task and battery._verify_task.cancel()
            await runtime.collector.stop()
    second, restarted = await driver_for(sim)  # OpenAmpere restarted before the next charging command
    async with second:
        try:
            assert await restarted.release_remote_power(180, restore=kept)
            assert sim.regs[saj.APP_MODE_ADDRESS] == 2 and sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0
        finally:
            await restarted.close()


@pytest.mark.parametrize("still_charging", [True, False])
async def test_a_work_mode_chosen_after_a_restart_before_the_next_command(tmp_path, still_charging):
    """#497: after a restart the driver knows nothing of the charge until the next command. While OpenAmpere's slot
    still charges, the new mode is kept for the end of charging; otherwise it is written right away."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert charging.active
            charging.save({**charging.view()["settings"], "enabled": False})  # no command after the restart
        finally:
            await runtime.collector.stop()
            runtime.storage.close()
    if not still_charging:
        sim.regs[saj.CHARGE_ENABLE_ADDRESS] = 0  # someone switched the slot off meanwhile
    server, runtime = await connected_runtime(tmp_path, sim)  # restarted with the same database
    async with server:
        try:
            battery = BatteryControl(runtime)
            assert (await battery.write({"work_mode": "backup"}))["result"] == "ok"
            if still_charging:
                assert sim.regs[saj.APP_MODE_ADDRESS] == saj.APP_MODE_TIME  # charging goes on
                assert runtime.storage.get_meta(REMOTE_COMMAND)["restore"]["app_mode"] == 2
            else:
                assert sim.regs[saj.APP_MODE_ADDRESS] == 2
            await GridCharging(runtime).tick()  # charging is off: OpenAmpere lets go
            assert sim.regs[saj.APP_MODE_ADDRESS] == 2 and sim.regs[saj.CHARGE_ENABLE_ADDRESS] == 0
        finally:
            battery._verify_task and battery._verify_task.cancel()
            await runtime.collector.stop()


async def test_the_work_mode_is_shown_right_after_a_restart_while_charging(tmp_path):
    """#500: before the next charging command the inverter is in OpenAmpere's time-of-use mode, which is no work mode;
    the app and the control log show the owner's mode."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            before = (await BatteryControl(runtime).read())["work_mode"]
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert sim.regs[saj.APP_MODE_ADDRESS] == saj.APP_MODE_TIME
        finally:
            await runtime.collector.stop()
            runtime.storage.close()
    server, runtime = await connected_runtime(tmp_path, sim)  # restarted with the same database
    async with server:
        try:
            battery = BatteryControl(runtime)
            assert before and (await battery.read())["work_mode"] == before
            await battery.write({"work_mode": "backup"})
            assert runtime.storage.control_log(1)[0]["details"]["from"]["work_mode"] == before
        finally:
            battery._verify_task and battery._verify_task.cancel()
            await runtime.collector.stop()


async def test_a_work_mode_chosen_during_a_charging_command_is_kept(tmp_path):
    """#493: a mode chosen while a charging command writes is not overwritten by the values the command started with."""
    sim = SajSimulatedInverter(max_connections=3)
    sim.clock = lambda: MONDAY_10
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            driver = runtime.collector.driver._driver
            write = driver._write

            async def slow_write(reg, value):
                await asyncio.sleep(0.3)
                await write(reg, value)

            driver._write = slow_write
            sim.clock = lambda: MONDAY_10.replace(minute=6)  # the slot is extended: the command writes
            command = asyncio.create_task(charging.tick())
            await asyncio.sleep(0.1)
            battery = BatteryControl(runtime)
            assert (await battery.write({"work_mode": "backup"}))["result"] == "ok"
            await command
            assert runtime.storage.get_meta(REMOTE_COMMAND)["restore"]["app_mode"] == 2
            assert driver.remote_restore()["app_mode"] == 2
        finally:
            battery._verify_task and battery._verify_task.cancel()
            await runtime.collector.stop()


async def test_the_reserve_of_the_backup_mode(tmp_path):
    """#380: in backup mode an SAJ keeps its own reserve (0x3651), not the one of normal operation."""
    sim = SajSimulatedInverter(max_connections=3)
    server, runtime = await connected_runtime(tmp_path, sim)
    async with server:
        try:
            assert runtime.collector.device.backup_reserve
            battery = BatteryControl(runtime)
            state = await battery.read()
            assert state["backup_soc"] == 10 and "backup_soc" not in state["unreadable"]
            result = await battery.write({"work_mode": "backup", "backup_soc": 60})
            assert result["result"] == "ok" and sim.regs[saj.BACKUP_SOC_ADDRESS] == 60
            assert sim.energy.work_mode.value == "backup" and sim.energy.backup_soc == 60
            with pytest.raises(ValueError, match="zwischen 10 und 100"):
                await battery.write({"backup_soc": 5})
            with pytest.raises(ValueError, match="über der Ladegrenze"):
                await battery.write({"max_soc": 90, "backup_soc": 95})
            assert sim.regs[saj.BACKUP_SOC_ADDRESS] == 60
        finally:
            battery._verify_task and battery._verify_task.cancel()
            await runtime.collector.stop()


def test_only_a_foxess_brings_its_values_back():
    from openampere.charging import _comes_back
    assert _comes_back(registry.create("foxess", "127.0.0.1", 502, 247, timeout=3)) is True
    assert _comes_back(registry.create("saj", "127.0.0.1", 502, 1, timeout=3)) is False
    # the automatic driver while it detects the device (again): ConnectionError, not AttributeError
    assert _comes_back(registry.AutoDriver("127.0.0.1", 502)) is False


async def test_what_was_seen_when_the_battery_did_not_charge_is_in_the_diagnostics(tmp_path):
    """#801: after the stop the owner's settings are back, so the report could not tell why it did not charge."""
    sim = SajSimulatedInverter(max_connections=3)
    server, runtime = await connected_runtime(tmp_path, sim)
    charging = GridCharging(runtime)
    diagnostics = Diagnostics(runtime)
    try:
        assert not diagnostics._not_charging()
        charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0, "window_end": 0,
                       "target_soc": 100, "power_w": 3000})
        await charging.tick(now=10_000)
        assert charging.active
        snap = runtime.collector.own
        snap.battery_soc, snap.battery_power, snap.grid_power = 50.0, 40.0, 730.0
        await charging._keep_what_was_seen(10_100, snap, 3000)
        await charging.stop("test")
        [check] = diagnostics._not_charging()
        assert check.details["command"] == {"slot_on": True, "slot_ours": True, "slot_power_percent": 30, "app_mode": 1,
                                            "outside": 1, "slot_minutes_left": check.details["command"]["slot_minutes_left"]}
        assert (check.details["after_s"], check.details["wanted_w"], check.details["battery_w"],
                check.details["grid_w"], check.details["soc"]) == (100, 3000, 0, 700, 50.0)
        assert "Ladezeit an (von OpenAmpere" in check.summary and "Netz 700 W" in check.summary
        assert "ts" not in check.details  # when the owner charges is nobody's business
    finally:
        await runtime.collector.stop()
        server.close()
