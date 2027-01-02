# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Voltage and frequency of the grid (#842): read once a minute, and never in the way of the other readings."""

import asyncio

import pytest

from openampere.drivers import modbus
from openampere.drivers.base import Snapshot
from openampere.drivers.foxess.driver import FoxessDriver
from openampere.drivers.foxess.registers import H3_LEGACY, H3_NEW
from openampere.drivers.modbus import DeviceUnreachable, InverterBusy, ModbusTransientError, WrongDevice
from openampere.drivers.saj.driver import SajDriver
from openampere.simulator import GRID, SajSimulatedInverter, SimulatedInverter

from test_detection import serve

VOLTAGES = pytest.approx([GRID["grid_voltage_1"], GRID["grid_voltage_2"], GRID["grid_voltage_3"]])
FREQUENCY = pytest.approx(GRID["grid_frequency"])


def foxess(register_map) -> SimulatedInverter:
    model = "H3-10.0-Smart" if register_map is H3_NEW else "H3-10.0-E"
    return SimulatedInverter(register_map, model, "SIM0000000000001", strict_function=False, max_connections=3)


@pytest.mark.parametrize("driver_class, unit, make", [
    (SajDriver, 1, lambda: SajSimulatedInverter(max_connections=3)),
    (FoxessDriver, 247, lambda: foxess(H3_NEW)),
    (FoxessDriver, 247, lambda: foxess(H3_LEGACY)),
])
async def test_voltage_and_frequency_of_the_grid(driver_class, unit, make):
    server, port = await serve(make())
    driver = driver_class("127.0.0.1", port, unit)
    try:
        await driver.connect()
        snap = (await driver.read()).sanitize()
        assert snap.grid_voltages == VOLTAGES and snap.grid_frequency == FREQUENCY
        assert snap.to_dict()["grid_voltages"] == VOLTAGES
    finally:
        await driver.close()
        server.close()


@pytest.fixture
async def saj():
    sim = SajSimulatedInverter(max_connections=3)
    server, port = await serve(sim)
    driver = SajDriver("127.0.0.1", port, 1)
    await driver.connect()
    yield sim, driver
    await driver.close()
    server.close()


def counted(driver, monkeypatch, error=None) -> list[int]:
    asked, original = [], driver.read_once

    async def read_once(address, count, function):
        asked.append(address)
        if error:
            raise error
        return await original(address, count, function)

    monkeypatch.setattr(driver, "read_once", read_once)
    return asked


async def test_read_once_a_minute(saj, monkeypatch):
    _, driver = saj
    asked = counted(driver, monkeypatch)
    for _ in range(3):
        assert (await driver.read()).grid_frequency == FREQUENCY  # in between the last value
    assert asked == [0x4031]
    driver._grid_blocks[0x4031].next_read = 0
    await driver.read()
    assert asked == [0x4031] * 2


async def test_a_device_without_the_registers_is_read_as_before(saj, monkeypatch):
    sim, driver = saj
    for address in range(0x4031, 0x4031 + 21):
        del sim.regs[address]
    monkeypatch.setattr(sim, "update_registers", lambda: None)
    asked = counted(driver, monkeypatch)
    for _ in range(3):
        snap = (await driver.read()).sanitize()
        assert snap.grid_voltages == [] and snap.grid_frequency is None
        assert snap.battery_soc is not None and snap.pv_power is not None
    assert asked == [0x4031]  # refused: not asked with every reading


@pytest.mark.parametrize("error", [ModbusTransientError("no answer"), DeviceUnreachable("hung up"), InverterBusy("busy")])
async def test_no_answer_never_loses_the_reading(saj, monkeypatch, error):
    _, driver = saj
    monkeypatch.setattr(modbus, "GRID_EVERY_S", 0)
    asked = counted(driver, monkeypatch, error)
    for _ in range(6):
        snap = await driver.read()
        assert snap.battery_soc is not None and snap.grid_frequency is None
    assert len(asked) == modbus.GRID_MAX_FAILURES  # then left alone for a while


async def test_stopping_during_the_request_stops(saj, monkeypatch):
    """pymodbus turns a cancelled request into an ordinary error: it must not keep the collector running."""
    _, driver = saj
    started = asyncio.Event()

    async def read_once(address, count, function):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise ModbusTransientError("request cancelled") from None

    monkeypatch.setattr(driver, "read_once", read_once)
    task = asyncio.create_task(driver.read())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_another_device_is_still_told(saj, monkeypatch):
    _, driver = saj
    counted(driver, monkeypatch, WrongDevice("SIM1", "SIM2"))
    with pytest.raises(WrongDevice):
        await driver.read()


async def test_a_refused_frequency_keeps_the_voltages(monkeypatch):
    """Older firmware of the H3 Pro does not have 39139."""
    sim = foxess(H3_NEW)
    del sim.regs[39139]
    monkeypatch.setattr(sim, "update_registers", lambda: None)
    server, port = await serve(sim)
    driver = FoxessDriver("127.0.0.1", port, 247)
    try:
        await driver.connect()
        snap = (await driver.read()).sanitize()
        assert snap.grid_voltages == VOLTAGES and snap.grid_frequency is None
    finally:
        await driver.close()
        server.close()


@pytest.mark.parametrize("read, kept", [
    ([230.1, 0.0, 0.0], [230.1, None, None]),  # one phase
    ([0.0, 0.0, 0.0], []),
    ([None, None, None], []),
    ([6553.5, 231.0, 229.0], [None, 231.0, 229.0]),
])
def test_only_real_voltages(read, kept):
    assert Snapshot(0.0, grid_voltages=read).sanitize().grid_voltages == kept


@pytest.mark.parametrize("off_grid, kept", [(True, ([], None)), (False, ([230.0] * 3, 50.0)), (None, ([230.0] * 3, 50.0))])
def test_no_grid_values_during_a_power_cut(off_grid, kept):
    """The inverter may then report its own backup output."""
    snap = Snapshot(0.0, grid_voltages=[230.0] * 3, grid_frequency=50.0, off_grid=off_grid).sanitize()
    assert (snap.grid_voltages, snap.grid_frequency) == kept


@pytest.mark.parametrize("read, kept", [(49.98, 49.98), (0.0, None), (655.35, None), (None, None)])
def test_only_a_real_frequency(read, kept):
    assert Snapshot(0.0, grid_frequency=read).sanitize().grid_frequency == kept
