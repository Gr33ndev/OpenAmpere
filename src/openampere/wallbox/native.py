# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Wallboxes OpenAmpere reads and controls itself, without evcc (#318): the portable dé wallbox over Tuya, the
FoxESS AC EV Charger over Modbus TCP, shown (#439), simulated (#440) and, once its owner agrees, controlled (#465), the
Weidmüller AC SMART over Modbus TCP, only shown (#523; its stored current limit and a restart on request, #671), and the go-e Charger over its local HTTP API, only shown (#597).

- Every model is a class in MODELS with the same face: key, label, protocol ("tuya", "modbus" or "http"), the modes
  it offers, read_only, and interpret() that turns what the wallbox answered into a base.Reading. reader() gives what a
  wallbox is read with (tuya.TuyaDevice, modbus.ModbusWallbox with one short connection per read, closed afterwards,
  or goe.GoeHttp, which only sends GET requests for the status); all read with status() and fail with an error that
  has a German message. Only a model that is not
  read_only, or is `controllable`, has set_current() and start(); only the Tuya connection (device()) and a
  ModbusWallbox made with the model's `writable` registers in _write() can write. A stored setting of the wallbox
  itself (the work mode #464, the current limit and a restart #671) is written once on the owner's request, each
  with a ModbusWallbox that may write only that one register.
- A `controllable` model (the FoxESS charger, #465) is read only and simulated until the owner switches on real
  control for that wallbox (NativeWallbox.control): read_only(), simulated() and real() say what a wallbox is now.
  Real control of the charger: only in its work mode "controlled"; before the first write after a (re)connection the
  model's `prepare` values (command validity, fallback current); the current written again every `heartbeat_s` while
  the car charges, never after a stop (the charger would start again), silently unless it fails. When OpenAmpere lets
  go (mode "manual", control switched off, wallbox removed, OpenAmpere shut down) the current goes back first and a
  charge OpenAmpere started is stopped after it. If OpenAmpere fails, the charger charges on with its fallback
  current: the owner agrees to this in the app before control is switched on (#318).
- A read-only model is never written to; its power is shown and counted in the house load like any wallbox. Without
  `simulated` it offers only the mode "manual" (the other modes are refused when saved or chosen).
- A read-only model with `simulated` (the FoxESS charger, #440) offers all modes, but its control is only a simulation,
  whatever the master switch and the test mode say: step() decides as for a wallbox OpenAmpere controls, with the
  charger's own limits and its 1/3-phase switching, and writes what it would have set into the control log, marked as
  a simulation: every planned start and stop, changes of the current at most every SIM_LOG_EVERY_S as one summary
  (the current now and the range since the last entry), so they never bury real changes. The plan (Plan: on or off, current, phases, timers) is kept in memory and is the starting point of the
  next check, not the charger's values; it is taken over from the charger once a car is plugged in and dropped with
  the mode "manual". Letting go of a charge the simulation started is logged as the explicit stop real control would
  send (#318). The plan never counts as load: the charger charges by itself as it is set (consumers.py).

- Several wallboxes are fine (at most MAX_WALLBOXES). They share the place "wallbox" in the order of the solar surplus
  (consumers.py), in the order of their list, next to an evcc wallbox if there is one.
- A portable wallbox is unplugged for days. It is read in the background, so a wallbox that does not answer never
  holds up the surplus control; after a failure it is asked again after 15 s, 30 s, … up to every 5 minutes. It is
  shown as "not reachable since …" without its old values, logged once when it goes and once when it comes back,
  and controlled again as soon as it answers. With its device ID it is searched in the home network when its
  address may have changed.
- Modes: "manual" (only shown, OpenAmpere never writes), "off", "pv" (solar surplus only), "minpv" (minimum current
  plus surplus), "now" (full current). The current is set in the steps the wallbox offers (data point 107), up to the
  owner's limit and, per mode, the current the owner chose for it (#402). Without a car nothing is written: the mode
  applies once one is plugged in. Many wallboxes start charging on their own when a car is plugged in; in "pv" mode
  without surplus such a charge is stopped at once. A solar charge OpenAmpere started goes on with the lowest step
  through clouds, the rest from the battery or the grid, and stops only after the waiting time the owner chose (#402).
- Writing follows the rules of every control: the master switch and the test mode, the limits of the wallbox and of
  the owner, the value read back, every change in the control log. The wallbox has no watchdog: if OpenAmpere stops,
  it keeps charging with the last current. The owner's current is kept in the meta "wallbox_owned" before the first
  write and put back when OpenAmpere lets go (mode "manual", master switch off, wallbox removed or switched off);
  a charge OpenAmpere started is then also stopped, except when the owner chose "manual" (they take over).
- The local key is stored encrypted with secret.key. A backup restored on another server (or a lost secret.key) leaves
  a key that cannot be read (#391): the wallbox stays in the list with its settings, is neither read nor controlled,
  and the app asks for the key again. Saving it with a new key makes it work again under the same id.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import secrets
import time
from collections.abc import Collection
from dataclasses import asdict, dataclass, field, replace

from .. import ha_app, tuya
from ..outbound import in_home_network
from ..probe import host_addresses
from ..runtime import Runtime
from .base import NotPrepared, ReadBackFailed, Reading, WallboxUnreachable, WriteRefused
from .de_tuya import DeTuyaCharger
from .foxess import FoxEssChargerLive
from .goe import GoeChargerLive, GoeHttp
from .modbus import ModbusWallbox
from .weidmueller import WeidmuellerAcSmartLive

log = logging.getLogger(__name__)

MODELS = {m.key: m for m in (DeTuyaCharger, FoxEssChargerLive, WeidmuellerAcSmartLive, GoeChargerLive)}
UNREACHABLE = (tuya.TuyaError, WallboxUnreachable)  # both carry a German .message for the owner

MAX_WALLBOXES = 4
MODES = ("manual", "off", "pv", "minpv", "now")
CONTROLLED = ("off", "pv", "minpv", "now")
CHARGING = ("pv", "minpv", "now")  # modes with their own highest current
POLL_S = 10.0
PHASE_PAUSE_S = 10.0  # after pausing a charge, before the phases switch: the car has stopped drawing current (#671)
PHASE_SETTLE_S = 15.0  # after the phases are written, before a car may charge again: an owner saw 3 to 5 s (#769)
PHASE_PAUSE_META = "wallbox_phase_pause"  # wallbox id -> {"limit", "at"}: the owner's current while a pause runs
PHASE_PAUSE_KEEP_S = 3600.0  # a pause not resumed by then is the owner's to end: a later 0 A may be their own
PAUSED_MAX_A = 1.0  # more current than this on a phase after the pause: the car still charges
FRESH_S = 35.0  # older values are not used to decide anything
RETRY_S, RETRY_MAX_S = 15.0, 300.0
SEARCH_AFTER_S, SEARCH_EVERY_S = 120.0, 900.0  # look for a new address of a wallbox that went away
VOLTAGE = 230.0
MARGIN_W = 200.0  # surplus needed above the lowest step before charging starts
CONFIRM_TICKS = 2  # surplus must be there this many checks in a row before charging starts (clouds!)
STOP_AFTER_MIN = 10  # default: a solar charge goes on this long without enough surplus before it stops
MIN_ON_S = MIN_OFF_S = 300.0  # the car's contactor should not switch every minute
RAISE_EVERY_S = 30.0  # the current goes up at most this often, down right away
SIM_LOG_EVERY_S = 300.0  # simulation: current changes go into the control log at most this often, collected
PHASE_SWITCH_MIN = 5  # simulation: shortest time between two phase switches when the charger does not tell its own
START_AGAIN_S = 300.0  # a car that does not start (full, or waiting for its own timer) is asked again after this
STOP_SLACK_S = 60.0  # a read just after a stop may still show the car charging (the state follows with a later read)
LIMIT_AGAIN_S = 900.0  # a lower current a charger kept (e.g. while dimmed) is asked again after this (#465)
PREPARE_AGAIN_S = 900.0  # a wallbox that did not take the fallback current is tried again after this (#465)
LIFT_TRIES = 4  # a one-phase cap that does not go back is tried this often on letting go, 15 minutes apart (#478)
GIVE_UP_S = 24 * 3600.0  # a removed wallbox that stays unreachable is given up after a day
ONE_PHASE_W = 4100.0  # OpenAmpere's one-phase cap (foxess.ONE_PHASE): never taken as the owner's power (#478)
OWNED = "wallbox_owned"  # meta: id -> {"current_a": owner's current, "started": bool, "wallbox": sealed config}
STOPPED = "wallbox_stopped"  # meta: id -> time of OpenAmpere's stop, kept after letting go of the wallbox (#456)
RELOCATED = "wallbox_relocated"  # meta: the last new address found by the search, for the notification
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")
DEVICE_ID = re.compile(r"[A-Za-z0-9]{10,40}")


@dataclass
class NativeWallbox:
    name: str
    model: str = "de_tuya"
    host: str = ""
    device_id: str = ""  # optional: lets OpenAmpere find the wallbox again after its address changed
    local_key: str = ""
    max_current_a: int = 16  # the owner's limit, e.g. for the socket it is plugged into
    mode: str = "manual"
    mode_current_a: dict = field(default_factory=dict)  # highest current per charging mode, missing: max_current_a
    stop_after_min: int = STOP_AFTER_MIN  # solar mode: minutes without enough surplus before a charge stops
    enabled: bool = True
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    port: int | None = None  # Modbus models only (None for Tuya): missing means the model's usual port
    unit: int | None = None  # Modbus models only: the unit id
    control: bool = False  # a controllable model: the owner switched on real control (#465)


def real(wb: NativeWallbox) -> bool:
    """A controllable model the owner lets OpenAmpere control (#465)."""
    return bool(getattr(MODELS[wb.model], "controllable", False) and wb.control)


def read_only(wb: NativeWallbox) -> bool:
    return MODELS[wb.model].read_only and not real(wb)


def simulated(wb: NativeWallbox) -> bool:
    return MODELS[wb.model].simulated and not real(wb)


def needs_key(wb: NativeWallbox) -> bool:
    """A Tuya wallbox talks encrypted with its local key; a Modbus one needs none."""
    return MODELS[wb.model].protocol == "tuya"


def key_missing(wb: NativeWallbox) -> bool:
    """Its stored key could not be read (#391): neither read nor controlled until it is entered again."""
    return needs_key(wb) and not wb.local_key


def _connection(wb: NativeWallbox) -> tuple:
    """What a wallbox is reached with: a change means another device, or the same one at another address."""
    return wb.host, wb.local_key, wb.port, wb.unit


@dataclass
class Plan:
    """What the simulated control of a read-only wallbox would have set (#440), kept between the checks instead of the
    charger's own values, which it does not change. Nothing of it is written anywhere but the control log."""
    synced: bool = False  # taken over from the charger (charging or not) once a car is plugged in
    on: bool = False
    started: bool = False  # the simulation started this charge, not the charger by itself
    current_a: int | None = None
    phases: int | None = None
    since: float = float("-inf")  # last planned start or stop
    current_at: float = float("-inf")  # last planned change of the current
    phases_at: float = float("-inf")  # last planned start or switch of the phases
    want_on: int = 0
    short_since: float | None = None
    logged_at: float = float("-inf")  # last entry in the control log: start, stop or the summary of current changes
    pending: dict | None = None  # current changes not logged yet: lowest and highest current, the last reason
    state: str = "unknown"  # for the app: charging, waiting, no_surplus, above_limit, off, finished, no_car, unknown

    def reading(self, real: Reading) -> Reading:
        """The charger as it would be under the planned control: charging as planned, with the planned current."""
        return replace(real, charging=self.on, set_current_a=self.current_a,
                       active_phases=(self.phases or 0) if self.on else 0)

    def power_w(self) -> float:
        return float(self.current_a * self.phases * VOLTAGE) if self.on and self.current_a and self.phases else 0.0


@dataclass
class Live:
    reading: Reading | None = None
    updated: float = 0.0
    online: bool | None = None  # None: not asked yet
    offline_since: float = 0.0
    error: str | None = None
    failures: int = 0
    retry_at: float = 0.0
    last_search: float = 0.0
    since: float = float("-inf")  # last start or stop
    current_at: float = float("-inf")  # last change of the current
    start_sent: float = float("-inf")
    stop_sent: float = float("-inf")
    planned: dict = field(default_factory=dict)  # test mode: what would have been written, logged once
    plan: Plan = field(default_factory=Plan)  # a simulated control (#440)
    setpoint: int | None = None  # a wallbox that does not report its current: the one OpenAmpere wrote (#465)
    prepared: bool = False  # the model's `prepare` values written since it answers (#465)
    unprepared_at: float = float("-inf")  # they did not read back: not controlled for PREPARE_AGAIN_S
    verify: bool = False  # the current was written outside a charge: written and checked again once the car charges
    limit_a: int | None = None  # a lower current the charger kept while charging: its highest one for a while
    phases_set: int | None = None  # the phases OpenAmpere set through the power setpoint (#478)
    phases_at: float = float("-inf")  # when it set them
    restore_at: float = float("-inf")  # last try to put the owner's power back after switching was turned off
    limit_at: float = float("-inf")
    want_on: int = 0
    short_since: float | None = None  # solar charging: first check without enough surplus
    # the wallbox's lowest step, the highest current and where it comes from ("app", "mode", "wallbox") while no step
    # fits it: not charged (#481). Set by step() on every check that gets that far, cleared on all others
    above_limit: tuple[int, int, str] | None = None
    task: asyncio.Task | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def validate(raw: list, keyless: Collection[str] = ()) -> list[NativeWallbox]:
    """keyless: ids of stored wallboxes whose key could not be read; they may stay without one."""
    if not isinstance(raw, list) or len(raw) > MAX_WALLBOXES:
        raise ValueError(f"Höchstens {MAX_WALLBOXES} Wallboxen.")
    wallboxes, ids = [], set()
    for item in raw:
        try:
            wb = NativeWallbox(**{k: v for k, v in item.items() if k in NativeWallbox.__dataclass_fields__})
            wb.name, wb.host, wb.device_id = str(wb.name).strip()[:40], str(wb.host).strip(), str(wb.device_id).strip()
            wb.local_key, wb.max_current_a, wb.enabled = str(wb.local_key or ""), int(wb.max_current_a), bool(wb.enabled)
            wb.id, wb.control = str(wb.id), bool(wb.control) and bool(getattr(MODELS.get(wb.model), "controllable", 0))
        except (TypeError, ValueError, AttributeError, OverflowError):  # OverflowError: Infinity in the JSON
            raise ValueError("Ungültige Angaben bei einer Wallbox.") from None
        if not wb.name:
            raise ValueError("Bitte jeder Wallbox einen Namen geben.")
        model = MODELS.get(wb.model)
        if model is None:
            raise ValueError(f"{wb.name}: Diese Wallbox kennt OpenAmpere noch nicht.")
        if not HOST.fullmatch(wb.host):
            raise ValueError(f"{wb.name}: Bitte die IP-Adresse der Wallbox im Heimnetz angeben.")
        if model.protocol == "modbus":
            try:  # missing or 0: the model's usual port and unit id
                wb.port, wb.unit = int(wb.port or model.port), int(wb.unit or model.unit)
            except (TypeError, ValueError, OverflowError):
                raise ValueError("Ungültige Angaben bei einer Wallbox.") from None
            if not 1 <= wb.port <= 65535 or not 1 <= wb.unit <= 255:
                raise ValueError(f"{wb.name}: Der Port muss zwischen 1 und 65535 liegen, die Geräteadresse "
                                 "zwischen 1 und 255.")
            wb.local_key, wb.device_id = "", ""  # neither is used: nothing stored that is not needed
        else:
            wb.port = wb.unit = None
            if model.protocol == "http":  # found by its address only, no key (#597)
                wb.local_key, wb.device_id = "", ""
        if wb.device_id and not DEVICE_ID.fullmatch(wb.device_id):
            raise ValueError(f"{wb.name}: Die Geräte-ID besteht aus 10 bis 40 Buchstaben und Ziffern.")
        if needs_key(wb) and len(wb.local_key.encode()) != 16 and not (not wb.local_key and wb.id in keyless):
            raise ValueError(f"{wb.name}: Der Local Key muss genau 16 Zeichen lang sein.")
        if not 6 <= wb.max_current_a <= 32:
            raise ValueError(f"{wb.name}: Der höchste Ladestrom muss zwischen 6 und 32 A liegen.")
        if wb.mode not in MODES:
            raise ValueError(f"{wb.name}: Unbekannter Lademodus.")
        if wb.mode not in model.modes:
            raise ValueError(f"{wb.name}: Diese Wallbox zeigt OpenAmpere nur an, steuern kann es sie nicht.")
        try:
            wb.stop_after_min = int(wb.stop_after_min)
            currents = {str(k): int(v) for k, v in dict(wb.mode_current_a or {}).items()}
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Ungültige Angaben bei einer Wallbox.") from None
        if not 1 <= wb.stop_after_min <= 60:
            raise ValueError(f"{wb.name}: Die Wartezeit vor dem Abbrechen muss zwischen 1 und 60 Minuten liegen.")
        if any(k not in CHARGING or not 6 <= v <= 32 for k, v in currents.items()):
            raise ValueError(f"{wb.name}: Der Ladestrom eines Lademodus muss zwischen 6 und 32 A liegen.")
        # above a lowered highest current it is cut, not refused: the stored wallbox must stay valid
        wb.mode_current_a = {} if read_only(wb) and not simulated(wb) \
            else {k: min(v, wb.max_current_a) for k, v in currents.items()}
        if not re.fullmatch(r"[0-9a-f]{8}", wb.id) or wb.id in ids:
            wb.id = secrets.token_hex(4)
        ids.add(wb.id)
        wallboxes.append(wb)
    return wallboxes


class NativeWallboxes:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.live: dict[str, Live] = {}
        self._retired: dict[str, NativeWallbox] = {}  # removed or switched off while OpenAmpere controlled them
        self._retired_live: dict[str, Live] = {}
        self._restored = False
        self._unreadable: set[str] = set()  # stored keys that cannot be decrypted: tried and logged once
        self._checked: dict[tuple, str | None] = {}  # address -> why it is refused (None: fine), see _refused()

    # ---- settings ------------------------------------------------------------------

    def _sealed(self, wb: dict) -> dict:
        box = self.runtime.secrets
        key = wb.get("local_key") or ""
        return {**wb, "local_key": key if not key or box.is_encrypted(key) else box.encrypt("wallbox.local_key", key)}

    def _opened(self, wb: dict) -> dict:
        """A key that cannot be read (another secret.key) becomes empty: the wallbox waits for a new one."""
        key = wb.get("local_key") or ""
        if not key or key in self._unreadable:
            return {**wb, "local_key": ""}
        opened = self.runtime.secrets.decrypt("wallbox.local_key", key)
        if not opened:
            self._unreadable.add(key)
            log.warning("wallbox %s: the local key cannot be read, it has to be entered again", wb.get("name"))
        return {**wb, "local_key": opened}

    def _refused(self, wb: NativeWallbox) -> str | None:
        """Why save() would refuse the wallbox's address (outside the home network, the inverter's), None if it
        would not. Remembered per address: reading the list must not look up a name every time."""
        inverter = self.runtime.config.inverter
        key = (wb.host, wb.port, inverter.host, inverter.port)
        if key not in self._checked:
            if len(self._checked) > 64:
                self._checked.clear()
            if not in_home_network(wb.host):
                self._checked[key] = f"{wb.name}: Bitte die IP-Adresse der Wallbox im Heimnetz angeben."
            elif wb.port is not None and self.is_inverter(wb.host, wb.port):
                self._checked[key] = (f"{wb.name}: Das ist die Adresse deines Wechselrichters. Bitte gib die Adresse "
                                      "der Wallbox ein, du findest sie zum Beispiel in der Geräteliste deines Routers.")
            else:
                self._checked[key] = None
        return self._checked[key]

    def _checked_wallbox(self, raw) -> NativeWallbox:
        """A stored wallbox checked like a change in the app (validate() and the address checks of save()); raises
        ValueError, AttributeError or TypeError."""
        wb, = validate([self._opened(raw)], keyless=(str(raw.get("id")),))
        refused = self._refused(wb)
        if refused:
            raise ValueError(refused)
        return wb

    @property
    def wallboxes(self) -> list[NativeWallbox]:
        """Checked like a change in the app also when read: the list may come from a restored backup."""
        found = []
        for raw in self.runtime.storage.get_meta("wallboxes") or []:
            try:
                found.append(self._checked_wallbox(raw))
            except (ValueError, AttributeError, TypeError) as err:
                log.warning("stored wallbox ignored: %s", err)
        return found

    def enabled(self) -> list[NativeWallbox]:
        return [wb for wb in self.wallboxes if wb.enabled]

    def _store(self, wallboxes: list[NativeWallbox]) -> None:
        self.runtime.storage.set_meta("wallboxes", [self._sealed(asdict(wb)) for wb in wallboxes])

    def save(self, raw: list) -> list[NativeWallbox]:
        """A local key sent empty keeps the stored one (the app never gets it back); a wallbox whose key could not
        be read may stay without one until it is entered again."""
        stored = {wb.id: wb for wb in self.wallboxes}
        if not isinstance(raw, list):
            raise ValueError("Ungültige Angaben bei einer Wallbox.")
        items = []
        for item in raw:
            if isinstance(item, dict) and not item.get("local_key") and item.get("id") in stored:
                item = {**item, "local_key": stored[item["id"]].local_key}
            if isinstance(item, dict):
                # real control only through set_control(), after the question in the app (#465): never switched on or
                # off by saving the list
                old = stored.get(item.get("id"))
                item = {**item, "control": bool(old and old.control)}
            items.append(item)
        wallboxes = validate(items, keyless={wb.id for wb in stored.values() if not wb.local_key})
        for wb in wallboxes:
            if not in_home_network(wb.host):
                raise ValueError(f"{wb.name}: Bitte die IP-Adresse der Wallbox im Heimnetz angeben.")
            if wb.port is not None and self.is_inverter(wb.host, wb.port):
                raise ValueError(f"{wb.name}: Das ist die Adresse deines Wechselrichters. Bitte gib die Adresse der "
                                 "Wallbox ein, du findest sie zum Beispiel in der Geräteliste deines Routers.")
        new = {wb.id: wb for wb in wallboxes}
        for old in stored.values():
            now = new.get(old.id)
            if old.id in self._owned() and key_missing(old):
                # without its key it cannot be reached: with a new key it goes on under its id, or is let go of
                if now is None or not now.enabled:
                    self._retired[old.id] = now or old
                else:
                    self._retired.pop(old.id, None)
            elif now is None or not now.enabled or _connection(now) != _connection(old) or real(old) and not real(now):
                if old.id in self._owned():
                    # let go of it with the address it was controlled at; real control switched off: as it was (#465)
                    self._retired[old.id] = old
            if now is None or not now.enabled or _connection(now) != _connection(old):
                if simulated(old) and old.id in self.live:  # its simulation ends here (#440)
                    self._sim_release(old, self.live[old.id], "Wallbox entfernt, ausgeschaltet oder geändert")
            elif now.mode == "manual" != old.mode and simulated(old) and old.id in self.live:
                # "manual" saved with the list (a restored backup, another client): ended here as in set_mode(), since
                # with the master switch off step() only runs in the simulated modes
                self._sim_release(now, self.live[old.id], "Lademodus „von Hand“")
            elif simulated(old) and not simulated(now) and old.id in self.live:  # real control from now on (#465)
                self._sim_release(now, self.live[old.id], "echte Steuerung eingeschaltet")
            if now is None or _connection(now) != _connection(old):
                self.live.pop(old.id, None)
        for wb_id in self._stopped():
            if wb_id not in new or not new[wb_id].enabled:
                self._keep_stop(wb_id, None)  # removed or switched off: not read any more, so never cleared
        for live in self.live.values():
            live.above_limit = None  # another highest current: the next check says whether it still holds
        self._store(wallboxes)
        return wallboxes

    def is_inverter(self, host: str, port: int) -> bool:
        """A Modbus wallbox at the inverter's address and port: most likely the wrong address, and reading it would
        open another connection to the inverter, which allows only a few (#411). Another port of the same address
        can be another device, e.g. behind a Modbus gateway (#417)."""
        inverter = self.runtime.config.inverter
        if not inverter.host or port != inverter.port:
            return False
        return bool(host_addresses(host.strip()) & host_addresses(inverter.host))

    def set_mode(self, wallbox_id: str, mode: str, source: str | None = None, current_a=None) -> NativeWallbox:
        """current_a: the highest current for this mode, chosen together with it (#402)."""
        if mode not in MODES:
            raise ValueError("Unbekannter Lademodus.")
        wallboxes = self.wallboxes
        wb = next((w for w in wallboxes if w.id == wallbox_id), None)
        if wb is None:
            raise ValueError("Diese Wallbox gibt es nicht.")
        if mode not in MODELS[wb.model].modes:
            raise ValueError("Diese Wallbox zeigt OpenAmpere nur an, steuern kann es sie nicht.")
        if current_a is not None:
            try:
                current = int(current_a)
            except (TypeError, ValueError, OverflowError):  # e.g. a text or Infinity in the JSON
                raise ValueError("Ungültiger Ladestrom.") from None
            if mode not in CHARGING:
                raise ValueError("In diesem Lademodus lässt sich kein Ladestrom wählen.")
            if not 6 <= current <= wb.max_current_a:
                raise ValueError(f"Der Ladestrom muss zwischen 6 und {wb.max_current_a} A liegen.")
        old, wb.mode = wb.mode, mode
        before = wb.mode_current_a.get(mode, wb.max_current_a)
        if current_a is not None:
            wb.mode_current_a = {**wb.mode_current_a, mode: current}
        self._store(wallboxes)
        live = self.live.setdefault(wb.id, Live())
        live.want_on, live.short_since = 0, None
        live.limit_a = None  # another mode asks the charger afresh
        live.above_limit = None  # another mode or current: the next check says whether it still holds
        live.plan.want_on, live.plan.short_since = 0, None
        if old != mode:
            self._log(wb, "mode", mode, False, "ok", source=source, before=old)
            if mode == "manual" and simulated(wb):
                # ended here, not in step(): with the master switch off step() only runs in the simulated modes
                self._sim_release(wb, live, "Lademodus „von Hand“")
        if current_a is not None and current != before:
            self._log(wb, "mode_current", {"mode": mode, "current_a": current}, False, "ok", source=source,
                      before=before)
        return wb

    async def set_work_mode(self, wallbox_id: str, mode: str, source: str | None = None) -> dict:
        """A stored setting of the wallbox itself (#464): the work mode of the FoxESS charger, e.g. to unlock a charger
        that went "locked". Like every write: only with the master switch on, logged and not sent in test mode,
        read back, every change in the control log. Not continuous control, so no watchdog is needed."""
        wb = next((w for w in self.wallboxes if w.id == wallbox_id), None)
        if wb is None:
            raise ValueError("Diese Wallbox gibt es nicht.")
        model = MODELS[wb.model]
        work_modes = getattr(model, "work_modes", None)
        if not work_modes or model.protocol != "modbus":
            raise ValueError("Bei dieser Wallbox kann OpenAmpere den Betriebsmodus nicht einstellen.")
        if mode not in work_modes:
            raise ValueError("Unbekannter Betriebsmodus.")
        control = self.runtime.config.control
        if not control.enabled:
            raise ValueError("Änderungen an Geräten sind ausgeschaltet. Stelle sie unter Geräte auf „Aktiv“, dann "
                             "kann OpenAmpere den Betriebsmodus der Wallbox ändern.")
        live = self.live.setdefault(wb.id, Live())
        reading = self.fresh(wb)
        if not wb.enabled or reading is None:
            # only to the charger that answers at this address now: not to a switched-off wallbox, or a device the
            # router has given its old address to
            raise ValueError("Die Wallbox antwortet gerade nicht. Ihren Betriebsmodus kann OpenAmpere erst ändern, "
                             "wenn sie wieder erreichbar ist.")
        before = reading.work_mode
        if real(wb) and mode != "controlled":
            raise ValueError("Unter echter Steuerung muss der Betriebsmodus „Gesteuert“ bleiben. Schalte zuerst die "
                             "echte Steuerung aus, dann kannst du ihn ändern.")
        if control.dry_run:
            self._log(wb, "work_mode", mode, True, "nicht gesendet (Testmodus)", source=source, before=before)
            return {"dry_run": True, "work_mode": before}
        writer = ModbusWallbox(wb.host, wb.port or model.port, wb.unit or model.unit, model.ranges, model.optional,
                               writable=frozenset({model.work_mode_register}))
        try:
            async with live.lock:  # never at the same time as the poll: the charger may allow only one connection
                back = await writer.write(model.work_mode_register, work_modes[mode])
        except ReadBackFailed as err:
            self._log(wb, "work_mode", mode, False, f"unbestätigt: {err.message}", source=source, before=before)
            live.updated = min(live.updated, time.time() - POLL_S)
            raise ValueError(err.message) from None
        except WallboxUnreachable as err:
            self._log(wb, "work_mode", mode, False, f"Fehler: {err.message}", source=source, before=before)
            raise ValueError(err.message) from None
        now_mode = next((m for m, v in work_modes.items() if v == back), None)
        if live.reading is not None:
            live.reading.work_mode = now_mode
        if back != work_modes[mode]:
            self._log(wb, "work_mode", mode, False, f"Rücklesen abweichend: {back}", source=source, before=before)
            raise ValueError("Die Wallbox hat den Betriebsmodus nicht übernommen. Vielleicht erlaubt sie das in "
                             "ihrer jetzigen Steuerungsart nicht.")
        self._log(wb, "work_mode", mode, False, "ok", source=source, before=before)
        live.updated = min(live.updated, time.time() - POLL_S)  # read again with the next poll: the status follows
        return {"dry_run": False, "work_mode": now_mode}

    def _setting_target(self, wallbox_id: str, register: str) -> tuple[NativeWallbox, Live, Reading]:
        """The checks before a stored setting is written once on request (#671): a model with this register, the
        master switch on, and the wallbox answering at its address now (not a switched-off one, or a device the router
        has given its old address to)."""
        wb = next((w for w in self.wallboxes if w.id == wallbox_id), None)
        if wb is None:
            raise ValueError("Diese Wallbox gibt es nicht.")
        if getattr(MODELS[wb.model], register, None) is None:
            raise ValueError("Bei dieser Wallbox kann OpenAmpere das nicht einstellen.")
        if not self.runtime.config.control.enabled:
            raise ValueError("Änderungen an Geräten sind ausgeschaltet. Stelle sie unter Geräte auf „Aktiv“, dann "
                             "kann OpenAmpere die Wallbox einstellen.")
        reading = self.fresh(wb)
        if not wb.enabled or reading is None:
            raise ValueError("Die Wallbox antwortet gerade nicht. Einstellen kann OpenAmpere sie erst, wenn sie "
                             "wieder erreichbar ist.")
        return wb, self.live.setdefault(wb.id, Live()), reading

    def _setting_writer(self, wb: NativeWallbox, *addresses: int) -> ModbusWallbox:
        model = MODELS[wb.model]
        return ModbusWallbox(wb.host, wb.port or model.port, wb.unit or model.unit, model.ranges, model.optional,
                             writable=frozenset(addresses), maker=getattr(model, "maker", "foxess"))

    async def set_user_limit(self, wallbox_id: str, current_a, source: str | None = None) -> dict:
        """The stored current limit of the user (Weidmüller 702, #671): written once on request, like the work mode
        (#464), never by the control. The wallbox's own limits stay the upper bound; 0 A pauses charging until the
        owner sets a current again."""
        wb, live, reading = self._setting_target(wallbox_id, "user_limit_register")
        try:
            current = int(current_a)
            if isinstance(current_a, bool) or current != current_a:  # 0.5 or false must not become a stored pause
                raise ValueError
        except (TypeError, ValueError, OverflowError):  # e.g. a text or Infinity in the JSON
            raise ValueError("Ungültiger Ladestrom.") from None
        max_current_a = reading.user_limit_max_a
        if max_current_a is None:
            raise ValueError("Die Wallbox nennt gerade keine Grenzen für den Ladestrom. Versuche es nach der nächsten "
                             "Abfrage noch einmal.")
        if current != 0 and not 6 <= current <= max_current_a:  # 0 A pauses charging, as the Ampere.IQ app does
            raise ValueError(f"Der Ladestrom muss 0 A (Ladepause) oder zwischen 6 und {max_current_a} A liegen.")
        before = reading.user_limit_a
        if self.runtime.config.control.dry_run:
            self._log(wb, "user_limit", current, True, "nicht gesendet (Testmodus)", source=source, before=before)
            return {"dry_run": True}
        address = MODELS[wb.model].user_limit_register
        try:
            async with live.lock:  # never at the same time as the poll: the wallbox takes only one connection
                back = await self._setting_writer(wb, address).write(address, current)
                self._pause_pending(wb.id, None)  # the owner's choice wins over a pause still to be resumed
        except ReadBackFailed as err:
            self._log(wb, "user_limit", current, False, f"unbestätigt: {err.message}", source=source, before=before)
            live.updated = min(live.updated, time.time() - POLL_S)
            raise ValueError(err.message) from None
        except WallboxUnreachable as err:
            self._log(wb, "user_limit", current, False, f"Fehler: {err.message}", source=source, before=before)
            raise ValueError(err.message) from None
        live.updated = min(live.updated, time.time() - POLL_S)  # read again with the next poll
        if back != current:
            self._log(wb, "user_limit", current, False, f"Rücklesen abweichend: {back}", source=source, before=before)
            raise ValueError("Die Wallbox hat den Ladestrom nicht übernommen.")
        if live.reading is not None:
            live.reading.user_limit_a = back
        self._log(wb, "user_limit", current, False, "ok", source=source, before=before)
        return {"dry_run": False}

    async def set_phases(self, wallbox_id: str, phases, source: str | None = None) -> dict:
        """The stored phase setting (Weidmüller 317, #671), written once on request, never by the control. Three
        phases also set 318, the load management's phases, which may still hold one phase (it is not stored). A
        charge that runs is paused first (702 = 0) and resumed with the owner's current afterwards, so the phases never
        switch under load (with a car plugged in, read again right before the switch). With a car plugged in the
        wallbox also gets time to switch before a current is set again (#769). The pause and the resume are in the
        control log as well."""
        wb, live, reading = self._setting_target(wallbox_id, "phases_register")
        if isinstance(phases, bool) or phases not in (1, 3):
            raise ValueError("Bitte 1 oder 3 Phasen wählen.")
        if reading.phases_set is None:
            raise ValueError("Die Phasen dieser Wallbox lassen sich nicht umschalten: Sie ist einphasig angeschlossen "
                             "oder nennt ihre Einstellung gerade nicht.")
        before = reading.phases_set
        if self.runtime.config.control.dry_run:
            self._log(wb, "phases", phases, True, "nicht gesendet (Testmodus)", source=source, before=before)
            return {"dry_run": True}
        model = MODELS[wb.model]
        user, address, extra = model.user_limit_register, model.phases_register, model.load_management_phases_register
        values = {address: 0} if phases == 1 else {address: 1, extra: 1}  # 318 only while 317 is three phases
        error, back, resumed, pause, limit = None, {}, None, False, None
        sent = stopped = False
        async with live.lock:  # never at the same time as the poll: the wallbox takes only one connection
            writer = self._setting_writer(wb, user, address, extra)
            try:
                # read again here: the last poll may be half a minute old, and a car plugged in since must not see
                # its phases switch under load (#671)
                now = model.interpret(await writer.status())
            except WallboxUnreachable as err:
                raise ValueError(err.message) from None
            live.reading, live.updated = now, time.time()  # still fresh after the waits, in which nothing polls
            limit = now.user_limit_a
            if now.connected and limit is None:  # a charge might run, with no current known to go back to
                raise ValueError("Ein Auto ist angeschlossen, und die Wallbox nennt gerade ihren Ladestrom nicht. "
                                 "Ziehe den Stecker oder versuche es nach der nächsten Abfrage noch einmal.")
            # with a car plugged in, not only while it charges: it may start any moment, or draw less than counts
            # as charging (#671)
            pause = now.connected and bool(limit)
            try:
                if pause:
                    # remembered first: an OpenAmpere that stops during the pause resumes it after its start
                    self._pause_pending(wb.id, limit)
                    paused = await writer.write(user, 0)
                    if paused != 0:  # another client wrote 702, or the wallbox kept its value
                        reason = ("Die Wallbox hat die Ladepause nicht übernommen. Die Phasen bleiben, wie sie sind; "
                                  "schalte sie um, wenn kein Auto lädt.")
                        error = reason
                    else:
                        self._log(wb, "user_limit", 0, False, "ok: Ladepause für die Phasenumschaltung",
                                  source=source, before=limit)
                        await asyncio.sleep(PHASE_PAUSE_S)
                        # as measured, not as interpreted: a wallbox that reports the pause at once shows 0 A
                        # there while the car may still draw current; an unknown current counts as current
                        flowing = model.measured_currents(await writer.status())
                        if any(a is None or a > PAUSED_MAX_A for a in flowing):  # never switch under load
                            reason = ("Das Auto lädt trotz der Ladepause weiter. Die Phasen bleiben, wie sie sind; "
                                      "schalte sie um, wenn kein Auto lädt.")
                            error = reason
                if error is None:
                    if pause:
                        self._pause_pending(wb.id, limit)  # resume_paused() counts the wait from the switch
                    sent = True  # from here on the wallbox may switch, also when its answer is lost
                    back = await writer.set(values)
            except WallboxUnreachable as err:  # also a refused write or a lost answer
                error = err.message
            except asyncio.CancelledError:
                stopped = True
                raise
            finally:
                # also after an error or when OpenAmpere stops now: the pause must not stay. A stop during the wait does
                # not shorten it; if OpenAmpere is gone before its end, resume_paused() goes on after the start
                end = asyncio.ensure_future(self._end_phase_switch(
                    writer, user, limit if pause else None, PHASE_SETTLE_S if sent and now.connected else 0))
                try:
                    resumed = await asyncio.shield(end)
                except asyncio.CancelledError:
                    stopped = True
                    resumed = await end
                    raise
                finally:
                    if pause and resumed == limit:
                        self._pause_pending(wb.id, None)
                    elif pause:
                        live.updated = 0  # resume_paused() must wait for a reading taken after the pause
                    if stopped:  # nothing below runs any more, and what was written belongs in the control log
                        if pause:
                            self._log_resume(wb, limit, resumed, source)
                        if sent:
                            done = all(back.get(a) == v for a, v in values.items())
                            self._log(wb, "phases", phases, False, "ok" if done else "gesendet, OpenAmpere wurde beendet",
                                      source=source, before=before)
        live.updated = min(live.updated, time.time() - POLL_S)  # read again with the next poll
        if pause:
            ok = resumed == limit
            self._log_resume(wb, limit, resumed, source)
            if not ok:
                self._log(wb, "phases", phases, False, f"Fehler: {error}" if error else "ok", source=source,
                          before=before)
                raise ValueError(f"Die Ladung ist noch pausiert (0 A). Stelle den Ladestrom wieder auf {limit} A, "
                                 "damit das Auto weiter lädt.")
        if error:
            self._log(wb, "phases", phases, False, f"Fehler: {error}", source=source, before=before)
            raise ValueError(error)
        if any(back.get(a) != v for a, v in values.items()):
            self._log(wb, "phases", phases, False, f"Rücklesen abweichend: {back}", source=source, before=before)
            raise ValueError("Die Wallbox hat die Phasen nicht übernommen.")
        if live.reading is not None:
            live.reading.phases_set = phases
        self._log(wb, "phases", phases, False, "ok", source=source, before=before)
        return {"dry_run": False, "paused": pause}

    @staticmethod
    async def _end_phase_switch(writer, user: int, limit: int | None, settle_s: float) -> int | WallboxUnreachable | None:
        """Gives the wallbox time to switch, then sets the owner's current back (None: there was no pause)."""
        if settle_s:
            await asyncio.sleep(settle_s)
        if limit is None:
            return None
        try:
            return await writer.write(user, limit)
        except WallboxUnreachable as err:
            return err

    def _log_resume(self, wb: NativeWallbox, limit: int, resumed, source: str | None) -> None:
        self._log(wb, "user_limit", limit, False, "ok: Ladung nach der Phasenumschaltung fortgesetzt" if resumed == limit
                  else f"Fehler: {resumed.message if isinstance(resumed, WallboxUnreachable) else resumed}",
                  source=source, before=0)

    def _pause_pending(self, wallbox_id: str, limit: int | None) -> None:
        pending = dict(self.runtime.storage.get_meta(PHASE_PAUSE_META) or {})
        if limit is None:
            if wallbox_id not in pending:
                return
            pending.pop(wallbox_id)
        else:
            pending[wallbox_id] = {"limit": limit, "at": time.time()}
        self.runtime.storage.set_meta(PHASE_PAUSE_META, pending)

    async def resume_paused(self) -> None:
        """A pause for a phase switch that did not end (OpenAmpere stopped during it, or the wallbox did not answer):
        the owner's current is written back once the wallbox answers, only while it still holds the pause (0 A), so a
        current the owner chose since stays (#671), and only within PHASE_PAUSE_KEEP_S: a 0 A after that may be the
        owner's own pause. It switches charging on again, so only with the master switch on and outside test mode
        (AGENTS.md); with it off the pause stays until the owner sets a current, as the error message says."""
        control = self.runtime.config.control
        if not control.enabled or control.dry_run:
            return
        pending = self.runtime.storage.get_meta(PHASE_PAUSE_META) or {}
        for wb_id, entry in list(pending.items()):
            wb = next((w for w in self.wallboxes if w.id == wb_id), None)
            user = getattr(MODELS[wb.model], "user_limit_register", None) if wb else None
            limit, at = (entry.get("limit"), entry.get("at")) if isinstance(entry, dict) else (None, None)
            if wb is None or user is None or not isinstance(limit, int) or not 6 <= limit <= 80 \
                    or not isinstance(at, (int, float)) or time.time() - at > PHASE_PAUSE_KEEP_S:
                self._pause_pending(wb_id, None)
                continue
            live, reading = self.live.get(wb_id), self.fresh(wb)
            # only after a poll found it answering: no extra connection to a wallbox that is away, or that another
            # client holds (it takes only one)
            # a reading from before the pause would still show the owner's current: wait for one taken after it
            if live is None or reading is None or live.lock.locked() or live.updated <= at:
                continue
            if time.time() - at < PHASE_PAUSE_S + PHASE_SETTLE_S:  # stopped right after the switch: it may not be done
                continue
            back = None
            if reading.user_limit_a == 0:  # still the pause; another current is the owner's and stays
                async with live.lock:
                    try:
                        back = await self._setting_writer(wb, user).write(user, limit)
                    except WallboxUnreachable:
                        continue  # tried again after the next poll
            self._pause_pending(wb_id, None)
            if back is not None:
                self._log(wb, "user_limit", limit, False, "ok: Ladung nach einer unterbrochenen Phasenumschaltung "
                          "fortgesetzt" if back == limit else f"Rücklesen abweichend: {back}", before=0)

    async def restart(self, wallbox_id: str, source: str | None = None) -> dict:
        """Restarts the wallbox (Weidmüller 920, #671) on request, not while it charges: that would cut the charge
        off under load. With a car plugged in only during a charging pause (0 A): what a restart does to a car that may
        start charging is unknown, so owners pause first (#671). It cannot be read back; the wallbox is away for a
        while and then read as usual."""
        wb, live, reading = self._setting_target(wallbox_id, "restart_register")
        if reading.charging:
            raise ValueError("Die Wallbox lädt gerade. Beende die Ladung im Auto oder ziehe den Stecker, dann kannst du sie "
                             "neu starten.")
        if reading.connected and reading.user_limit_a != 0:
            raise ValueError("Ein Auto ist angeschlossen. Stelle den Ladestrom der Wallbox zuerst auf 0 A (Ladepause) "
                             "oder ziehe den Stecker, dann kannst du sie neu starten.")
        if self.runtime.config.control.dry_run:
            self._log(wb, "restart", True, True, "nicht gesendet (Testmodus)", source=source)
            return {"dry_run": True}
        address = MODELS[wb.model].restart_register
        try:
            async with live.lock:
                await self._setting_writer(wb, address).set({address: 1}, write_only=frozenset({address}))
        except ReadBackFailed as err:  # the answer may be lost as the wallbox goes down
            self._log(wb, "restart", True, False, f"unbestätigt: {err.message}", source=source)
        except WriteRefused:  # neither app of the wallbox offers a restart: only its power
            message = ("Die Wallbox hat den Neustart nicht angenommen. Starte sie neu, indem du ihren "
                       "Sicherungsautomaten kurz aus- und wieder einschaltest.")
            self._log(wb, "restart", True, False, f"Fehler: {message}", source=source)
            raise ValueError("Die Wallbox hat den Neustart nicht angenommen. Starte sie neu, indem du ihren "
                             "Sicherungsautomaten kurz aus- und wieder einschaltest.") from None
        except WallboxUnreachable as err:
            self._log(wb, "restart", True, False, f"Fehler: {err.message}", source=source)
            raise ValueError(err.message) from None
        else:
            self._log(wb, "restart", True, False, "ok", source=source)
        live.updated = min(live.updated, time.time() - POLL_S)
        return {"dry_run": False}

    async def set_control(self, wallbox_id: str, on: bool, source: str | None = None) -> NativeWallbox:
        """The owner switches real control of a controllable wallbox on or off (#465). Switched on, the simulation
        ends and the next check controls it (with the master switch and the test mode as for every write). Switched
        off, OpenAmpere lets go of it first, as it was controlled; then it is simulated again."""
        wallboxes = self.wallboxes
        wb = next((w for w in wallboxes if w.id == wallbox_id), None)
        if wb is None:
            raise ValueError("Diese Wallbox gibt es nicht.")
        if not getattr(MODELS[wb.model], "controllable", False):
            raise ValueError("Diese Wallbox zeigt OpenAmpere nur an, steuern kann es sie nicht.")
        if wb.control == on:
            return wb
        live = self.live.setdefault(wb.id, Live())
        if on:
            self._sim_release(wb, live, "echte Steuerung eingeschaltet")
        else:
            await self.release(wb, "echte Steuerung ausgeschaltet")
            if wb.id in self._owned():  # not reachable now: let go of it once it answers, as it was controlled
                self._retired[wb.id] = replace(wb)
            live.plan = Plan()
        wb.control = on
        self._store(wallboxes)
        self._log(wb, "control", on, False, "ok", source=source, before=not on)
        return wb

    async def release_real(self, reason: str) -> None:
        """On a planned shutdown (#465): a wallbox whose watchdog would let it charge on with its fallback current is
        let go of, a charge OpenAmpere started stopped."""
        await asyncio.gather(*(self.release(wb, reason) for wb in self.wallboxes if real(wb)))

    # ---- reading, in the background --------------------------------------------------

    def device(self, wb: NativeWallbox) -> tuya.TuyaDevice:
        """The Tuya connection, the only one that can write (to a model that is not read only)."""
        return tuya.TuyaDevice(wb.host, wb.local_key)

    def reader(self, wb: NativeWallbox) -> tuya.TuyaDevice | ModbusWallbox | GoeHttp:
        """What a wallbox is read with: status() of each. A Modbus wallbox gets a connection that cannot write, a go-e
        Charger a reader that only asks for its status."""
        model = MODELS[wb.model]
        if model.protocol == "modbus":
            return ModbusWallbox(wb.host, wb.port or model.port, wb.unit or model.unit, model.ranges, model.optional)
        if model.protocol == "http":
            return GoeHttp(wb.host, model.port)
        return self.device(wb)

    @contextlib.asynccontextmanager
    async def exclusive(self, host: str, port: int):
        """Holds the poll of every Modbus wallbox set up at host:port while another reader (the wallbox check, the
        test in the setup) uses it: the charger may allow only one connection, so both never connect at the same
        time. A poll that is running is waited for; the next one waits until the other reader is done."""
        wanted = await asyncio.to_thread(host_addresses, host.strip())
        locks = []
        for wb in self.wallboxes:
            model = MODELS[wb.model]
            if model.protocol != "modbus" or (wb.port or model.port) != port:
                continue
            if await asyncio.to_thread(host_addresses, wb.host) & wanted:
                locks.append((wb.id, self.live.setdefault(wb.id, Live()).lock))
        async with contextlib.AsyncExitStack() as stack:
            for _id, lock in sorted(locks, key=lambda item: item[0]):  # always the same order: no deadlock
                await stack.enter_async_context(lock)
            yield

    async def test(self, model_key: str, host: str, port: int | None, unit: int | None) -> Reading:
        """Reads a Modbus or HTTP wallbox once with the details from the setup form (the Tuya one is read in
        api.py)."""
        model = MODELS.get(model_key)
        if model is None or model.protocol not in ("modbus", "http"):
            raise WallboxUnreachable("Diese Wallbox kennt OpenAmpere noch nicht.")
        host = host.strip()
        if not HOST.fullmatch(host) or not in_home_network(host):
            raise WallboxUnreachable("Bitte die IP-Adresse der Wallbox im Heimnetz angeben.")
        if model.protocol == "http":
            return model.interpret(await GoeHttp(host, model.port).status())
        port, unit = port or model.port, unit or model.unit
        if self.is_inverter(host, port):
            raise WallboxUnreachable("Das ist die Adresse deines Wechselrichters. Bitte gib die Adresse der Wallbox "
                                     "ein, du findest sie zum Beispiel in der Geräteliste deines Routers.")
        # a wallbox set up at this address is not read twice at the same time: it may allow only one connection
        async with self.exclusive(host, port):
            values = await ModbusWallbox(host, port, unit, model.ranges, model.optional).status()
        return model.interpret(values)

    def refresh(self, now: float | None = None) -> None:
        """Starts a read of every wallbox that is due; never waits for one (a wallbox may be unplugged)."""
        now = time.time() if now is None else now
        for wb in self.enabled():
            if key_missing(wb):
                continue  # its key has to be entered again
            live = self.live.setdefault(wb.id, Live())
            if live.task and not live.task.done():
                continue
            if now < live.retry_at or now - live.updated < POLL_S - 1:
                continue
            live.task = asyncio.create_task(self.read(wb, live))

    async def wait(self) -> None:
        """For tests and the shutdown: the reads that are running."""
        tasks = [live.task for live in self.live.values() if live.task and not live.task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def read(self, wb: NativeWallbox, live: Live | None = None) -> Live:
        live = live or self.live.setdefault(wb.id, Live())
        try:
            async with live.lock:
                dps = await self.reader(wb).status()
        except UNREACHABLE as err:
            self._failed(wb, live, err, time.time())
            if wb.device_id:
                await self._search(wb, live, time.time())
            return live
        now = time.time()
        if live.online is False:
            log.info("wallbox %s answers again after %.0f minutes", wb.name, (now - live.offline_since) / 60)
            # plugged in again, maybe after a power cut: start, stop and test-mode notes count afresh
            live.start_sent = live.stop_sent = float("-inf")
            live.planned.clear()
            live.setpoint, live.prepared = None, False
        live.reading, live.updated = MODELS[wb.model].interpret(dps), now
        live.online, live.error, live.failures, live.retry_at = True, None, 0, 0.0
        stopped = self._stopped()
        if wb.id in stopped and (not live.reading.connected
                                 or live.reading.charging and now - stopped[wb.id] > STOP_SLACK_S):
            self._keep_stop(wb.id, None)  # unplugged or charging again while OpenAmpere did not control it
        return live

    def _failed(self, wb: NativeWallbox, live: Live, err: tuya.TuyaError | WallboxUnreachable, now: float) -> None:
        live.failures += 1
        live.retry_at = now + min(RETRY_MAX_S, RETRY_S * 2 ** (live.failures - 1))
        live.error = err.message
        if live.online is not False:
            live.online, live.offline_since = False, now
            log.info("wallbox %s not reachable: %s", wb.name, err.message)

    async def _search(self, wb: NativeWallbox, live: Live, now: float) -> None:
        """A wallbox that has been away for a while may have a new address (the router gives it one)."""
        if ha_app.active() or now - live.offline_since < SEARCH_AFTER_S or now - live.last_search < SEARCH_EVERY_S:
            return  # in the Home Assistant app the announcements do not reach OpenAmpere
        live.last_search = now
        try:
            found = await tuya.search()
        except OSError:
            return
        match = next((d for d in found if d["device_id"] == wb.device_id), None)
        host = match["host"] if match else ""
        if not host or host == wb.host or not self._may_move_to(host):
            return
        # the announcement is encrypted with a key every Tuya device shares and names a device ID the wallbox sends
        # openly: anybody in the home network can forge one. Only the session handshake with the stored local key
        # proves that the owner's wallbox is at the new address.
        try:
            async with live.lock:
                await self.device(replace(wb, host=host)).status()
        except UNREACHABLE as err:
            log.warning("wallbox %s: a device announced itself with its device ID at another address, but did not "
                        "answer with its local key there (%s); the address is kept", wb.name, err.message)
            return
        wallboxes = self.wallboxes
        moved = False
        for w in wallboxes:
            if w.id == wb.id and w.host == wb.host:  # not changed by the owner in the meantime
                w.host, moved = host, True
        if not moved:
            return
        # told like a new address of the inverter (#351): in the control log and by a notification
        self.runtime.storage.log_control("wallbox_relocated", {"id": wb.id, "name": wb.name, "from": {"host": wb.host},
                                                               "to": {"host": host}}, False, "ok")
        self.runtime.storage.set_meta(RELOCATED, {"id": wb.id, "name": wb.name, "from": wb.host, "to": host,
                                                  "ts": time.time()})
        self._store(wallboxes)
        live.retry_at = 0.0
        log.warning("wallbox %s found at a new address", wb.name)

    def _may_move_to(self, host: str) -> bool:
        """The checks of save() for a new address: in the home network and not the inverter's."""
        if not HOST.fullmatch(host) or not in_home_network(host):
            return False
        inverter = self.runtime.config.inverter.host
        return not (inverter and host_addresses(host) & host_addresses(inverter.strip()))

    @staticmethod
    def _fresh(live: Live | None, now: float) -> Reading | None:
        if live and live.online and live.reading and now - live.updated < FRESH_S:
            return live.reading
        return None

    def fresh(self, wb: NativeWallbox, now: float | None = None) -> Reading | None:
        return self._fresh(self.live.get(wb.id), time.time() if now is None else now)

    def power(self, wb: NativeWallbox, now: float | None = None) -> float:
        reading = self.fresh(wb, now)
        return float(reading.power_w) if reading else 0.0

    @staticmethod
    def controls(wb: NativeWallbox) -> bool:
        """OpenAmpere really controls it: its charging is surplus it may keep."""
        return wb.mode in CONTROLLED and not read_only(wb)

    @staticmethod
    def simulates(wb: NativeWallbox) -> bool:
        """Its control is only simulated (#440): nothing is written, its charging is not OpenAmpere's."""
        return wb.mode in CONTROLLED and simulated(wb)

    # ---- control ---------------------------------------------------------------------

    def _owned(self) -> dict:
        return self.runtime.storage.get_meta(OWNED) or {}

    def _own(self, wb: NativeWallbox, reading: Reading, **changes) -> None:
        """Before OpenAmpere writes for the first time: the owner's current, to put it back later. The wallbox is kept
        as it is written to now, e.g. with a key entered again after a restore."""
        owned = self._owned()
        entry = owned.get(wb.id)
        if entry is None:  # a stop from the last time OpenAmpere controlled it still counts (#456)
            entry = {"current_a": reading.set_current_a, "started": False, "stopped": wb.id in self._stopped()}
        owned[wb.id] = {**entry, "wallbox": self._sealed(asdict(wb)), **changes}
        for key in ("lift_tried", "lift_tries"):  # controlled again: a kept note of a cap starts afresh (#478)
            owned[wb.id].pop(key, None)
        try:
            self.runtime.storage.set_meta(OWNED, owned)
        except Exception as err:  # noqa: BLE001 - e.g. a full disk: control goes on
            log.warning("could not remember the wallbox %s: %s", wb.name, err)
        self._keep_stop(wb.id, None)

    def _stopped(self) -> dict:
        return self.runtime.storage.get_meta(STOPPED) or {}

    def _keep_stop(self, wallbox_id: str, at: float | None) -> None:
        """A stop by OpenAmpere outlives letting go of the wallbox (at), until the car charges again, is unplugged or
        OpenAmpere controls it again (None): a complete wallbox after it is no full car (#454, #456)."""
        stopped = self._stopped()
        if at is None and wallbox_id not in stopped:
            return
        if at is None:
            stopped.pop(wallbox_id)
        else:
            stopped[wallbox_id] = at
        try:
            self.runtime.storage.set_meta(STOPPED, stopped)
        except Exception as err:  # noqa: BLE001 - e.g. a full disk: control goes on
            log.warning("could not remember the stop of a wallbox: %s", err)

    def _note_stop(self, wb: NativeWallbox, stopped: bool) -> None:
        """A stop by OpenAmpere reached the wallbox (True), or the car charged again or was unplugged since (False):
        only without such a stop is a complete wallbox a full car (#454)."""
        owned = self._owned()
        entry = owned.get(wb.id)
        if not entry or bool(entry.get("stopped")) == stopped:
            return
        owned[wb.id] = {**entry, "stopped": stopped}
        try:
            self.runtime.storage.set_meta(OWNED, owned)
        except Exception as err:  # noqa: BLE001 - e.g. a full disk: control goes on
            log.warning("could not remember the wallbox %s: %s", wb.name, err)

    def _owner_power(self, wb: NativeWallbox) -> float | None:
        """The power setpoint the owner had before OpenAmpere chose the phases (#478); None: its highest power."""
        return (self._owned().get(wb.id) or {}).get("power_w")

    def _capped_by_us(self, wb: NativeWallbox, live: Live) -> bool:
        """OpenAmpere set this charger to one phase (#478): from memory, or after a restart from the stored entry. A
        power limit the owner set is never counted."""
        return live.phases_set == 1 or (self._owned().get(wb.id) or {}).get("phases") == 1

    def _cap_on_charger(self, wb: NativeWallbox, live: Live, reading: Reading) -> bool:
        """OpenAmpere's one-phase cap is still on the charger (#478). If the charger reads another power setpoint, read
        after the cap was written, the owner (or someone else) set it since: the cap is gone and forgotten, and the
        owner's new value is never overwritten. Unknown (not read, or read before the cap): taken as still there."""
        if not self._capped_by_us(wb, live):
            return False
        model = MODELS[wb.model]
        cap = next(iter(model.phase_power(1, reading, self._owner_power(wb)).values()), None)
        if reading.power_setpoint_w is None or cap is None or live.updated <= live.phases_at \
                or round(reading.power_setpoint_w / 100) == cap:
            return True
        live.phases_set = None
        owned = self._owned()
        entry = owned.get(wb.id)
        if entry is not None:
            if entry.get("lift_tried") is not None:  # only the note was left: nothing more to do
                owned.pop(wb.id)
            else:
                owned[wb.id] = {**entry, "phases": None}
            try:
                self.runtime.storage.set_meta(OWNED, owned)
            except Exception as err:  # noqa: BLE001 - control goes on
                log.warning("could not forget the power cap of the wallbox %s: %s", wb.name, err)
        return False

    def _disown(self, wallbox_id: str) -> None:
        owned = self._owned()
        if owned.pop(wallbox_id, None) is not None:
            self.runtime.storage.set_meta(OWNED, owned)

    def _log(self, wb: NativeWallbox, action: str, value, dry: bool, result: str, *, source: str | None = None,
             before=None) -> None:
        # the id: a renamed wallbox is still the same one (the charge notifications look for its stops, #451)
        details = {"from": {"loadpoint": wb.name, "id": wb.id, **({"value": before} if before is not None else {})},
                   "to": {"action": action, "value": value}, **({"source": source} if source else {})}
        try:
            self.runtime.storage.log_control("wallbox", details, dry, result)
        except Exception as err:  # noqa: BLE001 - control must go on
            log.warning("control log not written (%s): %s", result, err)

    async def _write(self, wb: NativeWallbox, live: Live, values: dict, action: str, value, reason: str,
                     *, safe: bool = False) -> bool:
        """Writes data points and reads them back. safe: letting go or stopping what OpenAmpere started, sent also
        in test mode."""
        if read_only(wb):  # never reached (a simulation only logs, #440): a second guard
            raise RuntimeError(f"wallbox {wb.model} is read only")
        model = MODELS[wb.model]
        dry = self.runtime.config.control.dry_run
        if dry and not safe:
            self._log(wb, action, value, True, f"nicht gesendet (Testmodus): {reason}")
            return False
        try:
            if model.protocol == "modbus":
                back = await self._write_modbus(wb, live, values, safe=safe)
            else:
                async with live.lock:
                    back = await self.device(wb).set(values, read_back=True)
        except NotPrepared as err:  # it answers: not shown as away, the card says why it is not controlled
            self._log(wb, action, value, False, f"Fehler: {err.message}")
            return False
        except UNREACHABLE as err:
            self._failed(wb, live, err, time.time())
            self._log(wb, action, value, False, f"Fehler: {err.message}")
            return False
        if model.protocol == "modbus":  # only what was written comes back: read the rest with the next poll
            live.updated = min(live.updated, time.time() - POLL_S)
        else:
            live.reading, live.updated = model.interpret(back), time.time()
        # start and stop are not reported back, the state shows them with the next read
        differs = {k: back[k] for k in values if k in back and back[k] != values[k]}
        if dry:
            reason = f"trotz Testmodus gesendet, OpenAmpere gibt die Wallbox ab: {reason}"
        self._log(wb, action, value, False, f"Rücklesen abweichend: {differs}" if differs else reason)
        return not differs

    async def _write_modbus(self, wb: NativeWallbox, live: Live, values: dict, *, safe: bool = False) -> dict:
        """A Modbus wallbox under real control (#465): the model's `prepare` values first after a (re)connection, then
        the values; the read/write ones read back, start or stop last. Remembers the current it wrote."""
        model = MODELS[wb.model]
        # letting go or stopping (safe) never waits for the fallback current: a stop must always get through
        prepare = {} if live.prepared or safe else dict(getattr(model, "prepare", {}))
        writer = ModbusWallbox(wb.host, wb.port or model.port, wb.unit or model.unit, model.ranges, model.optional,
                               writable=model.writable)
        if prepare and time.time() - live.unprepared_at < PREPARE_AGAIN_S:
            raise NotPrepared("Die Wallbox hat den Ersatzstrom von 6 A nicht übernommen. OpenAmpere steuert sie deshalb "
                              "nicht.")
        if prepare:
            # the fallback current the owner agreed to must hold before anything else is written
            async with live.lock:
                ready = await writer.set(prepare)
            differs = {a: ready.get(a) for a, v in prepare.items() if ready.get(a) != v}
            self._log(wb, "prepare", prepare, False, f"Rücklesen abweichend: {differs}" if differs else "ok")
            if differs:
                live.unprepared_at = time.time()
                raise NotPrepared("Die Wallbox hat den Ersatzstrom von 6 A nicht übernommen. OpenAmpere steuert sie "
                                  "deshalb nicht.")
            live.prepared = True
        async with live.lock:  # never at the same time as the poll: the charger may allow only one connection
            back = await writer.set(values, model.write_only)
        charging = bool(live.reading and live.reading.charging)
        for address in model.set_current(6):
            if address not in values:
                continue
            live.setpoint = round(values[address] / 10)  # what OpenAmpere asked for, not what a resetting charger shows
            if address in back and back[address] < values[address] and charging:
                # while charging the charger keeps a lower limit of its own (installer, dimming): taken as its highest
                # current for LIMIT_AGAIN_S, so it is neither asked again nor logged every heartbeat
                live.setpoint = live.limit_a = round(back[address] / 10)
                live.limit_at = time.time()
            elif back.get(address) != values[address] and not charging:
                # outside a charge the charger may reset the current at once: not a failed write; it is written again
                # and checked as soon as the car charges (verify)
                back = {a: v for a, v in back.items() if a != address}
                live.verify = True
        power = getattr(model, "phase_power", None)
        for address in (power(1, live.reading) if power and live.reading else {}):
            if address in values and back.get(address) != values[address] and not charging and not safe:
                # the power setpoint outside a charge under control: like the current, maybe reset at once (open,
                # #478); the phases stay chosen, and the heartbeat writes and checks it again once the car charges.
                # Not when letting go (safe): a cap that does not go back must stay known (release keeps a note)
                back = {a: v for a, v in back.items() if a != address}
                live.verify = True
        for address, value in values.items():
            if address in model.write_only and value == model.start(False)[address]:
                live.setpoint = live.phases_set = None  # outside a charge the charger forgets current and power
        return back

    async def _beat(self, wb: NativeWallbox, live: Live, amps: int, now: float) -> None:
        """The watchdog of a controlled wallbox (#465): the current written again while the car charges, logged only
        when it fails. Never after a stop: the charger would start again."""
        live.current_at = now
        model = MODELS[wb.model]
        values = model.set_current(amps)
        if live.phases_set and live.reading is not None:
            values = {**values, **model.phase_power(live.phases_set, live.reading, self._owner_power(wb))}
        try:
            back = await self._write_modbus(wb, live, values)
        except NotPrepared:
            pass  # logged with the fallback check; step() stops a charge OpenAmpere started
        except UNREACHABLE as err:
            self._failed(wb, live, err, time.time())
            self._log(wb, "current", amps, False, f"Fehler: {err.message}")
        else:
            differs = {a: back[a] for a in values if a in back and back[a] != values[a]}
            if differs:  # while charging the charger must keep it
                self._log(wb, "current", amps, False, f"Rücklesen abweichend: {differs}")
            live.verify = False

    async def _set_current(self, wb: NativeWallbox, live: Live, reading: Reading, amps: int, reason: str,
                           now: float, phases: int | None = None) -> None:
        """phases: the phases real control chose for a charger that switches them through its power setpoint (#478),
        written together with the current; None leaves them to the wallbox."""
        dry = self.runtime.config.control.dry_run
        model = MODELS[wb.model]
        known = reading.set_current_a if reading.set_current_a is not None else live.setpoint
        switch = phases is not None and phases != live.phases_set
        beat = getattr(model, "heartbeat_s", None) if real(wb) else None
        if known == amps and not switch and beat and not dry and reading.charging \
                and (now - live.current_at >= beat or live.verify) and now - live.stop_sent > STOP_SLACK_S:
            await self._beat(wb, live, amps, now)
            return
        if switch and dry:
            if live.planned.get("phases") != phases:
                live.planned["phases"] = phases
                self._log(wb, "phases", {"phases": phases, "current_a": amps}, True,
                          f"nicht gesendet (Testmodus): {reason}", before=live.phases_set)
            switch = False
        if switch:
            # the owner's power setpoint, kept before OpenAmpere writes it the first time: put back when it lets go
            owner_w = self.owner_power(wb, reading)
            # a one-phase cap is stored before it is written, its end only after: a restart in between still knows
            # that the cap on the charger is OpenAmpere's
            self._own(wb, reading, power_w=owner_w, **({"phases": 1} if phases == 1 else {}))
            live.current_at = live.phases_at = now
            before, live.phases_set = live.phases_set, phases
            values = {**model.set_current(amps), **model.phase_power(phases, reading, owner_w)}
            if not await self._write(wb, live, values, "phases", {"phases": phases, "current_a": amps}, reason):
                live.phases_set = before
            elif phases != 1:
                self._own(wb, reading, phases=phases)
            return
        if known == amps or (dry and live.planned.get("current") == amps):
            return
        if known is not None and amps > known and now - live.current_at < RAISE_EVERY_S:
            return
        if dry:
            live.planned["current"] = amps
        else:
            self._own(wb, reading)
            live.planned.clear()
        live.current_at = now
        values = MODELS[wb.model].set_current(amps)
        if live.phases_set and real(wb):  # keep the power setpoint with the current: both have the same validity
            values = {**values, **model.phase_power(live.phases_set, reading, self._owner_power(wb))}
        await self._write(wb, live, values, "current", amps, reason)

    async def _start(self, wb: NativeWallbox, live: Live, reading: Reading, on: bool, reason: str, now: float) -> None:
        dry = self.runtime.config.control.dry_run
        entry = self._owned().get(wb.id)
        owned = entry or {}
        started = bool(owned.get("started"))
        # the dé wallbox may report STOP ("complete") also after a stop by OpenAmpere (#454): only without such a stop
        # is a complete wallbox a full car; otherwise it is asked to start again, until a start reached it. Not
        # controlled yet: a stop from the last time OpenAmpere controlled it (#456)
        stopped = owned.get("stopped") if entry is not None else wb.id in self._stopped()
        full = reading.state == "finished" and not stopped
        if dry and not (not on and started):
            if live.planned.get("start") == on:
                return  # logged once
            live.planned["start"] = on
        elif on and (full or now - live.start_sent < START_AGAIN_S):
            return  # a full car, or one that waits for its own timer: asked again later
        elif not on and now - live.stop_sent < RAISE_EVERY_S:
            return
        else:
            if not dry:
                self._own(wb, reading, started=on)
            if on:
                live.start_sent = now
            else:
                live.stop_sent = now
        live.since, live.want_on, live.short_since = now, 0, None
        values = MODELS[wb.model].start(on)
        if not on and real(wb) and reading.charging and self._cap_on_charger(wb, live, reading):
            # whether the charger keeps the power setpoint after a stop is open (#478): the owner's power back with the
            # stop, written before it while the car still charges, so a later charge is not capped at one phase
            values = {**MODELS[wb.model].phase_power(3, reading, self._owner_power(wb)), **values}
            restored = True
        else:
            restored = False
        sent = await self._write(wb, live, values, "start" if on else "stop", on, reason, safe=not on and started)
        if sent and restored and not dry:
            self._own(wb, reading, phases=None)  # only once the owner's power is back: else known after a restart
        if sent:  # also a stop sent in test mode (safe); a failed start keeps the note: the wallbox is asked again
            self._note_stop(wb, not on)

    async def step(self, wb: NativeWallbox, available: float, now: float | None = None) -> float:
        """One check of a wallbox; available: surplus for it, its own charging included.
        Returns the power it is meant to charge with (for a simulated control: the planned power, #440)."""
        now = time.time() if now is None else now
        if key_missing(wb):
            if wb.id in self.live:
                self.live[wb.id].above_limit = None
            return 0.0  # its key has to be entered again: neither read nor controlled
        live = self.live.setdefault(wb.id, Live())
        live.above_limit = None  # set again below while it still holds: no note left over from an earlier check
        reading = self._fresh(live, now)
        sim = simulated(wb)
        if read_only(wb) and not sim:
            return reading.power_w if reading else 0.0  # only shown: nothing to let go of, nothing to decide
        if wb.mode == "manual":
            if sim:
                self._sim_release(wb, live, "Lademodus „von Hand“", now)
            else:
                # the owner takes over; a charger whose watchdog would charge on unsupervised at its fallback current
                # gets a charge OpenAmpere started stopped (#465)
                await self.release(wb, "Lademodus „von Hand“", stop_started=real(wb))
            return reading.power_w if reading else 0.0
        if reading is None:
            if sim:
                live.plan.state = "unknown"  # the plan stays: it goes on once the charger answers again
            return 0.0  # not reachable: nothing to decide, the wallbox keeps what it does
        if real(wb) and reading.switching_phases and not reading.charging:
            # a charge while the charger switches phases (status 9, little or no power for a moment): running, so no
            # start is sent in the middle of it and the heartbeat goes on (#478). Only status 9: a car at 0 W on
            # status 3 (full, its own timer) does not charge, and nothing is written to it
            reading = replace(reading, charging=True)
        if real(wb) and self.runtime.config.control.dry_run and self._owned().get(wb.id, {}).get("started"):
            # test mode while a charge OpenAmpere started goes on: nothing keeps its watchdog alive, so it is stopped
            # and let go of (the safe direction, sent in test mode too)
            await self.release(wb, "Der Testmodus ist eingeschaltet, deshalb stoppt OpenAmpere das Laden und gibt die "
                                   "Wallbox ab.")
            return reading.power_w
        if real(wb) and now - live.unprepared_at < PREPARE_AGAIN_S:
            # it did not take the fallback current: not controlled for a while (#465); a charge OpenAmpere started is
            # stopped and let go of, since its watchdog would fall back to an unknown current (the stop skips the check)
            if self._owned().get(wb.id, {}).get("started") or self._capped_by_us(wb, live):
                await self.release(wb, "Die Wallbox hat den Ersatzstrom von 6 A nicht übernommen, deshalb stoppt "
                                       "OpenAmpere das Laden und gibt die Wallbox ab.")
            return reading.power_w
        if real(wb) and reading.work_mode not in (None, "controlled"):
            # start and stop work only in the charger's work mode "controlled" (#465): the app asks for it. Changed
            # (e.g. in the FoxESS app) during a charge OpenAmpere started: stopped and let go of, nothing would keep
            # its watchdog alive
            if self._owned().get(wb.id, {}).get("started") or self._capped_by_us(wb, live):
                await self.release(wb, "Der Betriebsmodus der Wallbox ist nicht mehr „Gesteuert“, deshalb gibt "
                                       "OpenAmpere die Wallbox ab.")
            return reading.power_w
        if not reading.connected:
            if sim:
                self._sim_flush(wb, live.plan, now, force=True)
                live.plan = Plan(state="no_car")  # unplugged: a planned charge ends by itself, nothing to stop
                return 0.0
            live.want_on, live.short_since = 0, None
            live.start_sent = float("-inf")
            live.setpoint = live.limit_a = live.phases_set = None  # unplugged: all asked again (#465, #478)
            live.planned.pop("start", None)
            self._note_stop(wb, False)
            return 0.0
        if reading.charging and not sim and now - live.stop_sent > STOP_SLACK_S:
            self._note_stop(wb, False)  # charging again, not only a read from before the stop showed up
        plan = live.plan if sim else None
        if plan is not None:
            if not plan.synced:  # a car plugged in, or a simulated mode chosen: from what the charger does now
                plan.synced, plan.on, plan.started = True, reading.charging, False
                plan.current_a, plan.phases = None, (reading.active_phases or None) if reading.charging else None
            if plan.on and reading.state == "finished":
                self._sim_flush(wb, plan, now, force=True)
                plan.on, plan.started = False, False  # the car is full: the charger stops by itself
            self._sim_flush(wb, plan, now)  # changes collected earlier, once SIM_LOG_EVERY_S is over
            reading = plan.reading(reading)
        ctl = plan if plan is not None else live  # the timers of the decision: the plan's in a simulation
        switching = plan is None and self.switches(wb, reading)
        if plan is None and not switching and real(wb) and reading.charging and self._cap_on_charger(wb, live, reading) \
                and not self.runtime.config.control.dry_run and now - live.restore_at >= PREPARE_AGAIN_S:
            # automatic switching was turned off during a charge OpenAmpere capped at one phase: the owner's power
            # back, then 0x3002 is left alone (#478). The heartbeat stops writing the cap either way; if the charger
            # does not take it, the stored cap stays (the release lifts it) and this is tried again after a while
            live.restore_at, live.phases_set = now, None
            restore = MODELS[wb.model].phase_power(3, reading, self._owner_power(wb))
            if restore and await self._write(wb, live, restore, "phases", {"phases": reading.installed_phases},
                                             "automatische Umschaltung der Wallbox ausgeschaltet"):
                self._own(wb, reading, phases=None)
        if plan is not None:
            phases = self._sim_phases(wb, plan, reading, available, now)
        elif switching:
            # "on" while OpenAmpere's phases hold (cleared with every stop and unplug): the switch interval also holds
            # while the charger switches (status 9, low power)
            phases = self._phases(wb, reading, available, now, live.phases_set is not None or reading.charging,
                                  live.phases_set or reading.active_phases or None, live.phases_at)
        else:
            phases = reading.phases()
        if live.limit_a is not None and now - live.limit_at >= LIMIT_AGAIN_S:
            live.limit_a = None  # ask again for the current the mode wants
        mode_a = wb.mode_current_a.get(wb.mode, wb.max_current_a)
        owner = min(wb.max_current_a, reading.max_current_a or wb.max_current_a, mode_a)
        # what the owner has to change: the wallbox's own maximum (in the manufacturer's app; first on a tie, it cannot
        # be changed in OpenAmpere), the mode's current or the highest current in OpenAmpere
        source = "wallbox" if reading.max_current_a and reading.max_current_a <= min(wb.max_current_a, mode_a) \
            else "mode" if mode_a < wb.max_current_a else "app"
        limit = min(owner, live.limit_a or owner)
        # no step at or below the owner's highest current (the limit of the socket): no charge at all, never the
        # lowest step above it (#481). Only below the lower current the charger kept itself is its lowest step used
        above = None if any(s <= owner for s in reading.steps_a) else (min(reading.steps_a), owner, source)
        live.above_limit = above if wb.mode != "off" else None
        steps = [s for s in reading.steps_a if s <= limit] or [min(reading.steps_a)]
        if (plan is not None or switching) and phases < reading.installed_phases:
            # one phase of a three-phase charger: only up to just below its lowest power on three phases, above that
            # it would switch to three phases
            three = min(reading.steps_a) * VOLTAGE * reading.installed_phases
            steps = [s for s in steps if s * VOLTAGE * phases < three] or steps[:1]
        lowest = steps[0] * VOLTAGE * phases
        fits = [s for s in steps if s * VOLTAGE * phases <= available - (0 if reading.charging else MARGIN_W)]

        async def start(on: bool, why: str) -> None:
            if plan is not None:
                self._sim_start(wb, plan, reading, on, phases, why, now)
            else:
                await self._start(wb, live, reading, on, why, now)

        if wb.mode == "off":
            if reading.charging:
                await start(False, "Lademodus „Aus“")
            if plan is not None:
                plan.state = "off"
            return 0.0
        if above is not None:
            # the safe direction: a running charge is stopped, none is started and no current is written (#481)
            lowest_a, highest_a, _ = above
            reason = f"niedrigster Ladestrom der Wallbox ({lowest_a} A) über dem höchsten Ladestrom ({highest_a} A)"
            if reading.charging:
                await start(False, reason)
            if plan is not None:
                plan.state = "above_limit"
            ctl.want_on, ctl.short_since = 0, None
            return 0.0
        target = fits[-1] if fits else steps[0]  # without enough surplus: the lowest step
        if wb.mode == "now":
            target, on, reason = steps[-1], True, "Lademodus „Schnell“"
        elif wb.mode == "minpv":
            on, reason = True, f"Überschuss {available:.0f} W, mindestens {lowest:.0f} W"
        elif reading.charging:
            on, reason = True, f"Überschuss {available:.0f} W"
            if fits:
                ctl.short_since = None
            else:
                ctl.short_since = now if ctl.short_since is None else ctl.short_since
                # a charge the wallbox started by itself (many start as soon as a car is plugged in) is stopped at
                # once: the waiting and minimum time protect only a charge OpenAmpere started for the sun; that one
                # goes on with the lowest step through clouds for the owner's waiting time (#402)
                started = plan.started if plan is not None else bool(self._owned().get(wb.id, {}).get("started"))
                waited = now - ctl.short_since >= wb.stop_after_min * 60 and now - ctl.since >= MIN_ON_S
                if not started or waited:
                    on, reason = False, f"zu wenig Überschuss ({available:.0f} W)"
        else:
            on, reason = False, f"Überschuss {available:.0f} W"
            if fits:
                ctl.want_on += 1
                on = ctl.want_on >= CONFIRM_TICKS and now - ctl.since >= MIN_OFF_S
            else:
                ctl.want_on = 0
        if not on:
            if reading.charging:
                await start(False, reason)
            if plan is not None:
                plan.state = "finished" if reading.state == "finished" else "waiting" if plan.want_on else "no_surplus"
            # a car about to start keeps its surplus, so a wallbox after it does not start at the same time
            return target * VOLTAGE * phases if ctl.want_on else 0.0
        if plan is not None:
            self._sim_current(wb, plan, target, phases, reason, now)
        else:
            await self._set_current(wb, live, reading, target, reason, now, phases if switching else None)
        if not reading.charging:
            await start(True, reason)
        if plan is not None:
            plan.state = "charging" if plan.on else "finished" if reading.state == "finished" else "waiting"
            return plan.power_w()
        return target * VOLTAGE * phases

    # ---- simulated control (#440): decided like a real one, only logged ---------------------------------------------

    @staticmethod
    def _sim_phases(wb: NativeWallbox, plan: Plan, reading: Reading, available: float, now: float) -> int:
        return NativeWallboxes._phases(wb, reading, available, now, plan.on, plan.phases, plan.phases_at)

    @staticmethod
    def _phases(wb: NativeWallbox, reading: Reading, available: float, now: float, on: bool, current: int | None,
                since: float) -> int:
        """The phases a charge uses, simulated (#440) or real (#478). A three-phase charger with automatic 1/3-phase
        switching follows its power setpoint (docs/devices/foxess/ac-charger.md): one phase below its lowest power on
        three phases, three from there, switched at most once per its own switch interval (0x300B)."""
        installed = reading.installed_phases
        if installed < 3 or not reading.phase_switching:
            return installed
        three = min(reading.steps_a) * VOLTAGE * installed
        enough = wb.mode == "now" or available - (0 if on else MARGIN_W) >= three
        wanted = installed if enough else 1
        if not on or not current:
            return wanted  # chosen with the start
        interval = (reading.phase_switch_min or PHASE_SWITCH_MIN) * 60
        if wanted != current and now - since >= interval:
            return wanted
        return current

    def owner_power(self, wb: NativeWallbox, reading: Reading) -> float | None:
        """The owner's power setpoint (#478): stored before OpenAmpere first wrote it; otherwise as the charger reads
        now, unless that is exactly OpenAmpere's one-phase cap (a leftover of an earlier control), then its highest
        power. A lower limit of the owner is kept."""
        entry = self._owned().get(wb.id) or {}
        if "power_w" in entry:
            return entry["power_w"]
        now = reading.power_setpoint_w
        return now if now and now != ONE_PHASE_W else reading.max_power_w

    def switches(self, wb: NativeWallbox, reading: Reading) -> bool:
        """Real control chooses the phases of this charger through its power setpoint (#478): a three-phase charger with
        automatic switching on, whose owner's power allows three phases at all (otherwise 0x3002 is left alone)."""
        model = MODELS[wb.model]
        if not (real(wb) and getattr(model, "phase_power", None) and reading.phase_switching
                and reading.installed_phases >= 3):
            return False
        owner = self.owner_power(wb, reading)
        return bool(owner and owner >= model.three_phases_w)

    def _sim_log(self, wb: NativeWallbox, action: str, value, reason: str, before=None) -> None:
        """A simulated write: in the control log as not sent and marked as a simulation; never written."""
        details = {"from": {"loadpoint": wb.name, **({"value": before} if before is not None else {})},
                   "to": {"action": action, "value": value}, "simulation": True}
        try:
            self.runtime.storage.log_control("wallbox", details, True, f"Simulation, nicht gesendet: {reason}")
        except Exception as err:  # noqa: BLE001 - the simulation must go on
            log.warning("control log not written (simulation): %s", err)

    def _sim_current(self, wb: NativeWallbox, plan: Plan, amps: int, phases: int, reason: str, now: float) -> None:
        """Like _set_current(): up at most every RAISE_EVERY_S, down right away. While the plan charges a change is
        collected and logged at most every SIM_LOG_EVERY_S (_sim_flush); a planned start says the current it starts
        with."""
        if plan.current_a == amps and plan.phases == phases:
            return
        if plan.on and plan.current_a is not None and plan.phases and amps * phases > plan.current_a * plan.phases \
                and now - plan.current_at < RAISE_EVERY_S:
            return
        before = plan.current_a
        if plan.on and plan.phases and phases != plan.phases:
            plan.phases_at = now
        plan.current_a, plan.phases, plan.current_at = amps, phases, now
        if plan.on:
            seen = [a for a in (before, amps) if a is not None]
            if plan.pending:
                seen += [plan.pending["low_a"], plan.pending["high_a"]]
            plan.pending = {"low_a": min(seen), "high_a": max(seen), "reason": reason}
            self._sim_flush(wb, plan, now)

    def _sim_flush(self, wb: NativeWallbox, plan: Plan, now: float, *, force: bool = False) -> None:
        """The collected changes of the current as one entry: the current now and the range since the last entry.
        At most every SIM_LOG_EVERY_S, so that a simulation (which runs even with the master switch off) does not
        bury real changes in the control log; force: before a planned stop or the end of the plan, so that no change
        is lost. Nothing when nothing changed."""
        pending = plan.pending
        if not pending or not (force or now - plan.logged_at >= SIM_LOG_EVERY_S):
            return
        value = {"current_a": plan.current_a, "phases": plan.phases, "low_a": pending["low_a"],
                 "high_a": pending["high_a"]}
        if plan.logged_at != float("-inf"):  # since the last entry of this plan
            value["minutes"] = max(1, round((now - plan.logged_at) / 60))
        self._sim_log(wb, "current", value, pending["reason"])
        plan.pending, plan.logged_at = None, now

    def _sim_start(self, wb: NativeWallbox, plan: Plan, reading: Reading, on: bool, phases: int, reason: str,
                   now: float) -> None:
        """Like _start(): a planned start or stop, always logged (once); a stop after the changes collected so far."""
        if plan.on == on or (on and reading.state == "finished"):
            return  # a full car does not start
        if not on:
            self._sim_flush(wb, plan, now, force=True)
        plan.on, plan.started = on, on
        plan.since, plan.want_on, plan.short_since, plan.logged_at = now, 0, None, now
        if on:
            plan.phases, plan.phases_at = phases, now
            self._sim_log(wb, "start", {"current_a": plan.current_a, "phases": phases}, reason)
        else:
            self._sim_log(wb, "stop", False, reason)

    def _sim_release(self, wb: NativeWallbox, live: Live, reason: str, now: float | None = None) -> None:
        """The simulation ends: a charge it started would be stopped explicitly, as real control would do when it lets
        go (#318); a charge the charger started by itself would be left alone. The next simulation starts afresh."""
        plan = live.plan
        self._sim_flush(wb, plan, time.time() if now is None else now, force=True)
        if plan.on and plan.started:
            self._sim_log(wb, "stop", False, f"{reason}, OpenAmpere gäbe die Wallbox ab")
        live.plan = Plan()

    async def release(self, wb: NativeWallbox, reason: str, *, stop_started: bool = True,
                      live: Live | None = None) -> bool:
        """Lets go of a wallbox: the owner's current back, and a charge OpenAmpere started stopped (stop_started).
        Sent also with the master switch off and in test mode, it is the safe direction. True when done."""
        entry = self._owned().get(wb.id)
        if not entry:
            return True
        if read_only(wb):  # never written, so never owned: nothing to put back
            self._disown(wb.id)
            return True
        if entry.get("lift_tried") is not None and time.time() - entry["lift_tried"] < PREPARE_AGAIN_S:
            return False  # a one-phase cap that did not go back (#478): not done, the caller tries again later
        live = live or self.live.setdefault(wb.id, Live())
        model = MODELS[wb.model]
        now = time.time()
        if model.protocol == "modbus" and now >= live.retry_at and now - live.updated > 3:
            # whether it charges now: a start sent since the last poll counts (#465); not again right after a read, and
            # not before its retry time when it does not answer
            await self.read(wb, live)
        reading = self._fresh(live, time.time())
        if reading is None:
            return False  # not reachable: again when it answers
        values: dict = {}
        # a charger whose watchdog charges on unsupervised (#465) is stopped as soon as a car is connected: right after
        # the start it may still report "starting" or less than the power that counts as charging
        unsupervised = bool(getattr(model, "heartbeat_s", None))
        stop = stop_started and entry.get("started") and (reading.charging or unsupervised and reading.connected)
        if stop:
            values.update(model.start(False))
            live.stop_sent = time.time()
        owner = entry.get("current_a")
        # a wallbox that does not report its current (FoxESS, #465) forgets it outside a charge, and a current written
        # after a stop would start it again: only while it charges, and written before the stop (_write_modbus)
        quiet = reading.set_current_a is None and model.protocol == "modbus"
        if isinstance(owner, int) and owner != reading.set_current_a and (reading.charging or not quiet):
            values.update(model.set_current(owner))
        restore = bool(getattr(model, "phase_power", None)) and self._cap_on_charger(wb, live, reading)
        entry = self._owned().get(wb.id) or entry  # without a forgotten cap
        if restore:
            # not left capped at one phase by OpenAmpere, also after a restart (stored): the owner's power back (#478),
            # written before a stop; a power limit the owner set stays as it is. With a car connected that does not
            # charge, a stop follows, so the setpoint cannot start a paused charge again; without a car nothing can
            values.update(model.phase_power(3, reading, entry.get("power_w")))
            # a charge switching phases (status 9) or just starting counts as running: no stop for it
            running = reading.charging or reading.switching_phases or reading.state == "waiting"
            if reading.connected and not running:
                values.update(model.start(False))
                live.stop_sent = time.time()
        written = not values or await self._write(wb, live, values, "release", owner, reason, safe=True)
        if not written and live.online is False:
            return False
        if restore and not written:
            # the owner's power did not read back (e.g. the charger takes no setpoint outside "controlled"): a note of
            # the cap is kept, so the next release or control tries again; the rest is let go of
            tries = int(entry.get("lift_tries") or 0) + 1
            if tries >= LIFT_TRIES:
                # it answers but never takes the power back (e.g. outside "controlled"): the owner has to set it; said
                # once in the control log, then OpenAmpere lets go for good
                self._log(wb, "release", None, False, "Die Wallbox hat ihre frühere Ladeleistung nicht wieder "
                          "angenommen. Stelle sie in der App „Fox Switch“ selbst wieder ein.")
                self._disown(wb.id)
                if (stop or entry.get("stopped")) and wb.id in {w.id for w in self.enabled()}:
                    self._keep_stop(wb.id, max(live.stop_sent, 0.0))  # OpenAmpere's stop still counts (#454, #456)
                live.want_on, live.short_since, live.limit_a, live.phases_set = 0, None, None, None
                return True
            owned = self._owned()
            # OpenAmpere's own stop stays recorded with it (#454, #456): a "finished" charger after it is no full car
            owned[wb.id] = {"current_a": None, "started": False, "phases": 1, "power_w": entry.get("power_w"),
                            "lift_tries": tries,
                            "stopped": bool(stop or entry.get("stopped")
                                            or model.start(False).items() <= values.items()),
                            "lift_tried": time.time(), "wallbox": entry.get("wallbox") or self._sealed(asdict(wb))}
            try:
                self.runtime.storage.set_meta(OWNED, owned)
            except Exception as err:  # noqa: BLE001 - e.g. a full disk: letting go (also on shutdown) goes on
                log.warning("could not remember the power cap of the wallbox %s: %s", wb.name, err)
            live.want_on, live.short_since, live.limit_a = 0, None, None
            return False  # not done: retire() and the next release try again
        self._disown(wb.id)
        if (stop or entry.get("stopped")) and wb.id in {w.id for w in self.enabled()}:
            # a removed or switched-off wallbox is not read, so nothing would clear the note: it keeps none
            self._keep_stop(wb.id, max(live.stop_sent, 0.0))
        live.want_on, live.short_since, live.limit_a, live.phases_set = 0, None, None, None
        live.planned.clear()
        return True

    async def release_all(self, reason: str) -> None:
        for live in self.live.values():
            live.above_limit = None  # nothing controlled (e.g. the master switch off): step() does not run to clear it
        await asyncio.gather(*(self.release(wb, reason) for wb in self.wallboxes))

    async def retire(self, now: float | None = None) -> None:
        """Removed, switched off or changed wallboxes OpenAmpere controlled: let go of them once they answer, with
        the address and key they were controlled with; given up after a day without an answer."""
        await self.resume_paused()
        now = time.time() if now is None else now
        owned = self._owned()
        for wb_id, wb in list(self._retired.items()):
            live = self._retired_live.setdefault(wb_id, Live(offline_since=now))
            if wb_id not in owned:
                self._retired.pop(wb_id, None)
                self._retired_live.pop(wb_id, None)
                continue
            if self._fresh(live, now) is None and now >= live.retry_at and not key_missing(wb):
                await self.read(wb, live)
            if self._fresh(live, now) is not None:
                done = await self.release(wb, "Wallbox entfernt, ausgeschaltet oder geändert", live=live)
            elif live.offline_since and now - live.offline_since > GIVE_UP_S:
                self._log(wb, "release", None, False, "seit einem Tag nicht erreichbar, OpenAmpere gibt sie ab")
                self._disown(wb_id)
                done = True
            else:
                done = False
            if done:
                self._retired.pop(wb_id, None)
                self._retired_live.pop(wb_id, None)

    def restore(self) -> None:
        """After a restart: wallboxes OpenAmpere controlled that are no longer set up (or switched off) are let go
        of, too."""
        if self._restored:
            return
        self._restored = True
        current = {wb.id for wb in self.enabled()}
        for wb_id, entry in self._owned().items():
            if wb_id in current or wb_id in self._retired or not isinstance(entry, dict):
                continue
            try:  # checked like a stored wallbox: never written to at an address the app would refuse
                self._retired[wb_id] = self._checked_wallbox({**(entry.get("wallbox") or {}), "id": wb_id})
            except (ValueError, AttributeError, TypeError) as err:
                log.warning("wallbox OpenAmpere controlled not let go of: %s", err)

    # ---- view --------------------------------------------------------------------

    def view(self, now: float | None = None, *, hide_device_id: bool = False) -> dict:
        """Never the local key; without a login not the device ID either."""
        now = time.time() if now is None else now
        items = []
        for wb in self.wallboxes:
            live = self.live.get(wb.id) or Live()
            reading = self.fresh(wb, now)
            items.append({
                **{k: v for k, v in asdict(wb).items() if k != "local_key"}, "local_key_set": not key_missing(wb),
                **({"device_id": None} if hide_device_id else {}),
                "label": MODELS[wb.model].label, "read_only": read_only(wb),
                "modes": list(MODELS[wb.model].modes),
                "online": live.online, "offline_since": live.offline_since if live.online is False else None,
                "updated": live.updated or None, "error": live.error,
                "reading": None if reading is None else {k: v for k, v in asdict(reading).items()
                                                         if k != "lifetime_kwh"},
                # not while only a note of a one-phase cap waits to be lifted (#478)
                "controlled": wb.id in self._owned() and not self._owned()[wb.id].get("lift_tried"),
                "simulated": simulated(wb),
                "controllable": bool(getattr(MODELS[wb.model], "controllable", False)),  # real control on request
                # real control held back because the charger did not take the fallback current (#465)
                "not_prepared": real(wb) and now - live.unprepared_at < PREPARE_AGAIN_S,
                # no current step fits the owner's highest current: not charged (#481)
                "above_limit": None if live.above_limit is None or reading is None else {
                    "lowest_a": live.above_limit[0], "limit_a": live.above_limit[1], "source": live.above_limit[2]},
                "work_modes": list(getattr(MODELS[wb.model], "work_modes", None) or ()),  # settable (#464)
                # a stored current limit and a restart, each written once on request (#671)
                "user_limit": getattr(MODELS[wb.model], "user_limit_register", None) is not None,
                "restart": getattr(MODELS[wb.model], "restart_register", None) is not None,
                "phases": getattr(MODELS[wb.model], "phases_register", None) is not None,
                "simulation": self._plan_view(live.plan) if self.simulates(wb) else None,
            })
        return {"wallboxes": items, "models": [model_info(m) for m in MODELS.values()],
                "max": MAX_WALLBOXES, "search": not ha_app.active()}

    def report(self) -> list[dict]:
        """For the diagnostics report: no address, device ID, key or energy counter."""
        out = []
        for wb in self.wallboxes:
            live = self.live.get(wb.id) or Live()
            reading = live.reading
            out.append({"model": wb.model, "mode": wb.mode, "enabled": wb.enabled, "local_key_set": not key_missing(wb),
                        "online": live.online,
                        "offline_min": round((time.time() - live.offline_since) / 60) if live.online is False else None,
                        "failures": live.failures, "with_device_id": bool(wb.device_id),
                        **({"port": wb.port, "unit": wb.unit} if wb.port is not None else {}),
                        "reading": None if reading is None else {
                            k: v for k, v in asdict(reading).items() if k not in ("lifetime_kwh", "session_kwh")},
                        **({"simulation": self._plan_view(live.plan)} if self.simulates(wb) else {})})
        return out

    @staticmethod
    def _plan_view(plan: Plan) -> dict:
        """What a simulated control would do now (#440), for the app and the report."""
        return {"state": plan.state, "current_a": plan.current_a if plan.on else None,
                "phases": plan.phases if plan.on else None, "power_w": round(plan.power_w())}


def model_info(model) -> dict:
    """A model for the setup in the app: what it needs (a local key, or port and unit id) and what it offers."""
    return {"key": model.key, "label": model.label, "protocol": model.protocol, "read_only": model.read_only,
            "controllable": bool(getattr(model, "controllable", False)),  # real control once the owner agrees (#465)
            "simulated": model.simulated, "modes": list(model.modes), "sold_by": list(getattr(model, "sold_by", ())),
            **({"port": model.port, "unit": model.unit} if model.protocol == "modbus" else {})}


def report_markdown(wallbox: dict) -> list[str]:
    """One wallbox in the diagnostics report as text for an issue (German, like the rest of the report)."""
    reachable = {True: "ja", False: f"nein, seit {wallbox.get('offline_min')} Minuten", None: "noch nicht gefragt"}
    lines = [f"- Modell: {wallbox['model']}, Lademodus: {wallbox['mode']}, eingeschaltet: "
             f"{'ja' if wallbox['enabled'] else 'nein'}, Geräte-ID eingetragen: "
             f"{'ja' if wallbox['with_device_id'] else 'nein'}"
             + (f", Port {wallbox['port']}, Geräteadresse {wallbox['unit']}" if wallbox.get("port") else "")
             + ("" if wallbox.get("local_key_set", True) else ", Local Key: nicht lesbar, neu eintragen"),
             f"- Erreichbar: {reachable.get(wallbox['online'], wallbox['online'])}, Fehlversuche: {wallbox['failures']}"]
    reading = wallbox.get("reading")
    if reading:
        lines.append("- Zuletzt gelesen: " + ", ".join(f"{k} {v}" for k, v in reading.items() if v is not None))
    plan = wallbox.get("simulation")
    if plan:
        lines.append("- Simulation (nichts geschrieben): " + ", ".join(f"{k} {v}" for k, v in plan.items()
                                                                      if v is not None))
    return lines
