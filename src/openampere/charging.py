# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Charging the battery from the grid when electricity is cheap (dynamic tariff) or in a fixed time window.

Safety rules:
- Only through the inverter's remote control with a short watchdog timeout. If OpenAmpere stops, the
  inverter returns to its normal mode by itself after REMOTE_TIMEOUT_S. Nothing is stored permanently.
  SAJ has no such remote control: a short charge slot that OpenAmpere extends ends by itself instead (#377).
- The watchdog may leave the remote control switched on (#141): OpenAmpere remembers in storage that it switched
  it on and switches it off until that worked, also after a restart or a new connection.
- The inverter may bring back OpenAmpere's values after its own restart (#143): for a few minutes after every new
  connection, they are switched off again while OpenAmpere does not charge.
- Needs the control switch, respects the test mode and logs every start and stop.
- Verifies after the first commands that the battery really charges; otherwise it stops and reports
  (the sign of the remote power command is not verified on every device yet).
- Never discharges into the grid: it only charges; afterwards the inverter runs as before.
- FoxESS: the setpoint targets the battery where the inverter has the newer layout of 46001, otherwise the AC side
  as before, where PV is curtailed once the battery takes no more; the control log says so once per charge (#509).
- Holding the battery (#702): in the time window, once the target is reached, the owner may have the battery held
  until the window ends instead of discharging into the house: the same remote control with 0 W and the same
  watchdog, only on a device whose remote control targets the battery's power (FoxESS with the target battery,
  `holds_battery`). The house then takes from the grid, and the battery takes no PV either. Released at the end of the
  window like a charge.
- Holding while electricity is cheap (#725): with a dynamic tariff the owner may set a price up to which the battery
  does not discharge into the house, by the same 0 W command. Only while the battery would discharge: as soon as PV
  covers the house it is let go, so it takes the sun's surplus (an export limit would curtail PV during the hold), and
  held again only after a pause (HOLD_PAUSE_S).
- Several inverters (#619): every battery that OpenAmpere may control is charged by a GridCharging of its own, with
  the same rules and a remote command of its own (REMOTE_COMMAND for the first inverter, REMOTE_COMMANDS_EXTRA by id
  for the others). The charging power and battery size of the settings are those of all batteries together, shared
  by the size of each battery (equally while one is unknown). Charging them together keeps one battery from
  discharging into the other one while it is charged.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from .control import LOW_RESERVE_MIN, check_limits, control_lock
from .drivers.modbus import ModbusIllegalError, friendly_error
from .runtime import Runtime
from .storage import QUARTER

log = logging.getLogger(__name__)

REMOTE_TIMEOUT_S = 180  # the inverter's watchdog: without a new command it ends remote control by itself
CHARGE_SIGN = -1  # remote power: negative = battery charges (verify on site, see diagnostics)
EFFICIENCY = 0.92
VERIFY_AFTER_S = 90  # the battery must be charging this long after the first command (checked once per session)
# a battery that starts at its reserve may have switched itself off there and need longer to wake up (SAJ, #666)
VERIFY_AT_RESERVE_S = 600
AT_RESERVE = 5  # % above the reserve that still counts as "at the reserve" for the longer wait
NEAR_LIMIT = 5  # % below the inverter's own charge limit: no charging there is not an error (full, tapering, #218)
RESTART_BELOW = 5  # % below the level where the battery took no more: grid charging tries again
LIMIT_READ_S = 600  # the inverter's charge limit is read at most this often (#242)
MIN_CHARGE_W = 200
SECTION_14A_W = 4200  # with grid.section_14a: all batteries together never charge from the grid with more (#834)
HOLD_MARGIN_W = 200  # #725: held only while the battery discharges more than this
# #725: let go once PV covers the house but for this; with zero feed-in or an export limit the inverter curtails PV to
# the house load during the hold, so a surplus above it would never show
HOLD_COVERED_W = 50
HOLD_PAUSE_S = 300  # #725: after PV let the battery go, not held again before this pause
REMOTE_COMMAND = "remote_command"  # meta: OpenAmpere's last remote command and when it ended it (#135, #141)
REMOTE_COMMANDS_EXTRA = "remote_command_extra"  # meta: the same for each further inverter, by its id (#619)
NOT_CHARGING = "grid_charging_failed"  # meta: what was seen when a battery did not charge, by inverter (#801)
REPORT_WITHIN_S = 5  # the inverter gets this long to tell what it does before charging is switched off
AFTER_CONNECT_S = 600  # after a new connection, look this long for OpenAmpere's values brought back by the inverter
STARTED = "Laden gestartet"  # start of the result logged when charging starts, see tick()
# meta of 0.23.1, which raised the backup reserve for grid charging (#315, rolled back in #320): a reserve still raised
# is set back, and what it had learned is removed
RAISED_RESERVE = "grid_charging_reserve"
STOPS_AT_RESERVE = "grid_charging_stops_at_reserve"


@dataclass
class ChargingSettings:
    enabled: bool = False
    mode: str = "cheapest"  # cheapest (dynamic tariff) | window (fixed times, e.g. a night tariff)
    target_soc: int = 80
    # times of day in hours, in quarter hours (#732): 22.25 is 22:15; whole hours stay int (settings before #732)
    ready_by: float = 6  # cheapest: full by this time
    window_start: float = 22  # window: charge between these times
    window_end: float = 6
    max_price_ct: float | None = None  # cheapest: never charge above this price
    power_w: int = 3000
    battery_kwh: float = 10.0
    legal_confirmed: bool = False
    hold_in_window: bool = False  # window: after the target, hold the battery until the window ends (#702)
    hold_below_ct: float | None = None  # cheapest: do not discharge while electricity costs at most this (#725)
    # cheapest with a maximum price: charge in every quarter hour at or below it, not only the cheapest needed (#749)
    every_below_max: bool = False


def _time_of_day(value) -> float:
    """A time of day in hours from the settings; a quarter hour as a fraction (#732), a whole hour as int."""
    if isinstance(value, bool):
        raise ValueError
    hours = float(value)
    if not math.isfinite(hours):
        raise ValueError
    return int(hours) if hours.is_integer() else hours


def clock(hours: float) -> str:
    """A time of day for messages: "22" for a whole hour (as before #732), "22:15" for a quarter hour."""
    minutes = round(hours * 60)
    return str(minutes // 60) if minutes % 60 == 0 else f"{minutes // 60}:{minutes % 60:02d}"


def validate(raw: dict, rated_w: int | None, battery_max_w: int | None = None) -> ChargingSettings:
    try:
        s = ChargingSettings(**{**asdict(ChargingSettings()), **raw})
        s.target_soc = int(s.target_soc)
        s.ready_by, s.window_start, s.window_end = (_time_of_day(v) for v in (s.ready_by, s.window_start, s.window_end))
        s.power_w, s.battery_kwh = int(s.power_w), float(s.battery_kwh)
        s.max_price_ct = None if s.max_price_ct in (None, "") else float(s.max_price_ct)
        s.hold_below_ct = None if s.hold_below_ct in (None, "") else float(s.hold_below_ct)
        # only real yes/no: "false" as text must not switch grid charging on (#242)
        if not all(isinstance(v, bool) for v in (s.enabled, s.legal_confirmed, s.hold_in_window, s.every_below_max)):
            raise ValueError
        # NaN or Infinity in the JSON: a maximum price of NaN would never match and Infinity none at all (#351)
        if not math.isfinite(s.battery_kwh) or any(v is not None and not math.isfinite(v)
                                                    for v in (s.max_price_ct, s.hold_below_ct)):
            raise ValueError
    except (TypeError, ValueError, OverflowError):  # OverflowError: Infinity in the JSON
        raise ValueError("Ungültige Einstellungen für das Laden aus dem Netz.") from None
    if s.mode not in ("cheapest", "window"):
        raise ValueError("Unbekannte Lade-Art.")
    if not 20 <= s.target_soc <= 100:
        raise ValueError("Das Ladeziel muss zwischen 20 und 100 % liegen.")
    if not all(0 <= h < 24 and float(h * 4).is_integer() for h in (s.ready_by, s.window_start, s.window_end)):
        raise ValueError("Uhrzeiten bitte in Viertelstunden von 0:00 bis 23:45 angeben.")
    if s.hold_below_ct is not None and not -50 <= s.hold_below_ct <= 100:
        raise ValueError("Den Preis zum Halten des Speichers bitte zwischen -50 und 100 ct angeben.")
    if not 0.5 <= s.battery_kwh <= 200:
        raise ValueError("Die Speichergröße muss zwischen 0,5 und 200 kWh liegen.")
    # the battery may allow less than the inverter: small batteries charge slower (#23)
    limit = min(w for w in (rated_w or 15_000, battery_max_w or 15_000))
    if not MIN_CHARGE_W <= s.power_w <= limit:
        raise ValueError(f"Die Ladeleistung muss zwischen {MIN_CHARGE_W} und {limit} W liegen"
                         + (" (zulässige Ladeleistung des Speichers)." if battery_max_w and battery_max_w < (rated_w or 15_000) else "."))
    if s.enabled and not s.legal_confirmed:
        raise ValueError("Bitte zuerst die rechtlichen Hinweise bestätigen.")
    return s


def chargeable(runtime: Runtime) -> list:
    """The further inverters whose battery OpenAmpere charges as well (#619): one with a battery that is not part of
    the first one's (a parallel system charges through the first one) and that may be controlled, as far as known."""
    return [e for e in runtime.collector.extras
            if e.has_battery and not e.entry.in_first and (e.device is None or e.device.supports_control)]


def battery_sizes(runtime: Runtime) -> dict | None:
    """The size (kWh) of each battery charged, by ExtraCollector (None for the first one), when every one is entered;
    None with one inverter or while one size is unknown."""
    extras = chargeable(runtime)
    sizes = {None: runtime.config.inverter.capacity_kwh, **{id(e): e.entry.capacity_kwh for e in extras}}
    return sizes if extras and all(size > 0 for size in sizes.values()) else None


def battery_share(runtime: Runtime, source=None) -> float:
    """The part of the charging power and battery size of the settings for one battery: by the size of each battery
    that is charged, equally while one size is unknown; 1 with one inverter."""
    extras = chargeable(runtime)
    if not extras:
        return 1.0
    sizes = {None: runtime.config.inverter.capacity_kwh, **{id(e): e.entry.capacity_kwh for e in extras}}
    mine = sizes.get(None if source is None else id(source))
    if mine is None:  # not charged (any more)
        return 0.0
    if all(size > 0 for size in sizes.values()):
        return mine / sum(sizes.values())
    return 1 / len(sizes)


def charge_step(collector) -> float:
    """The step (W) in which a device takes the charging power, rounded up to the next one (SAJ); 1 for all others."""
    return getattr(collector.driver, "charge_step_w", None) or 1


def section_14a_share(runtime: Runtime, source=None) -> int:
    """This battery's part (W) of the 4.2 kW of § 14a EnWG, in whole steps of its device. A battery whose part is below
    the smallest power a command may have still charges with that one, so what it then really takes is set aside and the
    others share the rest: together they stay within the limit."""
    batteries = {None if s is None else id(s): (battery_share(runtime, s), charge_step(s or runtime.collector))
                 for s in (None, *chargeable(runtime))}
    mine = None if source is None else id(source)
    left = float(SECTION_14A_W)
    while mine in batteries:
        total = sum(share for share, _ in batteries.values())
        parts = {key: math.floor(math.floor(left * share / total / step) * step) if total else 0
                 for key, (share, step) in batteries.items()}
        small = [key for key, part in parts.items() if part < MIN_CHARGE_W]
        if not small:
            return parts[mine]
        for key in small:
            _, step = batteries.pop(key)
            left -= math.ceil(MIN_CHARGE_W / step) * step
    return MIN_CHARGE_W


def command_of(runtime: Runtime, source=None) -> dict:
    """OpenAmpere's last remote command to the first inverter, or to a further one (source: its ExtraCollector)."""
    if source is None:
        return runtime.storage.get_meta(REMOTE_COMMAND) or {}
    commands = runtime.storage.get_meta(REMOTE_COMMANDS_EXTRA)
    command = commands.get(source.entry.id) if isinstance(commands, dict) else None
    return command if isinstance(command, dict) else {}


def set_command_of(runtime: Runtime, command: dict, source=None) -> None:
    if source is None:
        runtime.storage.set_meta(REMOTE_COMMAND, command)
        return
    commands = runtime.storage.get_meta(REMOTE_COMMANDS_EXTRA)
    commands = dict(commands) if isinstance(commands, dict) else {}
    commands[source.entry.id] = command
    runtime.storage.set_meta(REMOTE_COMMANDS_EXTRA, commands)


class GridCharging:
    """Grid charging of one battery: the first inverter's, or a further one's (source: its ExtraCollector, #619)."""

    def __init__(self, runtime: Runtime, source=None) -> None:
        self.runtime = runtime
        self.source = source
        self.active = False  # remote control currently commanded by us
        self.holding = False  # remote control with 0 W: the battery held until the window ends (#702)
        self.hold_kind: str | None = None  # why it is held: "window" (#702) or "price" (#725)
        self._hold_pause_until = 0.0  # #725: let go for a PV surplus, not held by price again before this time
        self.started_at: float | None = None
        self.start_soc: float | None = None
        self.last_error: str | None = None
        self.verified = False  # the battery charged after the start of this session
        self._charged_quarter: int | None = None  # the last quarter hour in which the battery was charged, see plan()
        self._at_reserve: bool | None = None  # at the reserve at the first check: waits longer (#666)
        self.full_at_soc: float | None = None  # state of charge at which the battery took no more
        self._reached_target: float | None = None  # the target (%) the battery reached; see plan() (#700)
        self._limit: tuple[float, float] | None = None  # (read at, the inverter's charge limit in %)
        self._dry_logged_quarter: int | None = None
        self._lock = asyncio.Lock()
        self._owner: asyncio.Task | None = None
        self._wait_for_reading = False  # see tick()
        self._refused_quarter: int | None = None  # a refused command is not tried again in the same quarter
        self._target_logged: tuple | None = None  # remote control target and fallback last logged this charge (#509)
        self._restore_failed = False  # setting a reserve raised by 0.23.1 back failed: logged once, tried on every tick

    @property
    def collector(self):
        return self.source if self.source is not None else self.runtime.collector

    def _who(self) -> dict:
        """Which battery a log entry is about, once there is more than one inverter (#619)."""
        if self.source is not None:
            return {"inverter": self.source.entry.name or self.source.entry.id}
        if self.runtime.collector.extras:
            return {"inverter": self.runtime.config.inverter.name or "main"}
        return {}

    def _command(self) -> dict:
        return command_of(self.runtime, self.source)

    def take_over(self, old: GridCharging) -> None:
        """Goes on with the charge of the same battery whose collector was made again: not stopped and started."""
        for name in ("active", "holding", "hold_kind", "_hold_pause_until", "started_at", "start_soc", "last_error",
                     "verified", "full_at_soc", "_limit",
                     "_refused_quarter", "_target_logged", "_at_reserve", "_reached_target", "_charged_quarter"):
            setattr(self, name, getattr(old, name))

    def pending(self) -> bool:
        """OpenAmpere's command to this battery is not released yet."""
        command = self._command()
        return self.active or self.holding or (bool(command) and not command.get("released"))

    def _set_command(self, command: dict) -> None:
        set_command_of(self.runtime, command, self.source)

    def _mine(self, s: ChargingSettings) -> tuple[int, float]:
        """This battery's charging power (W) and size (kWh): its share of the settings, which are those of all
        batteries together (#619); never below the smallest power a command may have."""
        share = battery_share(self.runtime, self.source)
        power = round(s.power_w * share)
        device = self.collector.device
        if device is not None and device.rated_power_w:  # never more than this inverter takes
            power = min(power, device.rated_power_w)
        if self.runtime.config.grid.section_14a:
            power = min(power, section_14a_share(self.runtime, self.source))
        # the size entered for this inverter when all are known: the size on the charging page may still be the one
        # battery's from before a further inverter was added
        sizes = battery_sizes(self.runtime)
        size = sizes.get(None if self.source is None else id(self.source)) if sizes else None
        return max(MIN_CHARGE_W, power), size if size else s.battery_kwh * share

    # ---- settings ------------------------------------------------------------

    def _power_limits(self) -> tuple[int | None, int | None]:
        """The inverter's rated power (None while no device is known) and the battery's allowed charging power."""
        device = self.runtime.collector.device
        battery_max_w = round(self.runtime.config.battery.max_charge_kw * 1000) or None
        if self.runtime.collector.extras:  # all batteries together (#619): the first inverter does not limit the sum
            return None, battery_max_w
        return (device.rated_power_w if device else None), battery_max_w

    @property
    def settings(self) -> ChargingSettings:
        """Checked like a change in the app also when read: the stored values may come from a restored backup."""
        stored = self.runtime.storage.get_meta("grid_charging") or {}
        try:
            settings = validate(stored if isinstance(stored, dict) else {}, None)
        except ValueError as err:
            log.warning("stored grid charging settings ignored: %s", err)
            return ChargingSettings()  # off
        # never more than the inverter and the battery allow now: a restored backup or a lower battery limit set
        # after saving must not lead to a command above it (#351). Lowered, not refused: charging goes on.
        rated_w, battery_max_w = self._power_limits()
        limit = min(rated_w or 15_000, battery_max_w or 15_000)
        if settings.power_w > limit:
            if limit < MIN_CHARGE_W:
                log.warning("stored grid charging settings ignored: the allowed charging power is below %s W",
                            MIN_CHARGE_W)
                return ChargingSettings()  # off
            settings.power_w = limit
        return settings

    def save(self, raw: dict, source: str | None = None) -> ChargingSettings:
        """source: who asked for it if not the web app, e.g. the name of an app's access token."""
        settings = validate(raw, *self._power_limits())
        old = self.settings
        self.runtime.storage.set_meta("grid_charging", asdict(settings))
        self.full_at_soc, self._limit = None, None  # new settings: try again, read the charge limit again (#242)
        self._charged_quarter = None  # planned anew
        extra = {**({"source": source} if source else {}), **self._soc_now()}
        if old.enabled != settings.enabled:
            self.runtime.storage.log_control("grid_charging_switch", {"from": {"enabled": old.enabled},
                                                                      "to": {"enabled": settings.enabled}, **extra},
                                             False, "ok")
        # every other change too (e.g. "Laden bis" during a session), so the log explains why charging ended (#322)
        changed = {k for k, v in asdict(settings).items() if k != "enabled" and getattr(old, k) != v}
        if changed:
            self.runtime.storage.log_control("grid_charging_settings", {
                "from": {k: getattr(old, k) for k in sorted(changed)},
                "to": {k: getattr(settings, k) for k in sorted(changed)}, **extra}, False, "ok")
        return settings

    def _soc_now(self) -> dict:
        """The state of charge at the time, for the control log: it makes the entries easier to follow (#322)."""
        snap = self.collector.own  # this battery's, not the combined one (#619)
        soc = snap.battery_soc if snap else None
        return {"soc": round(soc)} if soc is not None else {}

    # ---- planning ------------------------------------------------------------

    def _deadline(self, now: float, hours: float) -> float:
        tz = self.runtime.tz
        local = datetime.fromtimestamp(now, tz)
        minutes = round(hours * 60)
        target = local.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)
        if target <= local:
            target += timedelta(days=1)
        return target.timestamp()

    def plan(self, now: float, soc: float | None, limit: float | None = None) -> dict:
        """Quarter hours in which to charge, and why. limit: the inverter's own charge limit (max SoC) in %; the
        inverter does not respect it while it is charged by remote control, so the plan stops there (#242)."""
        s = self.settings
        quarter = int(now // QUARTER * QUARTER)
        if soc is None:
            return {"quarters": [], "reason": "Ladestand unbekannt"}
        target = s.target_soc if limit is None else min(s.target_soc, limit)
        # once reached, the target counts as reached until the battery is RESTART_BELOW under it: otherwise every
        # percent the house takes starts charging again, and on SAJ every start writes the stored time slot (#700)
        if soc >= target or (self._reached_target == target and soc > target - RESTART_BELOW):
            self._reached_target = target
            if target < s.target_soc:
                reason = f"Ladegrenze des Wechselrichters ({round(target)} %) erreicht"
                return {"quarters": [], "reason": reason}
            return {"quarters": [], "reason": f"Ladeziel {s.target_soc} % erreicht"}
        self._reached_target = None
        power_w, battery_kwh = self._mine(s)
        needed_wh = (target - soc) / 100 * battery_kwh * 1000 / EFFICIENCY
        count = math.ceil(needed_wh / (power_w * QUARTER / 3600))
        if s.mode == "window":
            in_window = self._in_window(now, s.window_start, s.window_end)
            quarters = [quarter] if in_window else []
            reason = "im Ladefenster" if in_window else f"Ladefenster {clock(s.window_start)}–{clock(s.window_end)} Uhr"
            return {"quarters": quarters, "reason": reason, "needed_wh": round(needed_wh)}
        deadline = self._deadline(now, s.ready_by)
        tariff = self.runtime.tariffs.at(datetime.fromtimestamp(now, self.runtime.tz).date().isoformat())
        if tariff.kind == "fixed":
            return {"quarters": [], "reason": "Braucht einen dynamischen oder zeitvariablen Stromtarif (Mehr → Stromtarif)"}
        prices = self.runtime.tariffs.quarter_prices(quarter, deadline, self.runtime.tz)
        candidates = [(p, ts) for ts, p in prices.items()]
        if s.max_price_ct is not None:
            candidates = [c for c in candidates if c[0] <= s.max_price_ct]
        if not candidates:
            return {"quarters": [], "reason": "Keine Preise bis zum Zielzeitpunkt bekannt" if not prices
                    else "Kein Zeitraum unter deinem Höchstpreis"}
        if s.every_below_max and s.max_price_ct is not None:
            # every quarter hour cheap enough, until the target is reached (#749): uses every price valley
            chosen, reason = sorted(ts for _, ts in candidates), "jede Viertelstunde bis zu deinem Höchstpreis"
        else:
            picked = {ts for _, ts in sorted(candidates)[:count]}
            # a quarter hour that started charging is charged to its end: at the edge of needing one quarter hour less,
            # 0.1 % more in the battery ended charging and 0.1 % less started it again, every minute (#816)
            if self._charged_quarter == quarter and quarter in prices and (
                    s.max_price_ct is None or prices[quarter] <= s.max_price_ct):
                picked.add(quarter)
            chosen, reason = sorted(picked), "günstigste Viertelstunden"
        return {"quarters": chosen, "reason": reason, "needed_wh": round(needed_wh),
                "prices": {ts: round(p, 2) for p, ts in candidates if ts in chosen}}

    def _in_window(self, now: float, start: float, end: float) -> bool:
        local = datetime.fromtimestamp(now, self.runtime.tz)
        minute, start_min, end_min = local.hour * 60 + local.minute, round(start * 60), round(end * 60)
        if start_min < end_min:
            return start_min <= minute < end_min
        return minute >= start_min or minute < end_min

    # ---- execution -------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def _exclusive(self):
        """One tick or stop at a time (the watchdog, the app and the API for other apps call them): otherwise a tick
        that started before grid charging was switched off could switch the remote control on again after the
        stop. Re-entrant, so a tick can stop."""
        task = asyncio.current_task()
        if self._owner is task:
            yield
            return
        async with self._lock:
            self._owner = task
            try:
                yield
            finally:
                self._owner = None

    async def tick(self, now: float | None = None, *, wait_for_reading: bool = False) -> None:
        """wait_for_reading: only the background job. A later attempt to switch the remote control off may then wait
        for the next reading in the per-poll mode (#711); a request of the app or another app never waits for it."""
        async with self._exclusive():
            self._wait_for_reading = wait_for_reading
            try:
                await self._tick(now)
            finally:
                self._wait_for_reading = False

    async def stop(self, reason: str, *, error: bool = False, logged: bool = False) -> None:
        async with self._exclusive():
            await self._stop(reason, error=error, logged=logged)

    async def _tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        runtime, s = self.runtime, self.settings
        collector = self.collector
        snap = collector.own  # this battery's, not the combined one (#619)
        power_w = self._mine(s)[0]
        control = runtime.config.control
        device = collector.device
        allowed = (s.enabled and s.legal_confirmed and control.enabled and collector.connected
                   and device is not None and device.supports_control)
        if not allowed:
            await self.stop("Laden aus dem Netz ist aus oder die Steuerung ist nicht freigegeben")
            return
        plan = self.plan(now, snap.battery_soc if snap else None, await self._charge_limit(now))
        quarter = int(now // QUARTER * QUARTER)
        if quarter not in plan["quarters"]:
            await self._stop_or_hold(now, quarter, plan["reason"])
            return
        if self._refused_quarter == quarter:  # refused once this quarter: only switch off what may still be on
            await self.stop(self.last_error or "")
            return
        if control.dry_run:
            await self.stop("Testmodus ist an")  # also switched on during charging
            if self._dry_logged_quarter != quarter:
                self._dry_logged_quarter = quarter
                runtime.storage.log_control("grid_charging", {"from": {}, "to": {"power_w": power_w}, **self._who()},
                                            True, f"würde laden ({plan['reason']}) – Testmodus")
            return
        soc = snap.battery_soc if snap else None
        if self.full_at_soc is not None:
            if soc is None or soc > self.full_at_soc - RESTART_BELOW:
                await self._stop_or_hold(now, quarter, self._full_reason())
                return
            self.full_at_soc = None
        if self.active and not self.verified and self.started_at and now - self.started_at > VERIFY_AFTER_S and snap is not None:
            # once per session: a battery that charged and then takes less near full is fine (#218)
            # battery_power: + = discharging, - = charging
            if snap.battery_power is not None and snap.battery_power <= -MIN_CHARGE_W / 2:
                self.verified = True
            elif soc is not None and soc >= await self._upper_limit() - NEAR_LIMIT:
                # the inverter's own charge limit or a full battery, not a fault: paused, not switched off
                self.full_at_soc = soc
                await self._stop_or_hold(now, quarter, self._full_reason())
                return
            elif now - self.started_at <= VERIFY_AT_RESERVE_S and await self._waits_at_reserve(soc):
                pass  # may still be waking up at its reserve: checked again with the next tick
            else:
                await self._keep_what_was_seen(now, snap, power_w)  # before the stop puts everything back
                await self.stop("Der Speicher lädt trotz Befehl nicht – Laden abgebrochen. Bitte in der Diagnose "
                                 "prüfen (Fernsteuerung).", error=True)
                self.runtime.storage.set_meta("grid_charging", {**asdict(s), "enabled": False})
                return
        # remembered before writing: a command that half worked must be switched off as well. With it what a driver
        # needs to put the owner's settings back (SAJ charges through a stored time slot, #377), also after a restart
        # in the control lock: a work mode the owner chooses meanwhile goes into what is put back (SAJ, #493) and must
        # not be overwritten by the values this command started with
        failed: Exception | None = None
        async with control_lock(runtime):
            previous = self._command()
            restore = None if previous.get("released") else previous.get("restore")
            command = {"ts": now, "power_w": CHARGE_SIGN * power_w, "timeout_s": REMOTE_TIMEOUT_S, "released": None,
                       **({"restore": restore} if restore else {})}
            self._set_command(command)
            try:
                restore_now = await collector.driver.set_remote_power(CHARGE_SIGN * power_w, REMOTE_TIMEOUT_S,
                                                                      restore=restore)
                if restore_now and restore_now != restore:
                    self._set_command({**command, "restore": restore_now})
            except Exception as exc:  # noqa: BLE001
                failed = exc
                # what the half-written command changed, so a release after a restart puts it back as well (#491)
                try:
                    kept = collector.driver.remote_restore()
                except (AttributeError, ConnectionError):  # a driver without it, or a device not detected yet
                    kept = None
                if kept and kept != restore:
                    self._set_command({**command, "restore": kept})
        if failed is not None:
            err = friendly_error(failed)  # the technical text goes to the log, not into the app
            log.warning("grid charging command failed: %s", failed)
            # a command that half worked (e.g. remote control switched on, the power refused) must not stay on with
            # whatever power is set in the inverter: switched off at once, logged, and not repeated this quarter
            self._refused_quarter = quarter
            if not self.active:
                runtime.storage.log_control("grid_charging", {"from": {}, "to": {"power_w": power_w}, **self._who()},
                                            False, f"Befehl abgelehnt: {err}")
            self._wait_for_reading = False  # at once, also in the background job's per-poll mode (#711)
            await self.stop(f"Befehl abgelehnt: {err}", error=True)
            return
        self.holding = False  # charging again: a hold before it is over
        self._charged_quarter = quarter
        if not self.active:
            self.active, self.started_at, self.start_soc, self.last_error = True, now, snap.battery_soc if snap else None, None
            self.verified, self._target_logged, self._at_reserve = False, None, None
            runtime.storage.log_control("grid_charging", {"from": {}, "to": {"power_w": power_w,
                                                                              "target_soc": s.target_soc},
                                                          **self._soc_now(), **self._who()},
                                        False, f"Laden gestartet ({plan['reason']})")
        self._log_target(collector.driver)

    def _price_now(self, now: float) -> float | None:
        """The price of this quarter hour in ct/kWh with a dynamic or time-variable tariff, None with a fixed one."""
        tariffs, tz = self.runtime.tariffs, self.runtime.tz
        if tariffs.at(datetime.fromtimestamp(now, tz).date().isoformat()).kind == "fixed":
            return None
        return tariffs.price_at(now, tz)

    def _hold_kind(self, now: float) -> tuple[str | None, str | None]:
        """Why the battery is held now: "window" (#702), "price" (#725) or None; with None, why a hold ends (None:
        the reason of the plan)."""
        s, snap = self.settings, self.collector.own
        able = snap is not None and snap.battery_soc is not None and holds_battery(self.collector.driver)
        if s.mode == "window":
            if not self._in_window(now, s.window_start, s.window_end):
                reason = f"Ladefenster {clock(s.window_start)}–{clock(s.window_end)} Uhr zu Ende"
                return None, reason
            return ("window", None) if s.hold_in_window and able else (None, None)
        if s.hold_below_ct is None or not able:
            return None, None
        limit = _ct(s.hold_below_ct)
        if self.runtime.tariffs.at(datetime.fromtimestamp(now, self.runtime.tz).date().isoformat()).kind == "fixed":
            reason = "Braucht einen dynamischen oder zeitvariablen Stromtarif (Mehr → Stromtarif)"
            return None, reason
        price = self._price_now(now)
        if price is None:
            reason = "Für jetzt ist kein Strompreis bekannt"
            return None, reason
        if price > s.hold_below_ct:
            reason = f"Strom kostet jetzt mehr als {limit} ct"
            return None, reason
        command = self._command()
        held = self.holding or bool(command.get("hold") and not command.get("released"))  # also before a restart
        if held:
            if snap.pv_power is not None and snap.house_power is not None \
                    and snap.pv_power > snap.house_power - HOLD_COVERED_W:
                self._hold_pause_until = now + HOLD_PAUSE_S
                reason = "Die Solaranlage deckt jetzt den Verbrauch des Hauses: Der Speicher nimmt wieder Solarstrom auf"
                return None, reason
            return "price", None
        # held only while the battery would discharge: otherwise it charges from the sun or rests
        if now < self._hold_pause_until or snap.battery_power is None or snap.battery_power < HOLD_MARGIN_W:
            return None, None
        return "price", None

    async def _stop_or_hold(self, now: float, quarter: int, reason: str) -> None:
        """Not charging now: the battery is held until the end of the window (#702) or while electricity is cheap
        (#725) if the owner wants it, otherwise the remote control is switched off."""
        if self._refused_quarter == quarter:  # refused once this quarter: only switch off what may still be on
            await self.stop(self.last_error or "")
            return
        kind, end = self._hold_kind(now)
        if kind is None:
            held = self.holding or bool((self._command() or {}).get("hold"))  # also a hold from before a restart
            if held and end:
                reason = end
            await self.stop(reason)
            return
        runtime = self.runtime
        s = self.settings
        details = {"power_w": 0, "hold": True}
        if kind == "price":
            limit, price = _ct(s.hold_below_ct), _ct(self._price_now(now))
            details["below_ct"] = s.hold_below_ct
            result = f"Speicher wird gehalten, solange der Strom höchstens {limit} ct kostet (jetzt {price} ct)"
            notice = f"würde den Speicher halten, solange der Strom höchstens {limit} ct kostet – Testmodus"
        else:
            result = f"Speicher wird bis zum Ende des Ladefensters gehalten ({reason})"
            notice = f"würde den Speicher bis zum Ende des Ladefensters halten ({reason}) – Testmodus"
        started = result  # result is the reason of a refusal below
        if runtime.config.control.dry_run:
            await self.stop("Testmodus ist an")
            if self._dry_logged_quarter != quarter:
                self._dry_logged_quarter = quarter
                runtime.storage.log_control("grid_charging", {"from": {}, "to": details, **self._who()},
                                            True, notice)
            return
        if self.active:  # the charge ended here; the remote control goes on with 0 W
            self.active = False
            self._log_stop(f"Laden beendet: {reason}")
        failed: Exception | None = None
        async with control_lock(runtime):
            # remembered before writing, as a charge: switched off at the end of the window, also after a restart
            before = self._command() or {}
            # a hold from before a restart goes on: not logged as a new one
            continued = bool(before.get("hold") and not before.get("released") and before.get("kind", "window") == kind)
            self._set_command({"ts": now, "power_w": 0, "timeout_s": REMOTE_TIMEOUT_S, "released": None, "hold": True,
                               "kind": kind})
            try:
                await self.collector.driver.set_remote_power(0, REMOTE_TIMEOUT_S)
            except Exception as exc:  # noqa: BLE001
                failed = exc
        result: str | None = None
        driver = self.collector.driver
        if failed is None and getattr(driver, "remote_target", None) == "ac" \
                and getattr(driver, "remote_fallback", None) == "unanswered":
            # the read-back of the target battery got no answer: not a refusal, tried again next quarter
            reason = ("Der Wechselrichter hat nicht bestätigt, dass er das Ziel Speicher übernommen hat. "
                      "OpenAmpere versucht es in der nächsten Viertelstunde wieder")
            self._refused_quarter = quarter
            self._wait_for_reading = False  # switched off at once (#711)
            if not self.holding:
                runtime.storage.log_control("grid_charging", {"from": {}, "to": {"power_w": 0, "hold": True},
                                                              **self._who()}, False, f"Halten verschoben: {reason}")
            await self.stop(reason, logged=True)
            return
        if failed is None and getattr(driver, "remote_target", None) == "ac":
            # the inverter fell back to the target AC: 0 W there curtails PV once the battery is full (#509)
            result = "Der Wechselrichter hält den Speicher nur mit dem Ziel Speicher, das er nicht übernommen hat"
        elif failed is not None:
            result = friendly_error(failed)
            log.warning("holding the battery failed: %s", failed)
        if result is not None:
            if not self.holding:  # as a refused charge: the reason in the log, not only in the app
                runtime.storage.log_control("grid_charging", {"from": {}, "to": {"power_w": 0, "hold": True},
                                                              **self._who()}, False, f"Halten abgelehnt: {result}")
            self._refused_quarter = quarter
            self._wait_for_reading = False  # switched off at once (#711)
            await self.stop(f"Halten abgelehnt: {result}", error=True, logged=True)
            return
        if not self.holding or self.hold_kind != kind:
            new = self.holding or not continued
            self.holding, self.hold_kind = True, kind
            if new:
                runtime.storage.log_control("grid_charging", {"from": {}, "to": details, **self._soc_now(),
                                                              **self._who()}, False, started)
        self._log_target(self.collector.driver)

    async def _stop(self, reason: str, *, error: bool = False, logged: bool = False) -> None:
        """Ends charging: switches the remote control off, then sets a reserve raised by 0.23.1 back (#320).
        logged: the reason is in the control log already, a switch-off of a command that was not on yet adds nothing."""
        await self._release(reason, error=error, logged=logged)
        await self._restore_reserve()

    async def _release(self, reason: str, *, error: bool = False, logged: bool = False) -> None:
        """Ends charging and switches the remote control off. Called on every tick without charging, so a switch-off
        that failed or was skipped (restart, new driver object after an IP change) is done later (#141), and
        OpenAmpere's values that come back after a new connection are switched off again (#143)."""
        if error:
            self.last_error = reason
        collector = self.collector
        command = self._command()
        pending = bool(command) and not command.get("released")
        was_active, self.active = self.active, False
        was_holding, self.holding, self.hold_kind = self.holding, False, None
        if collector.driver is None:  # no inverter set up any more: switched off as soon as there is one again
            if was_active:
                self._log_stop(f"Laden beendet: {reason}")
            return
        # only a device that brings OpenAmpere's values back after its own restart (FoxESS, #143); a SAJ's slot never
        # comes back by itself, and every check would take its single connection again (#711)
        reconnected = (bool(command) and collector.connected and collector.connected_at is not None
                       and time.time() - collector.connected_at <= AFTER_CONNECT_S
                       and _comes_back(collector.driver))
        if not was_active and not ((pending or reconnected) and collector.connected):
            return
        try:
            def release():
                return collector.driver.release_remote_power(command.get("timeout_s", REMOTE_TIMEOUT_S),
                                                             restore=command.get("restore"))
            async with control_lock(self.runtime):  # not while a work mode for the end of charging is being kept
                # charging that just ended is switched off at once, as on every stop and every request; a later
                # attempt of the background job after one that failed goes with the next
                # reading in the per-poll mode instead of opening a connection of its own next to it (#711). Both
                # locks stay held meanwhile (at most a poll interval and a half minute): no other write may start
                # charging while the release waits, and a write that opened its own connection then would be dropped
                # by such a device as well.
                # only a release that failed: the check after a new connection (a FoxESS, #143) does not hold the
                # locks for a reading; such a device takes more than one connection
                later = self._wait_for_reading and not was_active and not was_holding and pending
                switched_off = await (collector.on_connection(release) if later else release())
        except ModbusIllegalError as err:  # cannot write at all (read-only proxy): trying again does not help
            switched_off, failed = False, err
        except Exception as err:  # noqa: BLE001 - tried again on the next tick
            log.warning("could not switch off the remote control: %s", err)
            if was_active or was_holding:  # with the reason why charging ended, so the log tells what happened (#322)
                self._log_stop(f"Beenden fehlgeschlagen ({err}); OpenAmpere versucht es gleich noch einmal. "
                               f"Grund für das Ende: {reason}")
            return
        else:
            failed = None
        if command:
            self._set_command({**command, "released": time.time()})
        if failed is not None:
            if was_active or pending:
                self._log_stop(f"Beenden fehlgeschlagen ({failed}); die Fernsteuerung lässt sich nicht abschalten. "
                               f"Grund für das Ende: {reason}")
        elif was_active:
            self._log_stop(f"Laden beendet: {reason}")
        elif was_holding or (switched_off and pending and command.get("hold") and not logged):
            # also a hold no longer in memory (a restart, a lost connection in the window): its end, not a charge's
            self._log_stop(f"Halten des Speichers beendet: {reason}", held=True)
        elif switched_off and not logged:
            reason = ("Sie war vom Laden aus dem Netz noch an" if pending else "Der Wechselrichter hatte die Werte von "
                      "OpenAmpere wieder eingeschaltet, zum Beispiel nach einem Neustart")
            self._log_stop(f"Fernsteuerung nachträglich abgeschaltet: {reason}")

    async def _restore_reserve(self) -> None:
        """0.23.1 raised the backup reserve for grid charging (#315, rolled back in #320). A reserve it left raised is
        set back to the owner's value on the next tick, also with the master switch off or in test mode (the safe
        direction, like releasing the remote control), and only if it still has the value OpenAmpere wrote: a reserve
        the owner or another device changed in the meantime stays. Tried again on the next tick if the inverter does
        not answer. Only a value within the limits is written back, and only to a device OpenAmpere may control. A
        reserve below 10 % counts as allowed here: it was the inverter's own value before 0.23.1 raised it (#313)."""
        runtime, collector = self.runtime, self.runtime.collector
        if self.source is not None:  # 0.23.1 knew only one inverter
            return
        if runtime.storage.get_meta(STOPS_AT_RESERVE):
            runtime.storage.delete_meta(STOPS_AT_RESERVE)
        raised = runtime.storage.get_meta(RAISED_RESERVE)
        if not raised or collector.driver is None or not collector.connected:
            return
        if collector.device is None or not collector.device.supports_control:
            return
        if not _reserve_pair(raised):
            log.warning("not setting the backup reserve back: the remembered values are not valid")
            runtime.storage.delete_meta(RAISED_RESERVE)
            return
        driver = collector.driver
        details: dict | None = None
        async with control_lock(runtime):
            try:
                settings = await driver.read_settings()
                current = settings.min_soc_on_grid
                if current is None:
                    return  # unreadable right now: tried again on the next tick
                if current == raised["raised"]:
                    try:
                        check_limits({"min_soc": settings.min_soc, "max_soc": settings.max_soc,
                                      "min_soc_on_grid": raised["original"]}, low_reserve=True)
                    except ValueError as err:  # e.g. the charge limit was lowered since: the reserve stays
                        log.warning("not setting the backup reserve back to %s %%: %s", raised["original"], err)
                        runtime.storage.delete_meta(RAISED_RESERVE)
                        return
                    await driver.write_soc_limits(min_soc_on_grid=raised["original"])
                    details = {"from": {"min_soc_on_grid": current}, "to": {"min_soc_on_grid": raised["original"]}}
                    result = await self._read_back_reserve(raised["original"])
                elif current != raised["original"]:  # changed by the owner or another device: their value stays
                    details = {"from": {"min_soc_on_grid": raised["raised"]}, "to": {"min_soc_on_grid": current},
                               "kept": True}
                    result = f"nicht zurückgestellt: die Notstrom-Reserve wurde inzwischen auf {current} % geändert"
                # current == original: the raise never took effect, nothing to set back
            except Exception as err:  # noqa: BLE001 - tried again on the next tick
                if not self._restore_failed:
                    self._restore_failed = True
                    log.warning("could not set the backup reserve back after grid charging: %s", err)
                return
        self._restore_failed = False
        runtime.storage.delete_meta(RAISED_RESERVE)
        if details is not None:
            runtime.storage.log_control("grid_charging_reserve", details, False, result)

    async def _read_back_reserve(self, expected: int) -> str:
        try:
            value = (await self.runtime.collector.driver.read_settings()).min_soc_on_grid
        except Exception:  # noqa: BLE001
            return "Rücklesen fehlgeschlagen"
        return "ok" if value == expected else f"Rücklesen abweichend: {value} %"

    def _full_reason(self) -> str:
        soc = round(self.full_at_soc or 0)
        reason = f"Der Speicher nimmt bei {soc} % keine Ladung mehr an (Ladegrenze des Wechselrichters oder voll)"
        return reason

    async def _charge_limit(self, now: float) -> float:
        """The inverter's charge limit, read again every LIMIT_READ_S (the owner may change it in the app)."""
        if self._limit is None or now - self._limit[0] > LIMIT_READ_S:
            self._limit = (now, await self._upper_limit())
        return self._limit[1]

    async def _keep_what_was_seen(self, now: float, snap, power_w: int) -> None:
        """What the inverter reported while it did not charge: after the stop its settings are the owner's again, and a
        diagnostics report could not explain it (#801). Only reads, and never keeps the stop from happening."""
        seen = {"ts": time.time(), "after_s": round(now - self.started_at), "wanted_w": power_w,
                "soc": snap.battery_soc,
                "battery_w": snap.battery_power, "grid_w": snap.grid_power}
        report = getattr(self.collector.driver, "charge_report", None)
        try:
            if report is not None:
                seen["command"] = await asyncio.wait_for(report(), REPORT_WITHIN_S)
        except Exception as err:  # noqa: BLE001 - only for the report
            seen["command_error"] = "keine Antwort in der Zeit" if isinstance(err, TimeoutError) else friendly_error(err)
        inverter = self.source.entry.id if self.source is not None else "main"
        self.runtime.storage.set_meta(NOT_CHARGING, {**(self.runtime.storage.get_meta(NOT_CHARGING) or {}), inverter: seen})

    async def _waits_at_reserve(self, soc: float | None) -> bool:
        """The battery is at (or just above) its reserve, where some switch themselves off and take a while to accept
        a charge again (SAJ: event "battery circuit break" at the reserve, #666). Decided once per session, so the
        settings are not read with every tick; False if they cannot be read."""
        if self._at_reserve is None:
            self._at_reserve = False
            if soc is not None:
                try:
                    settings = await self.collector.driver.read_settings()
                except Exception:  # noqa: BLE001 - only decides how long to wait before "not charging" is a fault
                    settings = None
                reserves = [v for v in (settings.min_soc, settings.min_soc_on_grid) if v is not None] if settings else []
                self._at_reserve = bool(reserves) and soc <= max(reserves) + AT_RESERVE
        return self._at_reserve

    async def _upper_limit(self) -> float:
        """The inverter's own charge limit (max_soc), 100 if it cannot be read."""
        try:
            limit = (await self.collector.driver.read_settings()).max_soc
        except Exception:  # noqa: BLE001 - only decides whether "not charging" is a fault
            limit = None
        return float(limit) if limit else 100.0

    def _log_target(self, driver) -> None:
        """A FoxESS that charges with target AC instead of the battery (#509): logged at the start and whenever the
        target or its reason changes during a charge (e.g. after a new connection). Then the setpoint applies to the
        inverter's AC side, and in the sun PV is curtailed once the battery takes no more. A device that did not
        answer for now is tried again with the next command and not logged."""
        target, fallback = getattr(driver, "remote_target", None), getattr(driver, "remote_fallback", None)
        if fallback == "unanswered" or (target, fallback) == self._target_logged:
            return
        self._target_logged = (target, fallback)
        if target != "ac" or not fallback:
            return
        if fallback == "legacy":
            reason = "Bei der älteren Registerbelegung ist nicht bekannt, ob der Wechselrichter das Ziel Speicher kennt"
        elif fallback == "no_countdown":
            reason = ("Der Wechselrichter meldet keinen Zähler der Zeitbegrenzung (46007), seine Firmware kennt das Ziel "
                      "Speicher vielleicht nicht")
        else:
            reason = "Der Wechselrichter hat das Ziel Speicher nicht übernommen"
        self.runtime.storage.log_control("grid_charging", {"from": {}, "to": {"target": "ac"}, **self._who()}, False,
                                         f"Lädt mit Ziel Wechselrichter-Ausgang statt Speicher: {reason}. Scheint die "
                                         "Sonne, regelt der Wechselrichter die Solaranlage ab, sobald der Speicher "
                                         "nichts mehr aufnimmt.")

    def _log_stop(self, result: str, *, held: bool = False) -> None:
        """held: the end of a hold (#702), with the state of charge now only: nothing was charged."""
        snap = self.collector.own  # this battery's, not the combined one (#619)
        soc = snap.battery_soc if snap else None
        details = {"from": {}, "to": {"soc": soc, "held": True}} if held else \
            {"from": {"soc": self.start_soc}, "to": {"soc": soc}}
        self.runtime.storage.log_control("grid_charging", {**details, **self._who()}, False, result)

    def view(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        snap = self.collector.own  # this battery's, not the combined one (#619)
        plan = self.plan(now, snap.battery_soc if snap else None, self._limit[1] if self._limit else None)
        if self.full_at_soc is not None and not self.active:  # paused at the charge limit: say so (#242)
            plan = {"quarters": [], "reason": self._full_reason()}
        if self.holding and self.hold_kind == "price":  # #725
            plan = {"quarters": [], "reason": "Strom ist gerade günstig, der Speicher wird gehalten"}
        elif self.holding:  # #702
            plan = {"quarters": [], "reason": "Ladeziel erreicht, der Speicher wird bis zum Ende des Ladefensters gehalten"}
        return {"settings": asdict(self.settings), "active": self.active, "holding": self.holding,
                # the inverter can hold the battery (#702); unknown while it is not detected yet
                "hold_possible": holds_battery(self.collector.driver), "last_error": self.last_error,
                "plan": {**plan, "quarters": plan["quarters"][:96]}}


class AllGridCharging:
    """Grid charging of every battery OpenAmpere controls (#619): the first inverter's and each further one's, with the
    settings of all together. With one inverter it is the first one's GridCharging and nothing else."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.main = GridCharging(runtime)
        self._extra: dict[str, GridCharging] = {}
        # chargers of batteries no longer charged whose command is not released yet: released on the next ticks
        # (a SAJ has no watchdog, only its release puts back the owner's mode and slot, #377)
        self._dropped: list[GridCharging] = []

    def chargers(self) -> list[GridCharging]:
        """The first battery's and one for each further one charged now; one made again for a new ExtraCollector
        (its settings changed). One that drops out (marked as part of the first one, no control any more) is kept to
        be released while its command is pending."""
        current = {}
        for extra in chargeable(self.runtime):
            charger = self._extra.get(extra.entry.id)
            if charger is None or charger.source is not extra:
                new = GridCharging(self.runtime, extra)
                if charger is not None:  # the same inverter read anew (e.g. the poll interval changed): goes on
                    new.take_over(charger)
                charger = new
            current[extra.entry.id] = charger
        for inverter_id, charger in self._extra.items():
            if inverter_id not in current and charger.pending():
                self._dropped.append(charger)
        self._extra = current
        return [self.main, *current.values()]

    async def release_dropped(self) -> None:
        """Releases the batteries no longer charged (see _dropped), as long as their inverter is still read."""
        for charger in list(self._dropped):
            if charger.collector.driver is not None and charger.collector.connected:
                await charger.stop("Speicher wird nicht mehr aus dem Netz geladen")
            if not charger.pending() or charger.collector._task is None:  # released, or no longer read at all
                self._dropped.remove(charger)

    async def release_removed(self, keep: set[str]) -> None:
        """Before further inverters are replaced (their settings changed or removed): releases the charge of every one
        not in `keep` while its collector still runs."""
        for inverter_id, charger in list(self._extra.items()):
            if inverter_id not in keep:
                await charger.stop("Wechselrichter entfernt, als Teil des ersten oder ohne Speicher markiert")

    @property
    def settings(self) -> ChargingSettings:
        return self.main.settings

    def save(self, raw: dict, source: str | None = None) -> ChargingSettings:
        settings = self.main.save(raw, source)
        for charger in self.chargers()[1:]:
            charger.full_at_soc, charger._limit = None, None
        return settings

    @property
    def active(self) -> bool:
        return any(c.active for c in self.chargers())

    @property
    def last_error(self) -> str | None:
        return next((c.last_error for c in self.chargers() if c.last_error), None)

    async def tick(self, now: float | None = None, *, wait_for_reading: bool = False) -> None:
        for charger in self.chargers():
            await charger.tick(now, wait_for_reading=wait_for_reading)
        await self.release_dropped()

    async def stop(self, reason: str, *, error: bool = False) -> None:
        for charger in [*self.chargers(), *self._dropped]:
            try:
                await charger.stop(reason, error=error)
            except Exception:  # noqa: BLE001 - every battery is released, one error must not skip the others
                log.exception("could not stop grid charging")

    def view(self, now: float | None = None) -> dict:
        view = self.main.view(now)
        chargers = self.chargers()
        # with several batteries: one without a size makes the size of the settings count for all together
        view["sizes_missing"] = len(chargers) > 1 and battery_sizes(self.runtime) is None
        if len(chargers) > 1:
            view["active"], view["last_error"] = self.active, self.last_error
            # with several batteries: held where the inverter can (#702), the others end at the target as before
            view["holding"] = any(c.holding for c in chargers)
            view["hold_possible"] = any(holds_battery(c.collector.driver) for c in chargers)
            view["batteries"] = [{"id": "main" if c.source is None else c.source.entry.id,
                                  "name": self.runtime.config.inverter.name if c.source is None else c.source.entry.name,
                                  "active": c.active, "last_error": c.last_error, "reason": c.view(now)["plan"]["reason"]}
                                 for c in chargers]
        return view


def _ct(value: float | None) -> str:
    """A price in ct for a German text: 12,5 rather than 12.50."""
    return "?" if value is None else f"{round(value, 2):g}".replace(".", ",")


def holds_battery(driver) -> bool:
    """Whether the device's remote control with 0 W holds the battery (#702): only FoxESS so far. False while the
    automatic driver detects the device."""
    try:
        return bool(getattr(driver, "holds_battery", False))
    except ConnectionError:
        return False


def _comes_back(driver) -> bool:
    """Whether the device may bring OpenAmpere's remote control values back after its own restart (#143, #711).
    The automatic driver raises ConnectionError instead of AttributeError while it detects the device again."""
    try:
        return bool(getattr(driver, "remote_comes_back", False))
    except ConnectionError:
        return False


def _reserve_pair(raised) -> bool:
    """The reserve 0.23.1 remembered (#315): whole percentages within the limits of a reserve already set on the
    inverter (#313). Anything else (e.g. from an old or edited database) is not written to the inverter."""
    if not isinstance(raised, dict):
        return False
    original, value = raised.get("original"), raised.get("raised")
    return (all(type(v) is int for v in (original, value)) and LOW_RESERVE_MIN <= original <= 100
            and 0 <= value <= 100)
