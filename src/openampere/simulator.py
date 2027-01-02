# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""FoxESS H3 simulator (Modbus TCP).

Lets you develop and test without a real inverter:

    python -m openampere.simulator --port 5020 --speed 60

Implements a minimal Modbus TCP server (FC03, FC04, FC06, FC16) and a simple
energy model: PV follows a sun curve with clouds, the house draws a base load
with spikes, the battery follows the selected work mode or a remote-control
setpoint, and the grid balances the rest. The remote-control setpoint applies to
the target encoded in the on/off register (FoxESS 46001 bits 3:2, #509): 5 = the
battery, 1 = the inverter's AC side, where PV is curtailed once the battery takes
no more. Lifetime and daily counters integrate.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import math
import random
import ssl
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime

from .drivers.base import WorkMode
from .drivers.foxess.registers import H3_LEGACY, H3_NEW, MODEL_ADDRESS, SERIAL_ADDRESS, RegisterMap, encode
from . import tuya
from .drivers.mtec import registers as mtec
from .drivers.saj import registers as saj
from .drivers.solarmax import registers as solarmax

log = logging.getLogger("openampere.simulator")

ILLEGAL_FUNCTION = 1
ILLEGAL_ADDRESS = 2
ILLEGAL_VALUE = 3
GATEWAY_TARGET_FAILED = 11  # what a Modbus proxy/gateway answers when the inverter does not respond
SERVER_DEVICE_BUSY = 6


@dataclass
class EnergyModel:
    pv_peak_w: float = 9000
    # two module arrays: (share of peak power, hour of maximum sun)
    roof_sides: tuple = ((0.6, 13.0), (0.4, 15.5))
    battery_capacity_wh: float = 10000
    max_battery_w: float = 5000
    base_load_w: float = 350
    soc: float = 50.0
    work_mode: WorkMode = WorkMode.SELF_USE
    min_soc: int = 10
    max_soc: int = 100
    min_soc_on_grid: int = 10
    backup_soc: int | None = None  # SAJ: the reserve of the backup mode, above it the battery supplies the house (#380)
    remote_enabled: bool = False
    remote_power_w: float = 0
    remote_deadline: float = 0
    remote_target: str = "battery"  # what the setpoint controls: battery, ac (inverter's AC side) or grid (meter)
    export_limit_w: float = 6000  # feed-in limit (60 % of 10 kW)
    cloud: float = 0.8
    # live values
    pv_inputs_w: list = field(default_factory=lambda: [0.0, 0.0])
    pv_w: float = 0
    house_w: float = 0
    battery_w: float = 0  # + discharge
    grid_w: float = 0  # + import
    totals: dict = field(default_factory=lambda: dict.fromkeys(
        ("pv", "load", "grid_import", "grid_export", "battery_charge", "battery_discharge"), 0.0))
    today: dict = field(default_factory=lambda: dict.fromkeys(
        ("pv", "load", "grid_import", "grid_export", "battery_charge", "battery_discharge"), 0.0))
    _day: int = -1

    def step(self, now: datetime, dt_s: float) -> None:
        if now.toordinal() != self._day:
            self._day = now.toordinal()
            self.today = dict.fromkeys(self.today, 0.0)

        hour = now.hour + now.minute / 60
        self.cloud = min(1.0, max(0.2, self.cloud + random.uniform(-0.03, 0.03)))
        self.pv_inputs_w = []
        for share, peak_hour in self.roof_sides:
            angle = math.pi * (hour - (peak_hour - 7)) / 14  # 14 h of daylight centred on the peak
            sun = max(0.0, math.sin(angle)) if 0 < angle < math.pi else 0.0
            self.pv_inputs_w.append(self.pv_peak_w * share * sun * self.cloud)
        self.pv_w = sum(self.pv_inputs_w)
        spike = random.choice([0, 0, 0, 0, 1500, 2500]) if random.random() < 0.05 else 0
        self.house_w = self.base_load_w + spike + (400 if 18 <= hour < 22 else 0)

        surplus = self.pv_w - self.house_w  # > 0: excess PV
        if self.remote_enabled and time.monotonic() > self.remote_deadline:
            self.remote_enabled = False  # watchdog expired -> back to work mode
        if self.remote_enabled and self.remote_target == "ac":
            battery = self.remote_power_w - self.pv_w  # AC side = PV + battery (+ = out of the inverter)
        elif self.remote_enabled and self.remote_target == "grid":
            battery = self.house_w - self.pv_w + self.remote_power_w  # grid = -setpoint
        elif self.remote_enabled:
            battery = self.remote_power_w
        elif self.work_mode is WorkMode.SELF_USE:
            battery = -surplus
        elif self.work_mode is WorkMode.FEED_IN_FIRST:
            battery = 0.0 if surplus >= 0 else -surplus
        elif self.work_mode is WorkMode.BACKUP and self.backup_soc is None:
            battery = min(0.0, -surplus)  # only charge from PV, never discharge
        elif self.work_mode is WorkMode.BACKUP:
            battery = -surplus  # down to its own reserve (below)
        else:  # peak shaving
            battery = max(0.0, -surplus - 3000)

        battery = max(-self.max_battery_w, min(self.max_battery_w, battery))
        floor = (self.backup_soc if self.work_mode is WorkMode.BACKUP and self.backup_soc is not None
                 else self.min_soc_on_grid)
        if battery > 0 and self.soc <= floor:
            battery = 0.0
        if battery < 0 and self.soc >= self.max_soc and not self.remote_enabled:
            battery = 0.0
        if battery < 0 and self.soc >= 100:
            battery = 0.0
        if self.remote_enabled and self.remote_target == "ac" and self.remote_power_w - battery < self.pv_w:
            # the battery takes less than the AC setpoint leaves for it: PV is curtailed (evcc, foxess_modbus, #509)
            self._curtail(max(0.0, self.remote_power_w - battery))
        self.battery_w = battery
        self.grid_w = self.house_w - self.pv_w - battery
        if -self.grid_w > self.export_limit_w:  # curtail PV to respect the feed-in limit
            self._curtail(self.pv_w - (-self.grid_w - self.export_limit_w))
            self.grid_w = -self.export_limit_w

        hours = dt_s / 3600
        self.soc = min(100.0, max(0.0, self.soc - battery * hours / self.battery_capacity_wh * 100))
        flows = {
            "pv": self.pv_w * hours,
            "load": self.house_w * hours,
            "grid_import": max(0.0, self.grid_w) * hours,
            "grid_export": max(0.0, -self.grid_w) * hours,
            "battery_charge": max(0.0, -battery) * hours,
            "battery_discharge": max(0.0, battery) * hours,
        }
        for key, wh in flows.items():
            self.totals[key] += wh
            self.today[key] += wh

    def _curtail(self, pv_w: float) -> None:
        factor = pv_w / self.pv_w if self.pv_w else 0
        self.pv_inputs_w = [p * factor for p in self.pv_inputs_w]
        self.pv_w = pv_w


GRID = {"grid_voltage_1": 231.4, "grid_voltage_2": 229.8, "grid_voltage_3": 232.6, "grid_frequency": 50.02}  # #842


class SimulatedInverter:
    def __init__(self, register_map: RegisterMap, model: str, serial: str, *, strict_function: bool,
                 max_connections: int, fault_rate: float = 0.0, latency_s: float = 0.0,
                 read_only: bool = False, unit: int | None = 247) -> None:
        self.unit = unit  # only this Modbus unit id answers (None = any), like a real device behind a gateway
        self.fault_rate = fault_rate  # share of reads answered with "gateway target failed"
        self.latency_s = latency_s  # extra delay per answer (slow proxy / network)
        self.read_only = read_only  # behave like a read-only proxy (rejects writes)
        self.map = register_map
        self.model = model
        self.serial = serial
        self.strict_function = strict_function
        self.max_connections = max_connections
        self.connections = 0
        self.energy = EnergyModel()
        self.meter2_w = 0.0  # a second PV inverter measured by meter 2 (H3 new map, #635); 0 = no such meter
        self.regs: dict[int, int] = {}
        for start, count in (*register_map.blocks, *register_map.grid_blocks):
            for address in range(start, start + count):
                self.regs[address] = 0
        self._write_string(MODEL_ADDRESS, model, 16)
        if register_map is H3_NEW:
            self._write_string(SERIAL_ADDRESS, serial, 16)
        for address, value in zip(register_map.firmware, (150, 120, 0x110)):
            self.regs[address] = value
        self._sync_settings_to_registers()
        self.update_registers()

    def _write_string(self, address: int, text: str, length: int) -> None:
        data = text.encode("ascii")[: length * 2].ljust(length * 2, b"\0")
        for i in range(length):
            self.regs[address + i] = (data[2 * i] << 8) | data[2 * i + 1]

    def _put(self, name: str, value: float, table: dict | None = None) -> None:
        reg = (table or self.map.values)[name]
        raw = int(round(value / reg.scale))
        for i, word in enumerate(encode(reg, raw)):
            self.regs[reg.address + i] = word

    def _get_setting(self, name: str) -> int:
        reg = self.map.settings[name]
        words = [self.regs.get(reg.address + i, 0) for i in range(reg.count)]
        value = words[0] if reg.count == 1 else (words[0] << 16) | words[1]
        if reg.count == 2 and value & 0x80000000:
            value -= 0x100000000
        return value

    def _sync_settings_to_registers(self) -> None:
        e = self.energy
        self._put("work_mode", self.map.work_modes[e.work_mode], self.map.settings)
        self._put("min_soc", e.min_soc, self.map.settings)
        self._put("max_soc", e.max_soc, self.map.settings)
        self._put("min_soc_on_grid", e.min_soc_on_grid, self.map.settings)
        self._put("remote_enable", 0, self.map.settings)
        self._put("remote_timeout", 0, self.map.settings)
        self._put("remote_power", 0, self.map.settings)
        if "remote_countdown" in self.map.settings:
            self._put("remote_countdown", 0, self.map.settings)
        if "export_limit" in self.map.settings:
            self._put("export_limit", e.export_limit_w, self.map.settings)

    def on_write(self, address: int) -> None:
        """Apply settings after a register write."""
        e, s = self.energy, self.map.settings
        modes = {v: k for k, v in self.map.work_modes.items()}
        if address == s["work_mode"].address:
            e.work_mode = modes.get(self._get_setting("work_mode"), e.work_mode)
        e.min_soc = self._get_setting("min_soc")
        e.max_soc = self._get_setting("max_soc")
        e.min_soc_on_grid = self._get_setting("min_soc_on_grid")
        enable = self._get_setting("remote_enable")  # bit 0 on, bit 1 consumer sign, bits 3:2 target (#509)
        power = self._get_setting("remote_power")
        e.remote_power_w = -power if enable & 2 else power
        e.remote_target = ("ac", "battery", "grid", "ac")[(enable >> 2) & 3]
        if "export_limit" in self.map.settings:
            e.export_limit_w = self._get_setting("export_limit")
        enabled = bool(enable & 1)
        if enabled:
            timeout = self._get_setting("remote_timeout") or 60
            e.remote_deadline = time.monotonic() + timeout
        e.remote_enabled = enabled

    def update_registers(self) -> None:
        e = self.energy
        m = self.map
        if not e.remote_enabled and self._get_setting("remote_enable"):
            self._put("remote_enable", 0, m.settings)  # watchdog expired
        if "remote_countdown" in m.settings:
            left = max(0, round(e.remote_deadline - time.monotonic())) if e.remote_enabled else 0
            self._put("remote_countdown", left, m.settings)
        temps = {
            "inverter_temperature": 28 + e.pv_w / 1000 * 2.5,
            "battery_temperature": 22 + abs(e.battery_w) / 1500,
        }
        temps["battery_cell_temp_max"] = temps["battery_temperature"] + 1.2
        temps["battery_cell_temp_min"] = temps["battery_temperature"] - 0.8

        def pv_input(index: int, prefix: str) -> dict:
            power = e.pv_inputs_w[index] if index < len(e.pv_inputs_w) else 0.0
            voltage = 360 + power / 60 if power > 5 else 0.0
            return {f"{prefix}_power": power, f"{prefix}_voltage": voltage,
                    f"{prefix}_current": power / voltage if voltage else 0.0}

        values = {
            "battery_soc": round(e.soc),
            "battery_power": e.battery_w,
            "battery_voltage": 400 + e.soc * 0.5,
            "battery_current": e.battery_w / 450,
            "battery_temperature": temps["battery_temperature"],
            "battery_soh": 98,
            "inverter_state": 3,
            "alarm1": 0, "alarm2": 0, "alarm3": 0,
        }
        if m is H3_NEW:
            values.update({
                **temps,
                **pv_input(0, "mppt1"), **pv_input(1, "mppt2"), **pv_input(2, "mppt3"),
                **pv_input(0, "pv1"), **pv_input(1, "pv2"), **pv_input(2, "pv3"), **pv_input(3, "pv4"),
                "bms1_connected": 1,
                "grid_power": -e.grid_w,
                "pv_power": e.pv_w,
                "house_power": e.house_w + max(0.0, self.meter2_w),  # the extra inverter supplies the house too
                "meter2_active": 1 if self.meter2_w else 0,
                "meter2_power": self.meter2_w,
                "off_grid_flags": 0,
            })
        else:
            values.update({
                **pv_input(0, "pv1"), **pv_input(1, "pv2"),
                "inverter_temperature": temps["inverter_temperature"], "ambient_temperature": 21.0,
                **{f"grid_ct_{p}": -e.grid_w / 3 for p in "rst"},
                **{f"load_{p}": e.house_w / 3 for p in "rst"},
            })
        for key in e.totals:
            values[f"{key}_total"] = e.totals[key]
            values[f"{key}_today"] = e.today[key]
        for name, value in values.items():
            if name in m.values:
                self._put(name, value)
        for name, value in GRID.items():
            self._put(name, value, m.values if name in m.values else m.grid_values)

    # ---- Modbus TCP ------------------------------------------------------

    def readable(self, function: int, address: int, count: int) -> bool:
        if self.strict_function and function != self.map.read_function:
            # settings and identity registers are holding registers only
            if function == 4 and address >= 40000:
                return False
            if function == 3 and 31000 <= address < 40000 and self.map.read_function == 4:
                return False
        return all(a in self.regs for a in range(address, address + count))

    def handle(self, pdu: bytes) -> bytes:
        function = pdu[0]
        if function in (3, 4) and self.fault_rate and random.random() < self.fault_rate:
            return bytes([function | 0x80, GATEWAY_TARGET_FAILED])
        if function in (6, 16) and self.read_only:
            return bytes([function | 0x80, ILLEGAL_FUNCTION])
        if function in (3, 4):
            address, count = struct.unpack(">HH", pdu[1:5])
            if not 1 <= count <= 125 or not self.readable(function, address, count):
                return bytes([function | 0x80, ILLEGAL_ADDRESS])
            words = [self.regs[a] for a in range(address, address + count)]
            return struct.pack(">BB", function, count * 2) + struct.pack(f">{count}H", *words)
        if function == 6:
            address, value = struct.unpack(">HH", pdu[1:5])
            if address not in self.regs or address < 40000:
                return bytes([function | 0x80, ILLEGAL_ADDRESS])
            self.regs[address] = value
            self.on_write(address)
            return pdu[:5]
        if function == 16:
            address, count, _ = struct.unpack(">HHB", pdu[1:6])
            words = struct.unpack(f">{count}H", pdu[6:6 + count * 2])
            if any(a not in self.regs or a < 40000 for a in range(address, address + count)):
                return bytes([function | 0x80, ILLEGAL_ADDRESS])
            for i, word in enumerate(words):
                self.regs[address + i] = word
            self.on_write(address)
            return pdu[:5]
        return bytes([function | 0x80, ILLEGAL_FUNCTION])

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # a client that closed its connection right before is counted until its handler has read the end; a busy
        # test run can accept the next connection first, so a moment's grace before refusing
        for _ in range(10):
            if self.connections < self.max_connections:
                break
            await asyncio.sleep(0.005)
        if self.connections >= self.max_connections:
            log.warning("connection refused: limit of %d reached", self.max_connections)
            writer.close()
            return
        self.connections += 1
        try:
            while True:
                header = await reader.readexactly(7)
                transaction, protocol, length, unit = struct.unpack(">HHHB", header)
                pdu = await reader.readexactly(length - 1)
                if self.unit is not None and unit != self.unit:
                    response = bytes([pdu[0] | 0x80, GATEWAY_TARGET_FAILED])  # no such device on the bus
                else:
                    response = self.handle(pdu)
                if self.latency_s:
                    await asyncio.sleep(self.latency_s)
                writer.write(struct.pack(">HHHB", transaction, protocol, len(response) + 1, unit) + response)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.connections -= 1
            writer.close()


class SajSimulatedInverter(SimulatedInverter):
    """SAJ H2 register layout on top of the same energy model. Accepts the writes of the control (#377): battery
    settings, work mode, the charge slots of the time-of-use mode (charging while a slot runs on the clock of the
    simulator) and the export limit."""

    WRITABLE = frozenset({saj.CHARGE_ENABLE_ADDRESS, *range(0x3606, 0x3606 + 3 * 7), *saj.SOC_ADDRESSES.values(),
                          saj.APP_MODE_ADDRESS, saj.EXPORT_LIMIT_ADDRESS, saj.EXPORT_MODE_ADDRESS,
                          saj.TOU_OUTSIDE_ADDRESS, saj.BACKUP_SOC_ADDRESS})

    def __init__(self, *, device_type: int = 0x005B, serial: str = "HST2103SIM00001", unit: int = 1,
                 max_connections: int = 2, fault_rate: float = 0.0, latency_s: float = 0.0,
                 depth_registers: bool = True, read_only: bool = False, rated_w: int = 10000) -> None:
        self.map = None
        self.depth_registers = depth_registers
        self.model = f"SAJ {saj.DEVICE_TYPES.get(device_type, hex(device_type))}"
        self.serial = serial
        self.strict_function = False
        self.max_connections = max_connections
        self.connections = 0
        self.fault_rate, self.latency_s, self.read_only, self.unit = fault_rate, latency_s, read_only, unit
        self.rated_w = rated_w
        self.meter_b_w = 0.0  # an extra PV inverter measured by Meter B (#419); 0 = no such meter
        self.clock = datetime.now  # the inverter's clock, which the charge slots follow
        self.energy = EnergyModel()
        self.regs = {}
        for start, count in (*saj.BLOCKS, *saj.GRID_BLOCKS):
            for address in range(start, start + count):
                self.regs[address] = 0
        for address in (*self.WRITABLE, *range(saj.TIME_ADDRESS, saj.TIME_ADDRESS + 4), 0x365B):
            self.regs.setdefault(address, 0)
        self.regs[saj.TOU_OUTSIDE_ADDRESS] = 1
        self.regs[saj.EXPORT_LIMIT_ADDRESS] = 1000
        if depth_registers:
            for i, value in enumerate((20, 5, 100, 0)):  # on grid, off grid, charge limit, app mode
                self.regs[saj.DEPTH_ADDRESS + i] = value
            self.regs[saj.BACKUP_SOC_ADDRESS] = 10
        else:  # firmware without the settings registers rejects them
            for address in (*range(saj.DEPTH_ADDRESS, saj.DEPTH_ADDRESS + 4), saj.BACKUP_SOC_ADDRESS):
                self.regs.pop(address, None)
        info = [device_type, self.rated_w, 1234] + [0] * 26
        text = serial.encode("ascii")[:20].ljust(20, b"\0")
        info[3:13] = [(text[2 * i] << 8) | text[2 * i + 1] for i in range(10)]
        info[23:26] = [1050, 1020, 1010]
        for i, word in enumerate(info):
            self.regs[saj.INFO_ADDRESS + i] = word
        self.on_write(saj.APP_MODE_ADDRESS)
        self.update_registers()

    def handle(self, pdu: bytes) -> bytes:
        self._sync()
        function = pdu[0]
        if function in (6, 16) and not self.read_only:
            address, count = struct.unpack(">HH", pdu[1:5]) if function == 16 else (pdu[1] << 8 | pdu[2], 1)
            if any(a not in self.WRITABLE or a not in self.regs for a in range(address, address + count)):
                return bytes([function | 0x80, ILLEGAL_ADDRESS])
            if function == 6:
                self.regs[address] = struct.unpack(">H", pdu[3:5])[0]
            else:
                words = struct.unpack(f">{count}H", pdu[6:6 + count * 2])
                for i, word in enumerate(words):
                    self.regs[address + i] = word
            self.on_write(address)
            return pdu[:5]
        return super().handle(pdu)

    def on_write(self, address: int) -> None:
        e = self.energy
        if saj.DEPTH_ADDRESS in self.regs:
            e.min_soc_on_grid = self.regs[saj.SOC_ADDRESSES["min_soc_on_grid"]]
            e.min_soc = self.regs[saj.SOC_ADDRESSES["min_soc"]]
            e.max_soc = self.regs[saj.SOC_ADDRESSES["max_soc"]]
            e.work_mode = WorkMode.BACKUP if self.regs[saj.APP_MODE_ADDRESS] == 2 else WorkMode.SELF_USE
            e.backup_soc = self.regs[saj.BACKUP_SOC_ADDRESS]
        mode = self.regs[saj.EXPORT_MODE_ADDRESS]
        e.export_limit_w = (self.regs[saj.EXPORT_LIMIT_ADDRESS] * self.rated_w / 1000
                            if mode in saj.EXPORT_POWER_MODES else self.rated_w)
        self._sync()

    def _sync(self) -> None:
        """The clock registers, and charging while a charge slot of the time-of-use mode runs."""
        now = self.clock()
        for i, word in enumerate((now.year, now.month << 8 | now.day, now.hour << 8 | now.minute, now.second << 8)):
            self.regs[saj.TIME_ADDRESS + i] = word
        minute, day = now.hour * 60 + now.minute, 1 << now.weekday()
        power = 0
        if self.regs.get(saj.APP_MODE_ADDRESS) == saj.APP_MODE_TIME:
            for n in range(7):
                if not self.regs[saj.CHARGE_ENABLE_ADDRESS] & (1 << n):
                    continue
                start, end, days = (self.regs[0x3606 + 3 * n + i] for i in range(3))
                if days >> 8 & day and (start >> 8) * 60 + (start & 0xFF) <= minute < (end >> 8) * 60 + (end & 0xFF):
                    power = (days & 0xFF) * self.rated_w / 100
        self.energy.remote_enabled = power > 0
        self.energy.remote_power_w = -power
        self.energy.remote_deadline = time.monotonic() + 3600

    def update_registers(self) -> None:
        e = self.energy

        def put(name: str, value: float) -> None:
            reg = saj.VALUES.get(name) or saj.GRID_VALUES[name]
            for i, word in enumerate(encode(reg, int(round(value / reg.scale)))):
                self.regs[reg.address + i] = word

        for name, value in GRID.items():
            put(name, value)
        put("running_mode", 2)
        put("inverter_temperature", 30 + e.pv_w / 400)
        put("ambient_temperature", 21)
        # the read-back registers follow the settings
        put("app_mode", self.regs.get(saj.APP_MODE_ADDRESS, 0))
        put("max_soc", e.max_soc)
        put("min_soc_on_grid", e.min_soc_on_grid if self.depth_registers else 20)
        put("reserve_soc", 10)
        put("battery_voltage", 52)
        put("battery_current", -e.battery_w / 52)
        put("battery_temperature", 23)
        put("battery_soc", e.soc)
        for i in range(4):
            power = e.pv_inputs_w[i] if i < len(e.pv_inputs_w) else 0.0
            voltage = 300 + power / 50 if power > 5 else 0.0
            put(f"pv{i + 1}_voltage", voltage)
            put(f"pv{i + 1}_current", power / voltage if voltage else 0)
            put(f"pv{i + 1}_power", power)
        put("house_power", e.house_w + max(0.0, self.meter_b_w))  # the extra inverter supplies the house too
        put("meter_b_pv_power", self.meter_b_w)
        put("pv_power", e.pv_w)
        put("battery_power", e.battery_w)
        put("grid_power", e.grid_w)
        for key, flow in (("pv", "pv"), ("load", "load"), ("battery_charge", "battery_charge"),
                          ("battery_discharge", "battery_discharge")):
            put(f"{key}_today", e.today[flow])
            put(f"{key}_total", e.totals[flow])
        for direction in ("import", "export"):
            put(f"grid_{direction}_sum_today", e.today[f"grid_{direction}"])
            put(f"grid_{direction}_sum_total", e.totals[f"grid_{direction}"])
            put(f"grid_{direction}_l1_today", e.today[f"grid_{direction}"] / 3)
            put(f"grid_{direction}_l1_total", e.totals[f"grid_{direction}"] / 3)
        put("battery_count", 1)
        put("battery_soh", 97)
        put("battery1_temperature", 23)


class SolarmaxSimulatedInverter(SimulatedInverter):
    """Solarmax MAX.STORAGE (#519): input registers only (FC04), 32-bit values with the low word first, Solarmax's
    signs (battery + = charging, grid + = export). connectivity: "unlocked" fills the registers of "Connectivity+"
    (130–159), "rejected" refuses them, "zeros" answers them with 0, "silent" answers them with "gateway target failed"
    (all possible without it on a real device, not known which). Writes are refused: the driver only reads."""

    def __init__(self, *, unit: int = 1, max_connections: int = 2, fault_rate: float = 0.0, latency_s: float = 0.0,
                 connectivity: str = "unlocked", rated_w: int = 10000, firmware: int = 344,
                 serial: int = 12345678) -> None:
        self.map = None
        self.model = "Solarmax MAX.STORAGE"
        self.serial = str(serial)
        self.strict_function = False
        self.max_connections = max_connections
        self.connections = 0
        self.fault_rate, self.latency_s, self.read_only, self.unit = fault_rate, latency_s, True, unit
        self.connectivity = connectivity
        self.extra_pv_w = 0.0  # another inverter connected to the MAX.STORAGE (112 = own + others)
        self.energy = EnergyModel()
        # lifetime counters of a plant that has run for a while (whole kWh on the device)
        self.counter_base = {"pv": 12_000_000.0, "grid_import": 3_000_000.0, "grid_export": 6_000_000.0,
                             "battery_charge": 2_500_000.0, "battery_discharge": 2_300_000.0}
        start, count = solarmax.STANDARD_BLOCK
        self.regs = dict.fromkeys(range(start, start + count), 0)
        if connectivity != "rejected":
            self.regs.update(dict.fromkeys(range(130, 144), 0))
            self.regs.update(dict.fromkeys(range(solarmax.COUNTER_BLOCK[0], sum(solarmax.COUNTER_BLOCK)), 0))
        self._put("serial", serial)
        self._put("firmware", firmware)
        self._put("rated_power", rated_w)
        self.update_registers()

    def _put(self, name: str, value: float) -> None:
        reg = solarmax.VALUES[name]
        for i, word in enumerate(encode(reg, int(round(value / reg.scale)))):
            self.regs[reg.address + i] = word

    def readable(self, function: int, address: int, count: int) -> bool:
        return function == solarmax.READ_FUNCTION and super().readable(function, address, count)

    def handle(self, pdu: bytes) -> bytes:
        if self.connectivity == "silent" and pdu[0] == solarmax.READ_FUNCTION \
                and struct.unpack(">H", pdu[1:3])[0] >= 130:
            return bytes([pdu[0] | 0x80, GATEWAY_TARGET_FAILED])
        return super().handle(pdu)

    def update_registers(self) -> None:
        e = self.energy
        self._put("device_state", 1)
        self._put("pv_power", e.pv_w)
        self._put("pv_plant_power", e.pv_w + self.extra_pv_w)
        self._put("battery_power", -e.battery_w)  # Solarmax: + = charging
        self._put("house_power", e.house_w)
        self._put("grid_power", -e.grid_w)  # Solarmax: + = export
        self._put("pv_ac_power", (e.pv_w + self.extra_pv_w) * 0.97)
        self._put("battery_soc", round(e.soc))
        self._put("battery_capacity", 10)
        self._put("battery_energy", int(e.soc / 10))
        for i, address in enumerate((125, 126)):  # per MPPT, whole kW
            self.regs[address] = int(e.pv_inputs_w[i] // 1000) if i < len(e.pv_inputs_w) else 0
        if self.connectivity == "unlocked":
            self.regs[137], self.regs[138] = 180, 230  # cell temperatures, 0.1 °C
            for flow, base in self.counter_base.items():
                self._put(f"{flow}_total", (base + e.totals[flow]) // 1000 * 1000)  # whole kWh


class SimulatedSenec:
    """Senec.Home V3 over its local web interface (#521): POST /lala.cgi with JSON, every value a typed hex string, on
    the same energy model. Plain HTTP (a real device answers HTTPS with a self-signed certificate since about firmware
    825). A request for FACTORY sets a session cookie, as on newer firmware; `requests` keeps every request as
    (path, form, cookie sent). Everything else gets 404, writes are not taken."""

    def __init__(self, *, system_type: int = 19, device_id: int = 0x12345678, require_session: bool = False) -> None:
        self.energy = EnergyModel()
        # require_session: like newer firmware, ENERGY only with the cookie of the current session (403 otherwise);
        # a restart of the device starts a new session
        self.require_session, self.session = require_session, "sim1"
        self.system_type, self.device_id = system_type, device_id
        self.requests: list[tuple[str, dict, bool]] = []
        self.model = "Senec.Home V3 hybrid"

    @staticmethod
    def _float(value: float) -> str:
        return "fl_" + struct.pack(">f", float(value)).hex().upper()

    def values(self) -> dict:
        e = self.energy
        return {
            "ENERGY": {"STAT_STATE": f"u8_{14:02X}", "GUI_INVERTER_POWER": self._float(e.pv_w),
                       "GUI_BAT_DATA_POWER": self._float(-e.battery_w),  # Senec: + = charging
                       "GUI_BAT_DATA_FUEL_CHARGE": self._float(e.soc), "GUI_GRID_POW": self._float(e.grid_w),
                       "GUI_HOUSE_POW": self._float(e.house_w), "GUI_BAT_DATA_VOLTAGE": self._float(52.0),
                       "GUI_BAT_DATA_CURRENT": self._float(-e.battery_w / 52.0)},
            "FACTORY": {"SYS_TYPE": f"u8_{self.system_type:02X}", "COUNTRY": "u8_00",
                        "DEVICE_ID": f"u8_{self.device_id:08X}"},
        }

    def answer(self, form: dict) -> dict:
        values = self.values()
        return {section: {key: values.get(section, {}).get(key, "VARIABLE_NOT_FOUND") for key in keys}
                for section, keys in form.items() if isinstance(keys, dict)}

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            first = await reader.readexactly(1)
            if first == b"\x16":  # a TLS handshake: this simulator speaks plain HTTP only
                return
            head = first + await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            method, path = lines[0].split(" ")[:2]
            headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:] if line)}
            body = await reader.readexactly(int(headers.get("content-length", "0")))
            if method != "POST" or path != "/lala.cgi":
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            form = json.loads(body or b"{}")
            current = f"senec_session={self.session}" in headers.get("cookie", "")
            self.requests.append((path, form, current))
            if self.require_session and "FACTORY" not in form and not current:
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            data = json.dumps(self.answer(form)).encode()
            cookie = f"Set-Cookie: senec_session={self.session}; Path=/\r\n" if "FACTORY" in form else ""
            writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
                         f"{cookie}Connection: close\r\n\r\n".encode() + data)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            try:
                await writer.drain()
            except ConnectionError:
                pass
            writer.close()


class SimulatedRct:
    """RCT Power Storage DC over RCT's own protocol on TCP (#646), on the same energy model: answers a READ of a known
    object with RESPONSE (LONG_RESPONSE for text) and nothing for an unknown one, like the device. Writes are not taken.
    `requests` keeps every object id asked for; `silent` makes it accept connections but answer nothing; without `battery` it answers the
    battery objects like a Power Inverter (#795): a state of charge of 0.5, a voltage, and
    everything else 0."""

    def __init__(self, *, serial: str = "SIMRCT00000001", silent: bool = False, battery: bool = True) -> None:
        from .drivers.rct import protocol
        self.p = protocol
        self.energy = EnergyModel()
        self.serial, self.silent, self.battery = serial, silent, battery
        self.requests: list[int] = []
        self.model = "RCT Power Storage DC"

    def values(self) -> dict:
        e = self.energy
        pv = e.pv_inputs_w + [0.0] * (2 - len(e.pv_inputs_w))
        values = {
            "inverter_sn": self.serial, "svnversion": "SIM-1.0",
            "dc_a_power": pv[0], "dc_b_power": pv[1], "dc_a_voltage": 520.0 if pv[0] else 0.0,
            "dc_b_voltage": 480.0 if pv[1] else 0.0, "house_power": e.house_w, "grid_power": e.grid_w,
            "battery_power": e.battery_w, "inverter_power": pv[0] + pv[1] + e.battery_w,
            "battery_soc": e.soc / 100, "battery_soh": 0.97, "battery_voltage": 380.0,
            "battery_current": e.battery_w / 380.0, "battery_temperature": 24.0, "heat_sink_temperature": 38.0,
            "inverter_state": 4,
            "pv_a_total": 1_000_000 + e.totals["pv"] * 0.6, "pv_b_total": 500_000 + e.totals["pv"] * 0.4,
            "grid_import_total": 300_000 + e.totals["grid_import"], "grid_export_total": 800_000 + e.totals["grid_export"],
            "load_total": 900_000 + e.totals["load"], "battery_charge_total": 200_000 + e.totals["battery_charge"],
            "battery_discharge_total": 180_000 + e.totals["battery_discharge"],
            "soc_min": e.min_soc / 100, "soc_max": e.max_soc / 100,
        }
        if not self.battery:
            values.update({name: 0.0 for name in values if name.startswith("battery_")}, battery_soc=0.5,
                          battery_voltage=75.0)
        return values

    def answer(self, oid: int) -> bytes:
        from .drivers.rct.driver import NAMES, OBJECTS
        name = NAMES.get(oid)
        if name is None:
            return b""
        kind = OBJECTS[name][1]
        command = self.p.LONG_RESPONSE if kind == self.p.STRING else self.p.RESPONSE
        return self.p.frame(command, oid, self.p.encode(kind, self.values()[name]))

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        frames = self.p.FrameReader()
        try:
            while chunk := await reader.read(4096):
                for command, oid, _ in frames.feed(chunk):
                    self.requests.append(oid)
                    if command == self.p.READ and not self.silent:
                        writer.write(self.answer(oid))
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()


def crc16(data: bytes) -> int:
    """Modbus RTU checksum."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


class MtecSimulatedInverter(SimulatedInverter):
    """M-TEC Energy-Butler GEN3 (#520) on the same energy model: holding registers, high word first, M-TEC's signs
    (grid + = export, battery + = discharging). rtu: RTU frames over TCP like the Wi-Fi/LAN module on port 5743 (a
    request in another framing gets no answer), else plain Modbus TCP. Writes are refused."""

    def __init__(self, *, unit: int = 252, rtu: bool = False, max_connections: int = 2, serial: str = "MTEC10K3G25SIM",
                 fault_rate: float = 0.0, latency_s: float = 0.0) -> None:
        self.map = None
        self.model, self.serial, self.strict_function = "M-TEC Energy-Butler GEN3", serial, False
        self.max_connections, self.connections = max_connections, 0
        self.fault_rate, self.latency_s, self.read_only, self.unit, self.rtu = fault_rate, latency_s, True, unit, rtu
        self.energy = EnergyModel()
        self.regs = {}
        for start, count in mtec.BLOCKS:
            self.regs.update(dict.fromkeys(range(start, start + count), 0))
        self._write_string(10000, serial, 8)
        self.regs[10008] = 0x0103
        for i, word in enumerate((0x1B34, 0x0500, 0x0304, 0x0100)):  # firmware bytes
            self.regs[10011 + i] = word
        self.counter_base = {"pv": 9_000_000.0, "grid_import": 2_000_000.0, "grid_export": 5_000_000.0,
                             "battery_charge": 1_500_000.0, "battery_discharge": 1_400_000.0}
        self.update_registers()

    def _put(self, name: str, value: float) -> None:
        reg = mtec.VALUES[name]
        for i, word in enumerate(encode(reg, int(round(value / reg.scale)))):
            self.regs[reg.address + i] = word

    def readable(self, function: int, address: int, count: int) -> bool:
        return function == 3 and super().readable(function, address, count)

    def update_registers(self) -> None:
        e = self.energy
        grid_raw = -e.grid_w  # M-TEC: + = export
        self._put("running_state", 2)
        for phase in (1, 2, 3):
            self._put(f"grid_l{phase}_power", grid_raw / 3)
        self._put("grid_power", grid_raw)
        self._put("inverter_power", e.house_w + grid_raw)  # house = inverter − grid
        self._put("pv_power", e.pv_w)
        for i in (1, 2):
            power = e.pv_inputs_w[i - 1] if i - 1 < len(e.pv_inputs_w) else 0.0
            voltage = 350 + power / 50 if power > 5 else 0.0
            self._put(f"pv{i}_power", power)
            self._put(f"pv{i}_voltage", voltage)
            self._put(f"pv{i}_current", power / voltage if voltage else 0.0)
        self._put("backup_power", 0)
        self._put("battery_voltage", 230)
        self._put("battery_current", e.battery_w / 230)
        self._put("battery_power", e.battery_w)  # + = discharging
        self._put("battery_soc", e.soc)
        self._put("battery_soh", 98)
        for flow, base in self.counter_base.items():
            self._put(f"{flow}_total", base + e.totals[flow])
            self._put(f"{flow}_today", e.today[flow])

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if not self.rtu:
            await super().serve_client(reader, writer)
            return
        if self.connections >= self.max_connections:
            writer.close()
            return
        self.connections += 1
        try:
            while True:
                frame = await reader.readexactly(8)  # unit, function, address, count, CRC
                if crc16(frame[:6]) != int.from_bytes(frame[6:8], "little") or frame[0] != self.unit:
                    continue  # not an RTU request for this unit: an RTU device stays silent
                pdu = self.handle(frame[1:6])
                answer = bytes([frame[0]]) + pdu
                writer.write(answer + crc16(answer).to_bytes(2, "little"))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.connections -= 1
            writer.close()


def self_signed_tls(name: str = "envoy.local") -> ssl.SSLContext:
    """A server context with a fresh self-signed certificate, like the IQ Gateway's (for the Enphase simulator)."""
    import tempfile
    from datetime import timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(tz=None).astimezone()
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30)).sign(key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as folder:
        cert_file, key_file = f"{folder}/cert.pem", f"{folder}/key.pem"
        with open(cert_file, "wb") as out:
            out.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(key_file, "wb") as out:
            out.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
        context.load_cert_chain(cert_file, key_file)
    return context


class SimulatedEnphase:
    """Enphase IQ Gateway with IQ Batteries (#522). Serve it with ssl=self_signed_tls() like a real gateway (the driver
    sends the token only over HTTPS), or without TLS for a gateway that answers plain HTTP: /info without a token, /production.json, /ivp/livedata/status and /ivp/ensemble/inventory only with
    "Authorization: Bearer <token>" (401 otherwise), on the same energy model. Enphase's signs: net-consumption
    + = import, storage + = discharging. `requests` keeps (path, authorised)."""

    def __init__(self, *, token: str = "sim-token", serial: str = "122100000001", batteries: bool = True) -> None:
        self.energy = EnergyModel()
        self.token, self.serial, self.batteries = token, serial, batteries
        self.requests: list[tuple[str, bool]] = []
        self.refused: set[str] = set()  # paths answered with 401 whatever the token (some software and token types)
        self.model = "Enphase IQ Gateway"

    def answer(self, path: str) -> object:
        e = self.energy
        if path.startswith("/production.json"):
            return {"production": [{"type": "inverters", "activeCount": 20, "wNow": e.pv_w},
                                   {"type": "eim", "measurementType": "production", "activeCount": 1, "wNow": e.pv_w}],
                    "consumption": [{"type": "eim", "measurementType": "total-consumption", "activeCount": 1,
                                     "wNow": e.house_w},
                                    {"type": "eim", "measurementType": "net-consumption", "activeCount": 1,
                                     "wNow": e.grid_w}]}
        if path == "/ivp/livedata/status":  # without IQ Batteries too, with 0 W (as gateways on software 7+)
            power = round(e.battery_w * 1000) if self.batteries else 0
            return {"meters": {"soc": round(e.soc) if self.batteries else 0, "storage": {"agg_p_mw": power}}}
        if path == "/ivp/ensemble/inventory":
            return [{"type": "ENCHARGE", "devices": [{"percentFull": round(e.soc)}, {"percentFull": round(e.soc)}]}] \
                if self.batteries else []
        return None

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            first = await reader.readexactly(1)
            if first == b"\x16":  # a TLS handshake: this simulator speaks plain HTTP only
                return
            head = first + await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            method, path = lines[0].split(" ")[:2]
            headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:] if line)}
            authorised = headers.get("authorization") == f"Bearer {self.token}"
            self.requests.append((path, authorised))
            if method == "GET" and path == "/info":
                body = (f"<?xml version='1.0'?><envoy_info><device><sn>{self.serial}</sn><pn>800-00654-r08</pn>"
                        "<software>D8.2.4382</software></device></envoy_info>").encode()
                status, kind = "200 OK", "text/xml"
            elif method != "GET" or self.answer(path) is None:
                body, status, kind = b"", "404 Not Found", "text/plain"
            elif not authorised or path in self.refused:
                body, status, kind = b"", "401 Unauthorized", "text/plain"
            else:
                body, status, kind = json.dumps(self.answer(path)).encode(), "200 OK", "application/json"
            writer.write(f"HTTP/1.1 {status}\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n"
                         "Connection: close\r\n\r\n".encode() + body)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            try:
                await writer.drain()
            except ConnectionError:
                pass
            writer.close()


class SimulatedHeatingRod(SimulatedInverter):
    """my-PV AC ELWA-style heating rod: power setpoint at 1000, temperature 1001, target 1002, status 1003.
    The water warms up while power is applied; without a new setpoint within `timeout_s` it switches off."""

    def __init__(self, *, unit: int = 1, max_watts: int = 3000, timeout_s: float = 60.0,
                 second_sensor: bool = False) -> None:
        self.unit, self.max_watts, self.timeout_s = unit, max_watts, timeout_s
        self.max_connections, self.connections, self.latency_s = 3, 0, 0.0
        self.temperature, self.target, self.setpoint, self.last_write = 45.0, 60.0, 0, 0.0
        self.writes: list[int] = []
        self.second_sensor = second_sensor  # the external one of an AC ELWA 2, higher in the tank and warmer (#800)

    def tick(self, seconds: float, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if self.setpoint and now - self.last_write > self.timeout_s:
            self.setpoint = 0  # control timeout: the device stops by itself
        heat = self.power_w * seconds / 3600 / 1000 * 4.3  # roughly 200 l of water: 4.3 K per kWh
        self.temperature = max(20.0, self.temperature + heat - seconds / 3600 * 0.3)

    @property
    def status(self) -> int:
        if self.temperature >= self.target:
            return 5
        return 2 if self.setpoint else 3

    @property
    def power_w(self) -> int:
        return min(self.setpoint, self.max_watts) if self.status == 2 else 0

    def handle(self, pdu: bytes) -> bytes:
        function = pdu[0]
        if function == 3:
            address, count = struct.unpack(">HH", pdu[1:5])
            regs = {1000: self.setpoint, 1001: round(self.temperature * 10), 1002: round(self.target * 10),
                    1003: self.status}
            if self.second_sensor:
                regs[1030] = round(self.temperature * 10) + 50
            if any(a not in regs for a in range(address, address + count)):
                return bytes([function | 0x80, ILLEGAL_ADDRESS])
            return struct.pack(">BB", function, count * 2) + struct.pack(f">{count}H", *(regs[a] for a in range(address, address + count)))
        if function == 6:
            address, value = struct.unpack(">HH", pdu[1:5])
            if address != 1000:
                return bytes([function | 0x80, ILLEGAL_ADDRESS])
            self.setpoint, self.last_write = value, time.monotonic()
            self.writes.append(value)
            return pdu[:5]
        return bytes([function | 0x80, ILLEGAL_FUNCTION])


class SimulatedFoxCharger(SimulatedInverter):
    """FoxESS AC EV Charger for the read-only wallbox check (#325), with the register addresses OpenAmpere assumes
    (wallbox/foxess.py, not yet confirmed on a device). `busy`: like a charger outside the app's "Modbus TCP" mode
    that refuses reads; `single_phase`: without the phase-switching registers 0x3008–0x300B; `charging`: a car
    charges at 16 A on three phases (the live view, #439). Every function code is kept in `functions` (the check and
    the live view must only read); the read/write registers 0x3000–0x300B take function code 16, every accepted write
    is kept in `writes` as (address, value). Work mode 2 ("locked") sets the status to 8, like a real charger (#464).
    Session control 0x4001 (function code 6, #465): 1 starts a car that is plugged in at the current of 0x3001, 2
    pauses it; like a real charger, a current written after a stop starts charging again (`restarted_by_current`)."""

    def __init__(self, *, unit: int = 1, busy: bool = False, single_phase: bool = False,
                 model: str = "A022KP1", serial: str = "SIMULATEDCHARGER", charging: bool = False) -> None:
        self.unit, self.busy = unit, busy
        self.max_connections, self.connections, self.latency_s = 1, 0, 0.0
        self.map, self.model, self.serial = None, model, serial
        self.functions: list[int] = []  # every function code received: the check must only read
        self.writes: list[tuple[int, int]] = []
        self.stopped = False  # the last session command was a stop
        self.restarted_by_current = 0  # charges started by a current written after a stop (a controller's mistake)
        self.resets_current = False  # like a charger that resets 0x3001 at once outside a charge (open, #465)
        self.limit = None  # 0.1 A: a lower limit of its own (e.g. set by the installer) it clamps 0x3001 to
        self.resets_power = False  # like a charger that resets 0x3002 at once outside a charge (open, #478)
        self.regs = {0x1000: unit, 0x1001: 0x0110, 0x1002: 0, 0x1003: 0, 0x1004: 1, 0x1005: 0, 0x1006: 700,
                     0x1007: 700, 0x1008: 2301, 0x1009: 2302, 0x100A: 2303, 0x100B: 0, 0x100C: 0, 0x100D: 0,
                     0x100E: 0, 0x100F: 0, 0x1010: 0, 0x1011: 220, 0x1012: 42, 0x1013: 320, 0x1014: 60, 0x1015: 0,
                     0x1016: 0, 0x1017: 12345, 0x1018: 0, 0x1019: 0, 0x101A: 0, 0x101B: 0, 0x101C: 0x1234,
                     0x101D: 0x5678, 0x3000: 1, 0x3001: 320, 0x3002: 220, 0x3003: 0xFFFF, 0x3004: 0xFFFF, 0x3005: 60,
                     0x3006: 60}
        if not single_phase:
            self.regs.update({0x3007: 0, 0x3008: 0, 0x3009: 0, 0x300A: 1, 0x300B: 12})
        if charging:
            self.regs.update({0x1003: 3, 0x1005: 1, 0x100B: 160, 0x100C: 160, 0x100D: 160, 0x100E: 110})
        self._write_string(0x101E, model, 4)
        self._write_string(0x1022, serial, 16)

    def handle(self, pdu: bytes) -> bytes:
        self.functions.append(pdu[0])
        if pdu[0] in (3, 4) and self.busy:
            return bytes([pdu[0] | 0x80, SERVER_DEVICE_BUSY])
        if pdu[0] == 3:
            address, count = struct.unpack(">HH", pdu[1:5])
            if not 1 <= count <= 125 or any(a not in self.regs for a in range(address, address + count)):
                return bytes([3 | 0x80, ILLEGAL_ADDRESS])
            return struct.pack(">BB", 3, count * 2) + struct.pack(f">{count}H", *(self.regs[a] for a in range(address, address + count)))
        if pdu[0] == 16:
            address, count = struct.unpack(">HH", pdu[1:5])
            values = struct.unpack(f">{count}H", pdu[6:6 + 2 * count]) if count else ()
            if not 1 <= count <= 123 or len(values) != count \
                    or any(not 0x3000 <= a <= 0x300B or a not in self.regs for a in range(address, address + count)):
                return bytes([16 | 0x80, ILLEGAL_ADDRESS])
            for offset, value in enumerate(values):
                self.regs[address + offset] = value
                self.writes.append((address + offset, value))
            if self.resets_power and address <= 0x3002 < address + count and self.regs[0x1003] not in (3, 9):
                self.regs[0x3002] = self.regs[0x1011]
            if self.limit is not None and address <= 0x3001 < address + count:
                self.regs[0x3001] = min(self.regs[0x3001], self.limit)
            if address <= 0x3001 < address + count and self.resets_current and self.regs[0x1003] != 3:
                self.regs[0x3001] = self.regs[0x1013]  # back to its highest current
            elif address <= 0x3002 and 0x3001 < address + count:
                if self.regs[0x1003] == 4 and self.stopped:  # a setpoint after a stop starts it again
                    self.restarted_by_current += 1
                    self._session(True)
                elif self.regs[0x1003] == 3:
                    self._session(True)  # the new current
            if 0x3000 in range(address, address + count):
                locked = self.regs[0x3000] == 2
                self.regs[0x1003] = 8 if locked else (0 if self.regs[0x1003] == 8 else self.regs[0x1003])
            return pdu[:5]
        if pdu[0] == 6:
            address, value = struct.unpack(">HH", pdu[1:5])
            if address != 0x4001 or value not in (0, 1, 2):
                return bytes([6 | 0x80, ILLEGAL_ADDRESS])
            self.writes.append((address, value))
            if value == 1 and self.regs[0x3000] != 2 and self.regs[0x1003] in (1, 4, 5):
                self.stopped = False
                self._session(True)
            elif value == 2 and self.regs[0x1003] == 3:
                self.stopped = True
                self._session(False)
            return pdu[:5]
        return bytes([pdu[0] | 0x80, ILLEGAL_FUNCTION])

    def plug(self) -> None:
        """A car is plugged in and waits for the start command (work mode "controlled")."""
        self.regs.update({0x1003: 1, 0x1005: 1})

    def _session(self, charging: bool) -> None:
        """A charge at the current of 0x3001; with automatic switching (0x300A) on one phase below 4.2 kW of power
        setpoint (0x3002), on three from there (#478)."""
        amps = self.regs[0x3001] if charging else 0
        phases = 1 if self.regs.get(0x300A) == 1 and self.regs[0x3002] < 42 else 3
        self.regs.update({0x1003: 3 if charging else 4, 0x100B: amps, 0x100C: amps if phases == 3 else 0,
                          0x100D: amps if phases == 3 else 0,
                          0x100E: round(amps * phases * 230 / 1000) if charging else 0})


class SimulatedWeidmueller(SimulatedInverter):
    """Weidmüller AC SMART VALUE (wallbox/weidmueller.py, #523): holding registers, unit 255, values of 4 bytes with
    the low word first. `charging`: a car charges at 16 A on three phases. Refuses every write unless `settable`, which
    takes the settings the owner changes on request (#671): the current limit of the user (702, read back), the
    phases (317, and 318 only while 317 is three phases) and a restart (920, counted in `restarts`). Keeps every function code in `functions`; like the real wallbox it takes
    only one connection at a time."""

    SETTABLE = (317, 318, 702, 920)

    def __init__(self, *, unit: int = 255, charging: bool = False, firmware: str = "01.05.00",
                 settable: bool = False) -> None:
        self.unit, self.settable, self.restarts = unit, settable, 0
        self.ignores_pause = False  # True: the car goes on drawing 16 A after a pause, as if 702 had no effect
        self.writes: list[tuple[int, int, int]] = []  # (address, value, current offered to the car then)
        self.max_connections, self.connections, self.latency_s, self.fault_rate = 1, 0, 0.0, 0.0
        self.map, self.model, self.serial, self.read_only = None, "AC SMART VALUE", "", True
        self.strict_function = False
        self.functions: list[int] = []
        # only the addresses Weidmüller's document lists: a block across a gap (312–316, 433, 703) is refused, as
        # an embedded Modbus server may do
        self.regs = dict.fromkeys([*range(300, 312), *range(317, 324), *range(400, 433), 434, *range(457, 461),
                                   700, 701, 702, *range(704, 708), *range(846, 852), 995, 11000, 11001,
                                   *range(11050, 11056)], 0)
        self._write_string(846, firmware, 6)
        self.regs.update({301: ord("A"), 302: 0, 307: 1, 319: 1, 700: 16, 701: 16, 702: 16, 704: 1, 11054: 0})
        for i, address in enumerate((400, 402, 404)):
            self._u32(address, 230_000 + i * 1000)  # mV
        if charging:
            self.regs.update({300: 16, 301: ord("C"), 302: 11, 303: 1, 304: 1})
            for address in (406, 408, 410):
                self._u32(address, 16_000)  # mA
            self._u32(418, 11_040_000)  # mW
            self._u32(430, 2_500_000)  # mWh of this charge (#715)
            self._u32(305, 1_800)  # s

    def _u32(self, address: int, value: int) -> None:
        self.regs[address], self.regs[address + 1] = value & 0xFFFF, value >> 16

    def _write_string(self, address: int, text: str, length: int) -> None:
        """Two characters per register, the first in the low byte, as the real wallbox (#703)."""
        data = text.encode("ascii")[: length * 2].ljust(length * 2, b"\0")
        for i in range(length):
            self.regs[address + i] = data[2 * i] | (data[2 * i + 1] << 8)

    def handle(self, pdu: bytes) -> bytes:
        self.functions.append(pdu[0])
        if self.settable and pdu[0] in (6, 16):
            return self._set(pdu)
        if pdu[0] != 3:
            return bytes([pdu[0] | 0x80, ILLEGAL_FUNCTION])
        return super().handle(pdu)

    def _set(self, pdu: bytes) -> bytes:
        address = struct.unpack(">H", pdu[1:3])[0]
        if pdu[0] == 6:
            words = [struct.unpack(">H", pdu[3:5])[0]]
        else:
            count = struct.unpack(">H", pdu[3:5])[0]
            words = list(struct.unpack(f">{count}H", pdu[6:6 + count * 2]))
        if len(words) != 1 or address not in self.SETTABLE:
            return bytes([pdu[0] | 0x80, ILLEGAL_ADDRESS])
        if address == 920:
            self.restarts += words[0] == 1
        elif address == 318 and words[0] == 1 and self.regs[317] == 0:  # three phases only while 317 allows it
            return bytes([pdu[0] | 0x80, ILLEGAL_VALUE])
        else:
            self.regs[address] = words[0]
            self.writes.append((address, words[0], self.regs[300]))  # with the current offered at that moment
            if address == 702 and self.regs[302] in (11, 12):  # charging: 0 A pauses at once, another current goes on
                amps = 16 if self.ignores_pause else min(words[0], self.regs[700])
                self.regs[300] = min(words[0], self.regs[700])
                self.regs[302] = 12 if words[0] == 0 else 11  # reports the pause at once (EVSE paused)
                for current in (406, 408, 410):
                    self._u32(current, amps * 1000)  # mA
                self._u32(418, amps * 3 * 230 * 1000)  # mW
        return pdu[:5]


class SimulatedGoe:
    """go-e Charger over its local HTTP API (wallbox/goe.py, #597), keys and units as OpenAmpere assumes them (not yet
    confirmed on a device). `api`: 2 answers GET /api/status (with `filter`) and /status, 1 only /status like hardware
    V2 or a charger whose HTTP API v2 is switched off. `charging`: a car charges at 16 A on three phases. Every request
    is kept in `requests` as (method, path): the live view must only ask for the status. Everything else gets 404, so
    a write (/api/set, /mqtt) is never taken."""

    def __init__(self, *, api: int = 2, charging: bool = False, firmware: str = "56.9") -> None:
        self.api, self.charging, self.firmware = api, charging, firmware
        self.requests: list[tuple[str, str]] = []

    def v2(self) -> dict:
        """Voltages in V, currents in A, powers in W, the energy of the charge in Wh."""
        on = self.charging
        amps, power = (16.0, 11040.0) if on else (0.0, 0.0)
        return {"car": 2 if on else 1, "amp": 16, "ama": 16, "alw": True, "fwv": self.firmware,
                "nrg": [230, 231, 232, 0, amps, amps, amps, power / 3, power / 3, power / 3, 0, power, 99, 99, 99, 0],
                "wh": 2500.0 if on else 0.0, "eto": 1234567,
                "cdi": {"type": 1, "value": 1_800_000} if on else {"type": 0}, "err": 0, "sse": "123456"}

    def v1(self) -> dict:
        """Values as strings or whole numbers: currents in 0.1 A, phase powers in 0.1 kW, the total in 0.01 kW, the
        energy of the charge in 10 Ws."""
        on = self.charging
        return {"version": "B", "car": "2" if on else "1", "amp": "16", "fwv": f"0{self.firmware}",
                "nrg": [230, 231, 232, 0, *([160] * 3 if on else [0] * 3), *([37] * 3 if on else [0] * 3), 0,
                        1104 if on else 0, 99, 99, 99, 0],
                "dws": "900000" if on else "0", "eto": "12345", "sse": "123456"}

    def answer(self, path: str) -> dict | None:
        route, _, query = path.partition("?")
        if route == "/status":
            return self.v1()
        if route == "/api/status" and self.api == 2:
            values = self.v2()
            keys = next((v.split(",") for k, _, v in (p.partition("=") for p in query.split("&")) if k == "filter"),
                        None)
            return {k: v for k, v in values.items() if keys is None or k in keys}
        return None

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            method, path = head.decode("latin-1").split("\r\n")[0].split(" ")[:2]
            self.requests.append((method, path))
            answer = self.answer(path) if method == "GET" else None
            if answer is None:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            data = json.dumps(answer).encode()
            writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
                         "Connection: close\r\n\r\n".encode() + data)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, ValueError):
            pass
        finally:
            try:
                await writer.drain()
            except ConnectionError:
                pass
            writer.close()


class SimulatedTuyaCharger:
    """The portable dé wallbox over Tuya LAN 3.5 (wallbox/de_tuya.py): data points like an owner's status reads,
    the session key exchange of tuya.py, and only one connection at a time like the real device. `plugged`: a car is
    connected; it charges after a start (140) with the current of 150 on all `phases`. `stopped_shows`: the state
    after a stop (140 false); not known from a device yet, the real one may show STOP as for a full car (#454)."""

    STATES = {"idle": "SLEEP", "plugged": "IDLEINS", "charging": "WORKING", "finished": "STOP"}

    def __init__(self, local_key: str = "0123456789abcdef", *, plugged: bool = False, phases: int = 3,
                 steps: tuple[int, ...] = (6, 8, 10, 13, 16), stopped_shows: str = "IDLEINS") -> None:
        self.local_key = local_key.encode()
        self.plugged, self.phases, self.steps = plugged, phases, steps
        self.charging, self.full = False, False
        self.stopped, self.stopped_shows = False, stopped_shows  # stopped by 140 false since the car last charged
        self.current_a, self.max_current_a = 16, 16
        self.session_wh, self.session_s, self.lifetime_wh = 0.0, 0.0, 350_000.0
        self.busy = False  # a connection is open: the next one is closed right away
        self.writes: list[dict] = []  # every data point written, for tests
        self.connections = 0

    def dps(self) -> dict[str, object]:
        charging = self.charging and self.plugged and not self.full
        self.stopped = self.stopped and self.plugged  # unplugged: the next car starts afresh
        amps = self.current_a if charging else 0
        phase = [[2300, amps * 10, round(amps * 230 / 100)] if i < self.phases else [0, 0, 0] for i in range(3)]
        state = ("charging" if charging else "finished" if self.full and self.plugged
                 else "plugged" if self.plugged else "idle")
        metrics = {"L1": phase[0], "L2": phase[1], "L3": phase[2], "t": 220,
                   "p": round(amps * 230 * self.phases / 100), "d": int(self.session_s * 10),
                   "e": int(self.session_wh / 100)}
        info = {"r": "Type B, AC 30mA + DC 6mA", "fv": "1.0.0", "cp": "6.6" if charging else "9.0" if self.plugged
                else "12.6", "t": "230", "e": str(int(self.lifetime_wh / 100))}
        return {"101": 300 if charging else 101, "102": json.dumps(metrics, separators=(",", ":")),
                "106": json.dumps(info, separators=(",", ":")), "107": json.dumps(list(self.steps)),
                "109": self.stopped_shows if state == "plugged" and self.stopped else self.STATES[state], "150": self.current_a, "152": self.max_current_a, "155": False,
                "156": False, "157": 1, "188": False, "189": 150}

    def apply(self, values: dict) -> dict:
        self.writes.append(dict(values))
        changed = {}
        if "150" in values and isinstance(values["150"], int) and 6 <= values["150"] <= self.max_current_a:
            self.current_a = changed["150"] = values["150"]
        if "140" in values:
            self.charging = bool(values["140"]) and self.plugged
            self.stopped = self.plugged and not values["140"]
            if self.charging:
                self.session_wh, self.session_s = 0.0, 0.0
        return changed

    def tick(self, seconds: float) -> None:
        if self.charging and self.plugged and not self.full:
            self.session_s += seconds
            watts = self.current_a * 230 * self.phases
            self.session_wh += watts * seconds / 3600
            self.lifetime_wh += watts * seconds / 3600

    async def serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.busy:
            writer.close()
            return
        self.busy, self.connections = True, self.connections + 1
        key, sequence, own, client = self.local_key, 0, b"", b""

        def send(command: int, payload: bytes) -> None:
            nonlocal sequence
            sequence += 1
            writer.write(tuya.pack(key, sequence, command, struct.pack(">I", 0) + payload))

        try:
            while True:
                _, command, payload = tuya.unpack(key, await tuya.read_frame(reader))
                if command == tuya.KEY_START:
                    own = random.randbytes(16)
                    send(tuya.KEY_ANSWER, own + hmac.new(self.local_key, payload, hashlib.sha256).digest())
                    client = payload
                elif command == tuya.KEY_FINISH:
                    if payload != hmac.new(self.local_key, own, hashlib.sha256).digest():
                        return
                    key = tuya.session_key(self.local_key, client, own)
                elif command == tuya.QUERY:
                    send(tuya.QUERY, json.dumps({"protocol": 4, "t": int(time.time()), "data": {"dps": self.dps()}}).encode())
                elif command == tuya.CONTROL:
                    body = json.loads(payload[len(tuya.VERSION_HEADER):])
                    changed = self.apply(body.get("data", {}).get("dps", {}))
                    send(tuya.CONTROL, b"")
                    if changed:
                        report = {"protocol": 4, "t": int(time.time()), "data": {"dps": changed}}
                        send(tuya.STATUS, tuya.VERSION_HEADER + json.dumps(report).encode())
                elif command == tuya.HEARTBEAT:
                    send(tuya.HEARTBEAT, b"")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, tuya.TuyaError, ValueError):
            pass
        finally:
            self.busy = False
            writer.close()


async def run(host: str, port: int, speed: float, sim: SimulatedInverter, tick_s: float = 1.0) -> None:
    server = await asyncio.start_server(sim.serve_client, host, port)
    log.info("simulating %s (%s, unit %s) on %s:%d, speed x%g", sim.model, sim.map.name if sim.map else type(sim).__name__,
             sim.unit, host, port, speed)
    sim_time = time.time()
    async with server:
        while True:
            await asyncio.sleep(tick_s)
            sim_time += tick_s * speed
            sim.energy.step(datetime.fromtimestamp(sim_time), tick_s * speed)
            sim.update_registers()


def main() -> None:
    parser = argparse.ArgumentParser(description="FoxESS H3 Modbus TCP simulator")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5020)
    parser.add_argument("--vendor", choices=["foxess", "saj", "solarmax", "mtec", "senec", "enphase", "rct", "mypv",
                                             "foxess-charger", "weidmueller", "de-tuya", "goe"],
                        default="foxess",
                        help="device family to emulate (mypv = my-PV heating rod, foxess-charger = FoxESS wallbox, "
                             "weidmueller = Weidmüller AC SMART wallbox, unit 255, "
                             "de-tuya = portable dé wallbox over Tuya LAN 3.5, port 6668 like the device, "
                             "goe = go-e Charger over its local HTTP API)")
    parser.add_argument("--local-key", default="0123456789abcdef", help="de-tuya: the 16-character local key")
    parser.add_argument("--plugged", action="store_true", help="de-tuya: a car is connected; foxess-charger, weidmueller, goe: a car charges at 16 A")
    parser.add_argument("--goe-api", type=int, choices=[1, 2], default=2,
                        help="goe: 2 answers /api/status and /status, 1 only /status (hardware V2, API v2 off)")
    parser.add_argument("--map", choices=["new", "legacy"], default="new", help="FoxESS register map to emulate")
    parser.add_argument("--unit", type=int, default=None,
                        help="Modbus unit id (default: FoxESS 247, SAJ and Solarmax 1)")
    parser.add_argument("--rtu", action="store_true", help="mtec: RTU frames over TCP (like port 5743)")
    parser.add_argument("--token", default="sim-token", help="enphase: the access token the gateway takes")
    parser.add_argument("--connectivity", choices=["unlocked", "rejected", "zeros", "silent"], default="unlocked",
                        help='solarmax: the registers of "Connectivity+" (energy counters) filled, refused, zero or '
                             "not answered")
    parser.add_argument("--model", default=None, help="model string at register 30000")
    parser.add_argument("--serial", default="SIM0000000000001")
    parser.add_argument("--speed", type=float, default=1.0, help="simulated seconds per real second")
    parser.add_argument("--strict-function", action="store_true",
                        help="only answer measurements on the map's native function code")
    parser.add_argument("--max-connections", type=int, default=2)
    parser.add_argument("--fault-rate", type=float, default=0.0,
                        help="share of reads answered with 'gateway target failed' (simulates a flaky proxy)")
    parser.add_argument("--latency", type=float, default=0.0, help="extra seconds per answer")
    parser.add_argument("--read-only", action="store_true", help="reject writes like a read-only proxy")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    sim: SimulatedInverter | None = None
    if args.vendor in ("senec", "enphase", "rct", "mypv", "foxess-charger", "weidmueller", "de-tuya", "goe"):
        pass
    elif args.vendor == "mtec":
        sim = MtecSimulatedInverter(unit=args.unit or 252, rtu=args.rtu, max_connections=args.max_connections,
                                    fault_rate=args.fault_rate, latency_s=args.latency)
    elif args.vendor == "solarmax":
        sim = SolarmaxSimulatedInverter(unit=args.unit or 1, max_connections=args.max_connections,
                                        fault_rate=args.fault_rate, latency_s=args.latency,
                                        connectivity=args.connectivity)
    elif args.vendor == "saj":
        sim = SajSimulatedInverter(unit=args.unit or 1, max_connections=args.max_connections,
                                   fault_rate=args.fault_rate, latency_s=args.latency, read_only=args.read_only)
    else:
        register_map = H3_NEW if args.map == "new" else H3_LEGACY
        model = args.model or ("H3-10.0-Smart" if args.map == "new" else " H3-10.0-E")
        sim = SimulatedInverter(register_map, model, args.serial, strict_function=args.strict_function,
                                max_connections=args.max_connections, fault_rate=args.fault_rate,
                                latency_s=args.latency, read_only=args.read_only, unit=args.unit or 247)
    if args.vendor == "foxess-charger":
        async def run_charger() -> None:
            charger = SimulatedFoxCharger(unit=args.unit or 1, charging=args.plugged)
            server = await asyncio.start_server(charger.serve_client, args.host, args.port)
            log.info("simulating a FoxESS AC EV Charger (read-only) on %s:%d", args.host, args.port)
            async with server:
                await server.serve_forever()
        try:
            asyncio.run(run_charger())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "senec":
        async def run_senec() -> None:
            senec = SimulatedSenec()
            server = await asyncio.start_server(senec.serve_client, args.host, args.port)
            log.info("simulating a Senec.Home V3 (lala.cgi over HTTP) on %s:%d, speed x%g", args.host, args.port,
                     args.speed)
            sim_time = time.time()
            async with server:
                while True:
                    await asyncio.sleep(1.0)
                    sim_time += args.speed
                    senec.energy.step(datetime.fromtimestamp(sim_time), args.speed)
        try:
            asyncio.run(run_senec())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "rct":
        async def run_rct() -> None:
            rct = SimulatedRct(serial=args.serial)
            server = await asyncio.start_server(rct.serve_client, args.host, args.port)
            log.info("simulating an RCT Power Storage DC (RCT protocol) on %s:%d, speed x%g", args.host, args.port,
                     args.speed)
            sim_time = time.time()
            async with server:
                while True:
                    await asyncio.sleep(1.0)
                    sim_time += args.speed
                    rct.energy.step(datetime.fromtimestamp(sim_time), args.speed)
        try:
            asyncio.run(run_rct())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "enphase":
        async def run_enphase() -> None:
            gateway = SimulatedEnphase(token=args.token)
            server = await asyncio.start_server(gateway.serve_client, args.host, args.port, ssl=self_signed_tls())
            log.info("simulating an Enphase IQ Gateway (HTTPS, token %r) on %s:%d", args.token, args.host, args.port)
            sim_time = time.time()
            async with server:
                while True:
                    await asyncio.sleep(1.0)
                    sim_time += args.speed
                    gateway.energy.step(datetime.fromtimestamp(sim_time), args.speed)
        try:
            asyncio.run(run_enphase())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "weidmueller":
        async def run_weidmueller() -> None:
            wallbox = SimulatedWeidmueller(unit=args.unit or 255, charging=args.plugged)
            server = await asyncio.start_server(wallbox.serve_client, args.host, args.port)
            log.info("simulating a Weidmüller AC SMART (read-only) on %s:%d", args.host, args.port)
            async with server:
                await server.serve_forever()
        try:
            asyncio.run(run_weidmueller())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "goe":
        async def run_goe() -> None:
            charger = SimulatedGoe(api=args.goe_api, charging=args.plugged)
            server = await asyncio.start_server(charger.serve_client, args.host, args.port)
            log.info("simulating a go-e Charger (HTTP API v%d, read-only) on %s:%d", args.goe_api, args.host, args.port)
            async with server:
                await server.serve_forever()
        try:
            asyncio.run(run_goe())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "de-tuya":
        async def run_tuya() -> None:
            charger = SimulatedTuyaCharger(args.local_key, plugged=args.plugged)
            server = await asyncio.start_server(charger.serve_client, args.host, args.port)
            log.info("simulating a portable dé wallbox (Tuya 3.5) on %s:%d", args.host, args.port)
            async with server:
                while True:
                    await asyncio.sleep(1)
                    charger.tick(args.speed)
        try:
            asyncio.run(run_tuya())
        except KeyboardInterrupt:
            pass
        return
    if args.vendor == "mypv":
        async def run_rod() -> None:
            rod = SimulatedHeatingRod(unit=args.unit or 1)
            server = await asyncio.start_server(rod.serve_client, args.host, args.port)
            log.info("simulating my-PV heating rod on %s:%d", args.host, args.port)
            async with server:
                while True:
                    await asyncio.sleep(1)
                    rod.tick(args.speed)
        try:
            asyncio.run(run_rod())
        except KeyboardInterrupt:
            pass
        return
    try:
        asyncio.run(run(args.host, args.port, args.speed, sim))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
