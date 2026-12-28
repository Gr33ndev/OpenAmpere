# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""my-PV heating rods (AC ELWA-E, AC ELWA 2, AC THOR) over Modbus TCP: continuously adjustable power.

Only the power register is written. The manufacturer asks not to write any other register frequently
(non-volatile memory). In the device's web interface the control type has to be "Modbus TCP" and the
control timeout a little longer than OpenAmpere's interval: without a new value the rod switches off.

Register facts: power setpoint 1000 (W, read/write), water temperature 1001 and target temperature 1002
(0.1 °C), status 1003, on an AC ELWA 2 the external sensor 1030 (0.1 °C, #800). Unit id 1, port 502.
"""

from __future__ import annotations

import asyncio
import math
import time
from dataclasses import dataclass

from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException

REG_POWER = 1000
REG_TEMPERATURE2 = 1030
SECOND_SENSOR_RETRY_S = 300  # after no answer for it: not a timeout with every reading, but not gone for good
STATUS_TEXT = {
    1: "nicht angesteuert", 2: "heizt", 3: "Bereitschaft", 4: "Boost-Heizen", 5: "Wasser hat Zieltemperatur",
    9: "Einrichtung", 20: "Legionellenschutz", 21: "ausgeschaltet", 22: "gesperrt",
}

TEMPERATURES = (-30, 120)  # °C, what a sensor in a hot water tank can read


def _celsius(word: int) -> float | None:
    """A temperature register (0.1 °C, two's complement); 0 is what an unset value reads."""
    return (word - 0x10000 if word & 0x8000 else word) / 10 if word else None


@dataclass
class HeatingRodState:
    setpoint_w: int
    temperature_c: float | None
    target_c: float | None
    status: int
    temperature2_c: float | None = None  # the external sensor, None without one

    @property
    def status_text(self) -> str:
        if self.status >= 200:
            return f"Störung (Code {self.status})"
        return STATUS_TEXT.get(self.status, f"Status {self.status}")

    @property
    def heating(self) -> bool:
        """The rod takes power right now (water not yet at target temperature, no fault)."""
        return self.status in (2, 4) or (self.status == 3 and self.setpoint_w > 0)

    @property
    def power_w(self) -> int:
        """Best estimate of the actual consumption: the setpoint while heating, otherwise 0."""
        return self.setpoint_w if self.heating else 0


def plausible(state: HeatingRodState) -> bool:
    """Whether the registers look like a my-PV heating rod: a status code (faults are 200 and up) and temperatures
    of hot water. Another Modbus device at this address usually refuses the registers or answers with other values."""
    temperatures = [t for t in (state.temperature_c, state.target_c) if t is not None]
    return 0 < state.status < 1000 and all(TEMPERATURES[0] <= t <= TEMPERATURES[1] for t in temperatures)


class MyPvHeatingRod:
    def __init__(self, host: str, port: int = 502, unit: int = 1, timeout: float = 3.0) -> None:
        self.host, self.port, self.unit, self.timeout = host, port, unit, timeout
        self._client: AsyncModbusTcpClient | None = None
        self._lock = asyncio.Lock()
        self._second_sensor_from = 0.0  # asked for the second sensor from then on (monotonic); inf: refused
        self._identified = False  # a reading looked like a my-PV rod: only then is the power register written

    async def _connected(self) -> AsyncModbusTcpClient:
        if self._client is None:
            self._client = AsyncModbusTcpClient(self.host, port=self.port, timeout=self.timeout, retries=0,
                                                reconnect_delay=0)
        if not self._client.connected and not await self._client.connect():
            self._client.close()
            self._client = None
            raise ConnectionError(f"Heizstab unter {self.host}:{self.port} nicht erreichbar")
        return self._client

    async def read(self) -> HeatingRodState:
        async with self._lock:
            client = await self._connected()
            try:
                response = await client.read_holding_registers(REG_POWER, count=4, device_id=self.unit)
            except ModbusException as err:
                raise ConnectionError(f"Heizstab antwortet nicht: {err}") from err
            second = None if response.isError() else await self._read_second(client)
        if response.isError():
            raise ConnectionError("Heizstab lehnt die Abfrage ab. Ist die Ansteuerung auf „Modbus TCP“ gestellt?")
        power, temp, target, status = response.registers
        return HeatingRodState(setpoint_w=power, temperature_c=_celsius(temp), target_c=_celsius(target), status=status,
                               temperature2_c=second)

    async def _read_second(self, client: AsyncModbusTcpClient) -> float | None:
        """The external sensor of an AC ELWA 2. A request of its own: a rod without this register works as before."""
        if time.monotonic() < self._second_sensor_from:
            return None
        try:
            response = await client.read_holding_registers(REG_TEMPERATURE2, count=1, device_id=self.unit)
        except ModbusException:
            self._second_sensor_from = time.monotonic() + SECOND_SENSOR_RETRY_S
            return None
        if response.isError():
            self._second_sensor_from = math.inf
            return None
        value = _celsius(response.registers[0])
        return value if value is not None and TEMPERATURES[0] <= value <= TEMPERATURES[1] else None

    async def set_power(self, watts: int) -> None:
        watts = max(0, min(int(watts), 65_000))
        # never written to a broadcast address (0, every device behind a gateway) or to a device that is not a rod,
        # e.g. the inverter when its address was entered by mistake
        if not 1 <= self.unit <= 247:
            raise ConnectionError("Ungültige Geräteadresse des Heizstabs. Bitte eine Adresse von 1 bis 247 angeben.")
        if not self._identified:
            if not plausible(await self.read()):
                raise ConnectionError(f"Unter {self.host}:{self.port} antwortet kein Heizstab von my-PV. Bitte die "
                                      "Adresse prüfen.")
            self._identified = True
        async with self._lock:
            client = await self._connected()
            try:
                response = await client.write_register(REG_POWER, watts, device_id=self.unit)
            except ModbusException as err:
                raise ConnectionError(f"Heizstab antwortet nicht: {err}") from err
        if response.isError():
            raise ConnectionError("Heizstab lehnt die Leistungsvorgabe ab. Ist die Ansteuerung auf „Modbus TCP“ gestellt?")

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
