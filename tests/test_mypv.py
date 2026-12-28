# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""State and register handling of my-PV heating rods (#238)."""

import asyncio
import time
from types import SimpleNamespace

import pytest
from pymodbus.exceptions import ModbusException

from openampere.drivers.mypv import HeatingRodState, MyPvHeatingRod
from openampere.simulator import SimulatedHeatingRod


def state(status, setpoint=2000):
    return HeatingRodState(setpoint_w=setpoint, temperature_c=50.0, target_c=60.0, status=status)


def test_status_text():
    assert state(2).status_text == "heizt"
    assert state(200).status_text == "Störung (Code 200)"
    assert state(7).status_text == "Status 7"


@pytest.mark.parametrize("status, setpoint, heating", [
    (2, 2000, True), (4, 2000, True),  # heating, boost
    (3, 2000, True), (3, 0, False),  # standby: takes power only with a setpoint
    (5, 2000, False), (21, 2000, False), (200, 2000, False),  # at target temperature, switched off, fault
])
def test_heating_and_power(status, setpoint, heating):
    rod = state(status, setpoint)
    assert rod.heating is heating
    assert rod.power_w == (setpoint if heating else 0)


class FakeClient:
    """Stands in for the Modbus client: answers with fixed registers and records writes."""

    connected = True

    def __init__(self, registers=(0, 0, 0, 1), error=False, raises=False):
        self.registers, self.error, self.raises, self.writes = list(registers), error, raises, []

    def response(self):
        return SimpleNamespace(isError=lambda: self.error, registers=self.registers)

    async def read_holding_registers(self, address, count, device_id):
        if self.raises:
            raise ModbusException("timeout")
        return self.response()

    async def write_register(self, address, value, device_id):
        if self.raises:
            raise ModbusException("timeout")
        self.writes.append((address, value))
        return self.response()

    def close(self):
        pass


def rod_with(client):
    rod = MyPvHeatingRod("127.0.0.1")
    rod._client = client
    return rod


async def test_read_decodes_temperatures():
    rod = rod_with(FakeClient([1500, 0xFFF6, 0, 2]))  # -1.0 °C, no target temperature
    result = await rod.read()
    assert (result.setpoint_w, result.temperature_c, result.target_c, result.status) == (1500, -1.0, None, 2)
    rod = rod_with(FakeClient([0, 0, 600, 3]))  # no temperature sensor
    assert (await rod.read()).temperature_c is None


async def test_set_power_stays_in_range():
    client = FakeClient()
    rod = rod_with(client)
    await rod.set_power(-50)
    await rod.set_power(70_000)
    await rod.set_power(1234.7)
    assert client.writes == [(1000, 0), (1000, 65_000), (1000, 1234)]


async def test_errors_become_connection_errors():
    with pytest.raises(ConnectionError, match="lehnt die Abfrage ab"):
        await rod_with(FakeClient(error=True)).read()
    with pytest.raises(ConnectionError, match="lehnt die Abfrage ab"):  # read first: is it a heating rod?
        await rod_with(FakeClient(error=True)).set_power(1000)
    rod = rod_with(FakeClient(error=True))
    rod._identified = True
    with pytest.raises(ConnectionError, match="lehnt die Leistungsvorgabe ab"):
        await rod.set_power(1000)
    with pytest.raises(ConnectionError, match="antwortet nicht"):
        await rod_with(FakeClient(raises=True)).read()
    with pytest.raises(ConnectionError, match="antwortet nicht"):
        await rod_with(FakeClient(raises=True)).set_power(1000)


async def test_unreachable_rod():
    rod = MyPvHeatingRod("127.0.0.1", port=1, timeout=1)
    with pytest.raises(ConnectionError, match="nicht erreichbar"):
        await rod.read()
    assert rod._client is None


async def test_round_trip_with_simulator():
    sim = SimulatedHeatingRod()
    server = await asyncio.start_server(sim.serve_client, "127.0.0.1", 0)
    async with server:
        rod = MyPvHeatingRod("127.0.0.1", port=server.sockets[0].getsockname()[1])
        try:
            await rod.set_power(2500)
            result = await rod.read()
        finally:
            rod.close()
    assert sim.writes == [2500]
    assert (result.setpoint_w, result.temperature_c, result.target_c, result.status) == (2500, 45.0, 60.0, 2)
    assert result.heating and result.power_w == 2500


# a heating rod is only written to when it answers like one: not the inverter whose address was entered by mistake,
# and never the broadcast address 0, which reaches every device behind a gateway
async def test_power_is_only_written_to_a_device_that_answers_like_a_heating_rod():
    for registers in ((0, 0, 0, 0), (0, 2000, 3000, 7), (0, 0, 0, 40000)):  # no status, 200 °C, unknown code
        client = FakeClient(registers)
        with pytest.raises(ConnectionError, match="kein Heizstab"):
            await rod_with(client).set_power(1000)
        assert client.writes == []
    client = FakeClient(raises=True)
    with pytest.raises(ConnectionError):
        await rod_with(client).set_power(1000)
    assert client.writes == []
    client = FakeClient((0, 450, 600, 3))
    rod = rod_with(client)
    await rod.set_power(1000)
    await rod.set_power(0)
    assert client.writes == [(1000, 1000), (1000, 0)]


@pytest.mark.parametrize("unit", [0, 248])
async def test_no_write_to_an_invalid_device_address(unit):
    client = FakeClient((0, 450, 600, 3))
    rod = rod_with(client)
    rod.unit = unit
    with pytest.raises(ConnectionError, match="Geräteadresse"):
        await rod.set_power(1000)
    assert client.writes == []


@pytest.mark.parametrize(("second_sensor", "expected"), [(True, 50.0), (False, None)])
async def test_the_second_sensor_of_an_ac_elwa_2(second_sensor, expected):
    """#800: register 1030; a rod that refuses it is read as before."""
    sim = SimulatedHeatingRod(second_sensor=second_sensor)
    server = await asyncio.start_server(sim.serve_client, "127.0.0.1", 0)
    async with server:
        rod = MyPvHeatingRod("127.0.0.1", port=server.sockets[0].getsockname()[1])
        try:
            result = await rod.read()
        finally:
            rod.close()
    assert (result.temperature_c, result.target_c, result.temperature2_c) == (45.0, 60.0, expected)


class SecondSensorClient(FakeClient):
    """Answers for 1000-1003 as usual and for 1030 with a value, or not at all."""

    def __init__(self, second):
        super().__init__((0, 450, 600, 3))
        self.second, self.asked = second, 0

    async def read_holding_registers(self, address, count, device_id):
        if address != 1030:
            return self.response()
        self.asked += 1
        if self.second is None:
            raise ModbusException("timeout")
        if self.second == "refused":
            return SimpleNamespace(isError=lambda: True, registers=[])
        return SimpleNamespace(isError=lambda: False, registers=[self.second])


@pytest.mark.parametrize(("word", "expected"), [(0, None), (0xFFF6, -1.0), (5000, None)])  # unset, below zero, 500 °C
async def test_values_of_the_second_sensor(word, expected):
    assert (await rod_with(SecondSensorClient(word)).read()).temperature2_c == expected


@pytest.mark.parametrize("answer", [None, "refused"])
async def test_a_second_sensor_without_a_value_is_asked_again_later(monkeypatch, answer):
    """Not with every reading, which would wait for the timeout each time, but one slow answer must not hide it."""
    client = SecondSensorClient(answer)
    rod = rod_with(client)
    for _ in range(2):
        result = await rod.read()
        assert (result.temperature_c, result.temperature2_c) == (45.0, None)
    assert client.asked == 1
    client.second, later = 550, time.monotonic() + 301
    monkeypatch.setattr("openampere.drivers.mypv.time", SimpleNamespace(monotonic=lambda: later))
    assert (await rod.read()).temperature2_c == 55.0
