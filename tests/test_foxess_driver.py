# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
import asyncio
from datetime import datetime

import pytest

from openampere.drivers.base import WorkMode
from openampere.drivers.foxess.driver import FoxessDriver
from openampere.drivers.foxess.registers import H3_LEGACY, H3_NEW, Kind, Reg, decode, encode
from openampere.simulator import SimulatedInverter


def test_decode_encode_roundtrip():
    reg = Reg(1, Kind.I32)
    assert decode(reg, encode(reg, -3300)) == -3300
    assert decode(Reg(1, Kind.I16, 0.1), [0xFFF6]) == pytest.approx(-1.0)
    assert decode(Reg(1, Kind.U32, 10), [0x0001, 0x0000]) == 655360


async def start_sim(register_map, model, *, strict=False):
    sim = SimulatedInverter(register_map, model, "SN123", strict_function=strict, max_connections=2)
    sim.energy.step(datetime(2026, 6, 21, 13, 0), 3600)  # midday: PV, counters > 0
    sim.update_registers()
    server = await asyncio.start_server(sim.serve_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return sim, server, port


@pytest.mark.parametrize("register_map, model, strict, expected_fc", [
    (H3_NEW, "H3-10.0-Smart", False, 4),
    (H3_NEW, "H3-10.0-Smart", True, 4),
    (H3_NEW, "UNKNOWN-MODEL", False, 4),  # unknown model string -> probing
    (H3_LEGACY, " H3-10.0-E", True, 3),
])
async def test_detect_and_read(register_map, model, strict, expected_fc):
    sim, server, port = await start_sim(register_map, model, strict=strict)
    async with server:
        driver = FoxessDriver("127.0.0.1", port, 247)
        info = await driver.connect()
        assert info.register_map == register_map.name
        assert info.energy_step_wh == (100 if register_map is H3_LEGACY else 10)  # 0.1 kWh counters (#194)
        assert driver.read_function == expected_fc
        snap = await driver.read()
        await driver.close()
    e = sim.energy
    assert snap.pv_power == pytest.approx(e.pv_w, abs=2)
    assert snap.house_power == pytest.approx(e.house_w, abs=2)
    assert snap.grid_power == pytest.approx(e.grid_w, abs=3)
    assert snap.battery_soc == round(e.soc)
    assert snap.totals.pv == pytest.approx(e.totals["pv"], abs=100)
    assert snap.today.grid_import == pytest.approx(e.today["grid_import"], abs=100)
    # energy balance: pv + grid + battery == house
    assert snap.pv_power + snap.grid_power + snap.battery_power == pytest.approx(snap.house_power, abs=5)


@pytest.mark.parametrize("register_map, model", [(H3_NEW, "H3-10.0-Smart"), (H3_LEGACY, " H3-10.0-E")])
async def test_write_settings_and_remote_control(register_map, model):
    sim, server, port = await start_sim(register_map, model)
    async with server:
        driver = FoxessDriver("127.0.0.1", port, 247)
        await driver.connect()
        await driver.write_work_mode(WorkMode.BACKUP)
        await driver.write_soc_limits(min_soc_on_grid=25, max_soc=95)
        settings = await driver.read_settings()
        assert settings.work_mode is WorkMode.BACKUP
        assert settings.min_soc_on_grid == 25 and settings.max_soc == 95
        assert sim.energy.work_mode is WorkMode.BACKUP

        await driver.set_remote_power(-3000, timeout_s=30)
        assert sim.energy.remote_enabled and sim.energy.remote_power_w == -3000
        assert await driver.remote_active()
        await driver.release_remote_power()
        assert not sim.energy.remote_enabled

        await driver.write_soc_limits(min_soc=0)  # the outage floor may be 0 % (#69)
        assert (await driver.read_settings()).min_soc == 0
        # the reserve too; that it needs the owner's confirmation is checked in control.py (#313)
        await driver.write_soc_limits(min_soc_on_grid=5)
        assert (await driver.read_settings()).min_soc_on_grid == 5
        try:
            for bad in ({"min_soc_on_grid": -1}, {"min_soc_on_grid": 101}, {"max_soc": 5}):
                with pytest.raises(ValueError):
                    await driver.write_soc_limits(**bad)
        finally:
            await driver.close()


async def test_inverter_temperature_in_tenths_of_a_degree():
    """Register 39141 (new map) counts 0.1 °C: raw 452 is 45.2 °C, checked against another reader on an H3 (#11)."""
    sim, server, port = await start_sim(H3_NEW, "H3-10.0-Smart")
    sim.regs[39141] = 452
    async with server:
        driver = FoxessDriver("127.0.0.1", port, 247)
        await driver.connect()
        snap = (await driver.read()).sanitize()
        await driver.close()
    assert snap.temperatures["inverter"] == pytest.approx(45.2)


async def test_connection_limit():
    sim, server, port = await start_sim(H3_NEW, "H3-10.0-Smart")
    sim.max_connections = 1
    async with server:
        first = FoxessDriver("127.0.0.1", port, 247)
        await first.connect()
        second = FoxessDriver("127.0.0.1", port, 247, timeout=1)
        with pytest.raises((ConnectionError, Exception)):
            await second.connect()
        await first.close()
        await second.close()


async def test_missing_optional_block_does_not_stop_readings():
    sim, server, port = await start_sim(H3_NEW, "H3-10.0-Smart")
    for address in range(38309, 38317):  # no second battery module: device rejects the BMS2 block
        sim.regs.pop(address, None)
    sim.energy.pv_inputs_w = [3000.0, 2000.0, 1000.0]
    sim.update_registers()
    async with server:
        driver = FoxessDriver("127.0.0.1", port, 247)
        try:
            await driver.connect()
            snap = await driver.read()
            snap2 = await driver.read()  # rejected addresses are remembered, second poll is cheap
        finally:
            await driver.close()
    assert snap.battery_soc is not None and snap.pv_power is not None
    assert "battery2" not in snap.temperatures
    assert [round(i.power) for i in snap.pv_inputs] == [3000, 2000, 1000]  # MPPT3 power is read
    assert snap2.battery_soc is not None


async def test_collector_counts_connected_only_after_a_successful_read(tmp_path):
    from openampere.collector import Collector
    from openampere.drivers.base import DeviceInfo
    from openampere.storage import Storage

    class DeadInverter:
        connects = 0

        async def connect(self):
            DeadInverter.connects += 1
            return DeviceInfo(manufacturer="X", model="Y")

        async def read(self):
            raise ConnectionError("cannot connect to inverter")

        async def close(self):
            pass

    collector = Collector(DeadInverter(), Storage(tmp_path / "t.db"), 0.1, 30)
    collector.start()
    await asyncio.sleep(0.8)
    assert not collector.connected and collector.last_error
    assert DeadInverter.connects == 1  # back-off (5 s) is respected, no reconnect storm
    await collector.stop()


@pytest.mark.parametrize("sim_map, chosen, model, control", [
    (H3_NEW, "foxess_h3_new", "UNKNOWN-MODEL", True),  # the counters of the chosen map answer
    (H3_LEGACY, "foxess_h3_legacy", "H3-10.0-E", True),
    (H3_LEGACY, "foxess_h3_new", "UNKNOWN-MODEL", False),  # neither model string nor counters: read only
])
async def test_a_register_map_chosen_by_hand_needs_a_foxess_for_writing(sim_map, chosen, model, control):
    """With register map and function code chosen by hand, the detection read nothing at all: any Modbus device at
    the address was taken for a FoxESS and got settings written."""
    sim, server, port = await start_sim(sim_map, model)
    async with server:
        driver = FoxessDriver("127.0.0.1", port, 247, register_map=chosen, read_function="input", timeout=1,
                              read_attempts=1)
        try:
            try:
                info = await driver.connect()
            except ConnectionError:
                info = None  # measurement registers of the wrong map do not answer: no device at all
            assert (info is not None and info.supports_control) is control
        finally:
            await driver.close()  # an open connection keeps the server from closing


async def test_meter2_is_read_as_the_extra_pv_inverter():
    """#635: a second, AC-coupled PV inverter measured by meter 2 is not part of the H3's PV power."""
    sim, server, port = await start_sim(H3_NEW, "H3-10.0-Smart")
    sim.meter2_w = 1200
    sim.update_registers()
    async with server:
        driver = FoxessDriver("127.0.0.1", port, 247)
        try:
            await driver.connect()
            snap = (await driver.read()).sanitize()
            sim.meter2_w = -3  # standby at night
            sim.update_registers()
            night = (await driver.read()).sanitize()
            sim.meter2_w = 0  # meter 2 not set up
            sim.update_registers()
            none = (await driver.read()).sanitize()
        finally:
            await driver.close()
    own_pv = snap.pv_power
    assert snap.pv_external_power == pytest.approx(1200) and not snap.house_with_external
    assert night.pv_external_power == 0
    assert none.pv_external_power is None
    assert snap.count_external_pv(True).pv_power == pytest.approx(own_pv + 1200)


def test_meter2_balance_seen_on_a_device():
    """The values of #635 (rounded): the house at 39225 already contains meter 2, the balance closes only with it."""
    from openampere.drivers.foxess.driver import to_snapshot
    raw = {"pv_power": 1130.0, "grid_power": -10.0, "battery_power": -1620.0, "house_power": 890.0,
           "meter2_active": 1, "meter2_power": 1190.0}
    counted = to_snapshot(H3_NEW, raw, 0).sanitize().count_external_pv(True)
    assert counted.pv_power == pytest.approx(2320) and counted.house_power == 890
    assert counted.pv_power + counted.grid_power + counted.battery_power == pytest.approx(counted.house_power, abs=200)
    # not counted: the solar power leaves meter 2 out, the measured house stays (unlike the SAJ balance, #576)
    plain = to_snapshot(H3_NEW, raw, 0).sanitize().count_external_pv(False)
    assert plain.pv_power == 1130 and plain.pv_external_power is None and plain.house_power == 890
    assert to_snapshot(H3_NEW, {**raw, "meter2_active": 0}, 0).pv_external_power is None
    assert to_snapshot(H3_LEGACY, raw, 0).pv_external_power is None


@pytest.mark.parametrize(("model", "watts"), [
    ("H3-10.0-Smart", 10_000), ("P3-Pro-15.0", 15_000), ("H3-Pro-20.0", 20_000),
    ("ASP-12KW-3P-X-A-E3", 12_000), ("ASP-22KW-3P-A-X-E3", 22_000),  # EKD's own names (#733)
    ("asp-12kw-3p", 12_000), ("ASP-X", None), ("", None), (None, None),
])
def test_rated_power_from_model(model, watts):
    from openampere.drivers.foxess.driver import rated_power_w
    assert rated_power_w(model) == watts
