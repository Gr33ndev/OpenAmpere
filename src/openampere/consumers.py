# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Surplus consumers: heating rods, heat pumps (SG-Ready contact) and other loads that run on solar surplus.

Two kinds of devices:
- adjustable: my-PV heating rods (AC ELWA-E, AC ELWA 2, AC THOR) follow the surplus watt by watt,
- switched: Shelly relays (Gen1 and Gen2+) or two plain HTTP URLs, on or off with minimum on/off times.

The surplus is shared out in the order of the list. A wallbox controlled by evcc can come first (it gets
room to start charging) or last (it gets what is left). Optionally a device also runs on cheap grid power
(dynamic tariff below a price limit). Respects the control switch and the test mode; switching is logged.

Own switch addresses are stored encrypted with secret.key. A backup restored on another server (or a lost secret.key)
leaves addresses that cannot be read (#392): the device stays in the list with its settings, is never switched (also
not to switch it off), and the app asks for the addresses again. Saving new ones makes it work again under the same id.
"""

from __future__ import annotations

import asyncio
import http.client
import logging
import re
import secrets
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Collection
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime

from .drivers.mypv import MyPvHeatingRod
from .outbound import read_within
from .runtime import Runtime

log = logging.getLogger(__name__)

MARGIN_W = 200  # switched devices: surplus needed on top of their power before switching on
ADJUST_MARGIN_W = 100  # adjustable devices: leave a little export so the grid never has to deliver
ADJUST_STEP_W = 50
CONFIRM_TICKS = 2  # a condition must hold this many checks in a row (clouds!)
MAX_CONSUMERS = 8
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}|\[[0-9A-Fa-f:.]{2,45}\]")  # host name, IPv4 or [IPv6]
KINDS = ("mypv", "shelly2", "shelly1", "http")
UNSENDABLE = re.compile(r"[\x00-\x20\x7f]")  # spaces and control characters: urllib refuses to send them


@dataclass
class Consumer:
    name: str
    kind: str = "shelly2"  # mypv | shelly2 | shelly1 | http
    host: str = ""
    port: int = 502  # mypv only
    unit: int = 1  # mypv only
    channel: int = 0  # shelly only
    url_on: str = ""
    url_off: str = ""
    power_w: int = 2000  # switched: power of the device; mypv: maximum power to use
    min_power_w: int = 500  # mypv: minimum surplus before the rod starts
    min_on_min: int = 10
    min_off_min: int = 5
    battery_min_soc: int = 0  # battery first: only use surplus once the battery has this state of charge
    price_limit_ct: float | None = None  # also run on grid power when the dynamic price is at or below this
    enabled: bool = True
    id: str = field(default_factory=lambda: secrets.token_hex(4))

    @property
    def adjustable(self) -> bool:
        return self.kind == "mypv"

    @property
    def addresses_lost(self) -> bool:
        """Own switch addresses that could not be read (#392): never switched until they are entered again."""
        return self.kind == "http" and not (self.url_on and self.url_off)


# meta: id -> {"since", "consumer"}: devices OpenAmpere really switched on, with the configuration to switch them off
# again, also after the device was changed or removed or a backup was restored (#217, #243)
SWITCHED_ON = "consumer_switched_on"
RETRY_S, RETRY_MAX_S = 15, 600  # an unreachable device is tried again after 15 s, 30 s, … up to every 10 minutes
SWITCH_DEADLINE_S = 10  # a switch command ends after this, also when the device answers byte by byte
GIVE_UP_S = 24 * 3600  # a disabled or removed device that stays unreachable is given up after a day

@dataclass
class State:
    on: bool | None = None  # unknown until we switched it once (in test mode: what would have been switched)
    switched_on: bool = False  # really switched on by OpenAmpere (not in test mode), remembered over a restart (#217)
    written_w: int = 0  # power really written to an adjustable device (not in test mode), #243
    failures: int = 0  # failed commands in a row: tried again later, logged once (#243)
    failing_since: float = 0.0
    retry_at: float = 0.0
    power_w: int = 0  # current setpoint (adjustable) or power while on (switched)
    since: float = 0.0
    want_on: int = 0
    want_off: int = 0
    error: str | None = None
    temperature_c: float | None = None
    temperature2_c: float | None = None  # a second sensor of the heating rod (#800)
    target_c: float | None = None
    status: str | None = None
    actual_w: int | None = None  # estimated consumption of an adjustable device (HeatingRodState.power_w)
    read_setpoint_w: int | None = None  # the setpoint the heating rod itself reports (register 1000), for the report


def _check_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("Bitte eine vollständige Adresse mit http:// angeben.")
    return url


def _sendable(url: str) -> bool:
    """urllib cannot send a user name and password before the @ or a space or control character, and its error quotes
    the address. Checked when saving, not in validate(): a device stored by an older version keeps loading."""
    return "@" not in urllib.parse.urlsplit(url).netloc and not UNSENDABLE.search(url)


def _addresses(host: str) -> set[str]:
    """The host as written and the addresses it stands for (a name, an IPv4 address or [IPv6])."""
    host = host.strip().removeprefix("[").removesuffix("]").lower()
    try:
        return {host} | {str(info[4][0]).lower() for info in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError, ValueError):  # not resolvable (now): compared as written
        return {host}


def _same_address(a: tuple[str, int], b: tuple[str, int]) -> bool:
    """Also "localhost" and 127.0.0.1, or a name and its address, are the same device (#351)."""
    return a[1] == b[1] and bool(_addresses(a[0]) & _addresses(b[0]))


def validate(raw: list, inverter: tuple[str, int] | None = None, unreadable: Collection[str] = ()) -> list[Consumer]:
    """inverter: its host and port; a heating rod must not be set up at that address.
    unreadable: ids of stored devices whose switch addresses could not be read; they may stay without them."""
    if not isinstance(raw, list) or len(raw) > MAX_CONSUMERS:
        raise ValueError(f"Höchstens {MAX_CONSUMERS} Geräte.")
    consumers = []
    for item in raw:
        try:
            c = Consumer(**{k: v for k, v in item.items() if k in Consumer.__dataclass_fields__})
            c.name = str(c.name).strip()[:40]
            c.channel, c.power_w, c.min_on_min, c.min_off_min, c.battery_min_soc, c.port, c.unit, c.min_power_w = (
                int(v) for v in (c.channel, c.power_w, c.min_on_min, c.min_off_min, c.battery_min_soc, c.port,
                                 c.unit, c.min_power_w))
            c.price_limit_ct = None if c.price_limit_ct in (None, "") else float(c.price_limit_ct)
            c.enabled = bool(c.enabled)
        except (TypeError, ValueError):
            raise ValueError("Ungültige Angaben bei einem Gerät.") from None
        if not c.name:
            raise ValueError("Bitte jedem Gerät einen Namen geben.")
        if c.kind not in KINDS:
            raise ValueError("Unbekannte Schaltart.")
        if c.kind == "http":
            if not (c.id in unreadable and not c.url_on and not c.url_off):
                _check_url(c.url_on), _check_url(c.url_off)
        elif not HOST.fullmatch(c.host.strip()):  # a name or an address only: it becomes part of the switch URL
            raise ValueError(f"{c.name}: Bitte die IP-Adresse des Geräts angeben.")
        if not 50 <= c.power_w <= 30_000 or not 0 <= c.battery_min_soc <= 100:
            raise ValueError(f"{c.name}: Leistung 50–30000 W, Speicher-Vorrang 0–100 %.")
        if c.adjustable and not 50 <= c.min_power_w <= c.power_w:
            raise ValueError(f"{c.name}: Der Mindestüberschuss muss zwischen 50 W und der maximalen Leistung liegen.")
        if not 0 <= c.min_on_min <= 240 or not 0 <= c.min_off_min <= 240:
            raise ValueError(f"{c.name}: Mindestzeiten 0–240 Minuten.")
        if not 1 <= c.port <= 65535 or not 1 <= c.unit <= 247:
            raise ValueError(f"{c.name}: Ungültiger Port oder Geräteadresse.")
        if c.kind == "mypv" and inverter and _same_address((c.host, c.port), inverter):
            raise ValueError(f"{c.name}: Das ist die Adresse des Wechselrichters. Bitte die IP-Adresse des Heizstabs "
                             "angeben.")
        if c.price_limit_ct is not None and not -100 <= c.price_limit_ct <= 200:
            raise ValueError(f"{c.name}: Preisgrenze bitte zwischen -100 und 200 ct/kWh.")
        consumers.append(c)
    return consumers


def switch_url(c: Consumer, on: bool) -> str:
    if c.kind == "http":
        return c.url_on if on else c.url_off
    host = c.host.strip()
    if c.kind == "shelly1":
        return f"http://{host}/relay/{c.channel}?turn={'on' if on else 'off'}"
    return f"http://{host}/rpc/Switch.Set?id={c.channel}&on={'true' if on else 'false'}"


def _call(url: str) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "OpenAmpere"})
    read_within(request, timeout=5, deadline=SWITCH_DEADLINE_S, limit=1024)  # user-configured LAN device


def _failure(err: Exception) -> str:
    """Why a switch command failed, in fixed words: the text of the error can quote the switch address with the
    device's password, and the error of a device is shown without a login (GHSA-7whx-cq9r-q56g)."""
    cause = err.reason if isinstance(err, urllib.error.URLError) else err
    if isinstance(err, urllib.error.HTTPError):
        reason = f"das Gerät meldet HTTP-Status {err.code}"
    elif isinstance(cause, TimeoutError):
        reason = "keine Antwort vom Gerät"
    elif isinstance(cause, ConnectionRefusedError):
        reason = "Verbindung abgelehnt"
    elif isinstance(cause, socket.gaierror):
        reason = "Adresse nicht gefunden"
    elif isinstance(cause, (http.client.InvalidURL, ValueError)):  # a port, character or scheme urllib cannot send
        reason = "ungültige Adresse"
    else:
        reason = "keine Verbindung"
    return reason


def make_heating_rod(c: Consumer) -> MyPvHeatingRod:
    return MyPvHeatingRod(c.host.strip(), c.port, c.unit)



def _switching(c: Consumer) -> tuple:
    """What decides which device a command reaches."""
    return c.kind, c.host.strip(), c.channel, c.port, c.unit, c.url_on, c.url_off

class SurplusControl:
    def __init__(self, runtime: Runtime, evcc=None, wallboxes=None) -> None:
        self.runtime = runtime
        self.evcc = evcc
        self.wallboxes = wallboxes  # wallbox.native.NativeWallboxes: wallboxes OpenAmpere controls itself
        self.states: dict[str, State] = {}
        self._rods: dict[str, tuple[tuple, MyPvHeatingRod]] = {}
        self._retired: dict[str, Consumer] = {}  # disabled, removed or changed: switched off on the next tick (#217)
        self._known: dict[str, Consumer] = {}  # configuration of devices remembered as switched on (#243)
        self._restored = False
        self._unreadable: set[str] = set()  # stored switch addresses that cannot be decrypted: tried once
        self._unreadable_ids: set[str] = set()  # devices logged with such addresses (also remembered as switched on)
        self._lock = asyncio.Lock()  # one tick at a time (fast loop, app and other apps), #243

    # ---- settings ------------------------------------------------------------

    # The switch addresses often hold the device's password: stored encrypted like the other credentials
    # (secret.key), so a copy of the database or a backup does not reveal them (GHSA-3jrg-5v7g-9f96).
    URLS = ("url_on", "url_off")

    def _sealed(self, consumer: dict) -> dict:
        box = self.runtime.secrets
        return {**consumer, **{k: box.encrypt(f"consumer.{k}", consumer[k]) for k in self.URLS
                               if consumer.get(k) and not box.is_encrypted(consumer[k])}}

    def _opened(self, consumer: dict) -> dict:
        """Switch addresses that cannot be read (another secret.key) become empty: the device waits for new ones."""
        opened = {**consumer}
        for k in self.URLS:
            value = consumer.get(k)
            if not value:
                continue
            opened[k] = "" if value in self._unreadable else self.runtime.secrets.decrypt(f"consumer.{k}", value)
            if not opened[k]:
                self._unreadable.add(value)
        device_id = str(consumer.get("id"))
        if any(consumer.get(k) in self._unreadable for k in self.URLS) and device_id not in self._unreadable_ids:
            self._unreadable_ids.add(device_id)
            log.warning("device %s: the switch addresses cannot be read, they have to be entered again",
                        consumer.get("name"))
        return opened

    def _save_consumers(self, consumers: list[Consumer]) -> None:
        self.runtime.storage.set_meta("consumers", [self._sealed(asdict(c)) for c in consumers])

    @property
    def consumers(self) -> list[Consumer]:
        """Checked like a change in the app also when read: the stored devices may come from a restored backup."""
        stored = self.runtime.storage.get_meta("consumers") or []
        consumers = []
        for raw in stored:
            try:
                consumers += validate([self._opened(raw)], unreadable=(str(raw.get("id")),))
            except (ValueError, AttributeError, TypeError) as err:
                log.warning("stored device ignored: %s", err)
        if any(isinstance(c, dict) and c.get(k) and not self.runtime.secrets.is_encrypted(c[k])
               for c in stored for k in self.URLS):
            self._save_consumers(consumers)  # stored by an older version: encrypted now
        return consumers

    def save(self, raw: list) -> list[Consumer]:
        """A device whose switch addresses could not be read may stay without them until they are entered again."""
        inverter = self.runtime.config.inverter
        stored = self.consumers
        consumers = validate(self._with_hidden_urls(raw), (inverter.host, inverter.port) if inverter.host else None,
                             unreadable={c.id for c in stored if c.addresses_lost})
        for c in consumers:
            if c.kind == "http" and not (_sendable(c.url_on) and _sendable(c.url_off)):
                raise ValueError(f"{c.name}: Diese Schaltadresse kann OpenAmpere nicht senden. Bitte keinen "
                                 "Benutzernamen und kein Passwort vor das @ schreiben und Leerzeichen als %20 "
                                 "eintragen.")
        new = {c.id: c for c in consumers}
        enabled = {c.id for c in consumers if c.enabled}
        for c_id in enabled:
            self._retired.pop(c_id, None)
        for old in stored:
            if old.id not in enabled:
                # keeps the address, to switch it off once more; without readable ones, the addresses entered now
                self._retired[old.id] = new[old.id] if old.addresses_lost and old.id in new else old
            elif old.addresses_lost:
                pass  # the addresses entered again reach the same device: it goes on under its id (#392)
            elif _switching(old) != _switching(new[old.id]):
                # switched another way now (address, channel, type): the old relay gets its "off" under an id of its
                # own, so it does not mix with the new one (#243)
                state = self.states.pop(old.id, None)
                self._forget(old.id)
                if state and (state.switched_on or state.written_w):
                    moved = replace(old, id=f"{old.id}~old")
                    self.states[moved.id], self._retired[moved.id] = state, moved
                    self._remember(moved, state)
        self._save_consumers(consumers)
        return consumers

    def _remember(self, c: Consumer, state: State) -> None:
        """Which switched devices OpenAmpere really switched on, with the way to switch them, so it can switch them
        off after a restart, a change of the device or a restored backup, too."""
        self._store(c.id, {"since": state.since, "consumer": self._sealed(asdict(c))} if state.switched_on else None)

    def _forget(self, c_id: str) -> None:
        self.states.pop(c_id, None)
        self._known.pop(c_id, None)
        self._store(c_id, None)

    def _store(self, c_id: str, entry: dict | None) -> None:
        try:
            saved = {k: v for k, v in (self.runtime.storage.get_meta(SWITCHED_ON) or {}).items() if k != c_id}
            if entry:
                saved[c_id] = entry
            self.runtime.storage.set_meta(SWITCHED_ON, saved)
        except Exception as err:  # noqa: BLE001 - e.g. a full disk (#170): switching goes on
            log.warning("could not remember the state of %s: %s", c_id, err)

    def _restore(self) -> None:
        """After a restart: whether a device OpenAmpere switched on is still on is not known (a power cut switches
        many relays off), so the first tick sends the state that is wanted (#243)."""
        if self._restored:
            return
        self._restored = True
        for c_id, entry in (self.runtime.storage.get_meta(SWITCHED_ON) or {}).items():
            state = self.states.setdefault(c_id, State())
            state.on, state.switched_on = None, True
            state.since = entry if isinstance(entry, (int, float)) else entry.get("since", 0.0)  # before #243: a number
            if isinstance(entry, dict) and entry.get("consumer"):
                try:
                    self._known[c_id] = Consumer(**self._opened(entry["consumer"]))
                except TypeError:
                    pass

    def _log(self, details: dict, dry_run: bool, result: str) -> None:
        try:
            self.runtime.storage.log_control("consumer", details, dry_run, result)
        except Exception as err:  # noqa: BLE001 - e.g. a full disk (#170): switching must go on (#243)
            log.warning("control log not written (%s): %s", result, err)

    @staticmethod
    def _failed(state: State, now: float) -> bool:
        """Counts a failed command; True for the first one (only that one is logged)."""
        state.failures += 1
        if state.failures == 1:
            state.failing_since = now
        state.retry_at = now + min(RETRY_MAX_S, RETRY_S * 2 ** (state.failures - 1))
        return state.failures == 1

    def view(self, *, hide_urls: bool = False) -> dict:
        """hide_urls: without a login, the switch addresses are left out, they often hold the device's password."""
        hidden = {"url_on": None, "url_off": None} if hide_urls else {}
        return {"consumers": [{**asdict(c), **hidden, "addresses_lost": c.addresses_lost,
                               "state": asdict(self.states.get(c.id, State())), "override": self.override(c.id)}
                              for c in self.consumers]}

    def _with_hidden_urls(self, raw):
        """A switch address sent as null (the app did not get it without a login) keeps its stored value."""
        if not isinstance(raw, list):
            return raw
        stored = {c.id: c for c in self.consumers}
        out = []
        for item in raw:
            old = stored.get(item.get("id")) if isinstance(item, dict) else None
            if old is not None:
                item = {**item, **{k: getattr(old, k) for k in ("url_on", "url_off") if item.get(k) is None}}
            out.append(item)
        return out

    # ---- order: who gets solar surplus first ------------------------------------

    def order(self) -> dict:
        """One list for the whole site: "battery", "wallbox" (evcc) and the own devices ("c:<id>").
        The battery takes surplus up to `battery_soc`; devices below it only get surplus above that."""
        saved = self.runtime.storage.get_meta("surplus_order") or {}
        consumers = self.consumers
        own = [f"c:{c.id}" for c in consumers]
        if saved.get("order"):
            order = [k for k in saved["order"] if k in ("battery", "wallbox") or k in own]
            for key in ["battery", "wallbox", *own]:  # newly added devices go to the end
                if key not in order:
                    order.insert(0 if key == "battery" else len(order), key)
            return {"order": order, "battery_soc": int(saved.get("battery_soc", 50))}
        # not saved yet: derived from the older settings (wallbox priority, "battery first" per device)
        wallbox_first = self.runtime.config.evcc.priority == "wallbox_first"
        order = ["battery", *(["wallbox"] if wallbox_first else []), *own, *([] if wallbox_first else ["wallbox"])]
        soc = max((c.battery_min_soc for c in consumers), default=50)
        return {"order": order, "battery_soc": int(soc)}

    def save_order(self, order: list, battery_soc: int) -> dict:
        own = [f"c:{c.id}" for c in self.consumers]
        if not isinstance(order, list) or sorted(order) != sorted(["battery", "wallbox", *own]):
            raise ValueError("Die Reihenfolge passt nicht zu den eingerichteten Geräten. Bitte die Seite neu laden.")
        battery_soc = int(battery_soc)
        if not 0 <= battery_soc <= 100:
            raise ValueError("Der Speicher-Vorrang muss zwischen 0 und 100 % liegen.")
        self.runtime.storage.set_meta("surplus_order", {"order": order, "battery_soc": battery_soc})
        # keep the device list in the same order
        by_key = {f"c:{c.id}": c for c in self.consumers}
        self._save_consumers([by_key[k] for k in order if k in by_key])
        return self.order()

    def battery_first_soc(self, c: Consumer) -> int:
        """State of charge the battery gets before this device sees surplus."""
        o = self.order()
        key = f"c:{c.id}"
        return o["battery_soc"] if key in o["order"] and o["order"].index("battery") < o["order"].index(key) else 0

    def wallbox_first(self) -> bool:
        o = self.order()["order"]
        own = [i for i, k in enumerate(o) if k.startswith("c:")]
        return not own or o.index("wallbox") < min(own)

    def evcc_priority_soc(self) -> int:
        """evcc's own setting: the battery is charged first up to this state of charge."""
        o = self.order()
        return o["battery_soc"] if o["order"].index("battery") < o["order"].index("wallbox") else 0

    # ---- manual override: off or full power for a while -------------------------

    def override(self, consumer_id: str, now: float | None = None) -> dict | None:
        now = time.time() if now is None else now
        entry = (self.runtime.storage.get_meta("consumer_overrides") or {}).get(consumer_id)
        if entry and (entry.get("until") is None or entry["until"] > now):
            return entry
        return None

    def set_override(self, consumer_id: str, mode: str, hours: float | None = None, now: float | None = None,
                     source: str | None = None) -> None:
        """mode: auto (follow the surplus), off (stay off), boost (full power, e.g. hot water now).
        source: who asked for it if not the web app, e.g. the name of an app's access token."""
        now = time.time() if now is None else now
        if consumer_id not in {c.id for c in self.consumers}:
            raise ValueError("Gerät nicht gefunden.")
        if mode not in ("auto", "off", "boost"):
            raise ValueError("Unbekannte Betriebsart.")
        try:
            hours = None if hours is None else float(hours)
        except (TypeError, ValueError):
            hours = -1.0  # not a number: refused below
        if hours is not None and not 0 < hours <= 48:  # also NaN and Infinity
            raise ValueError("Bitte eine Dauer bis 48 Stunden wählen.")
        overrides = self.runtime.storage.get_meta("consumer_overrides") or {}
        if mode == "auto":
            overrides.pop(consumer_id, None)
        else:
            overrides[consumer_id] = {"mode": mode, "until": now + float(hours) * 3600 if hours else None}
        self.runtime.storage.set_meta("consumer_overrides", overrides)
        name = next(c.name for c in self.consumers if c.id == consumer_id)
        self.runtime.storage.log_control("consumer_mode", {"from": {"consumer": name}, "to": {"consumer": name, "mode": mode,
                                         "hours": hours}, **({"source": source} if source else {})}, False, "ok")

    def report(self) -> list[dict]:
        """For the diagnostics report (#830): no name and no address; errors are pseudonymised with the report."""
        out = []
        for c in self.consumers:
            state = self.states.get(c.id) or State()
            entry = {"kind": c.kind, "enabled": c.enabled, "addresses_lost": c.addresses_lost,
                     "override": (self.override(c.id) or {}).get("mode"), "on": state.on,
                     "switched_on": state.switched_on, "failures": state.failures, "error": state.error}
            if c.adjustable:
                entry |= {"unit": c.unit, "status": state.status, "setpoint_w": state.power_w,
                          "written_w": state.written_w, "read_setpoint_w": state.read_setpoint_w,
                          "estimated_w": state.actual_w,
                          "temperature_c": state.temperature_c, "temperature2_c": state.temperature2_c,
                          "target_c": state.target_c}
            out.append(entry)
        return out

    def _rod(self, c: Consumer) -> MyPvHeatingRod:
        key = (c.host.strip(), c.port, c.unit)
        cached = self._rods.get(c.id)
        if cached is None or cached[0] != key:
            if cached:
                cached[1].close()
            cached = (key, make_heating_rod(c))
            self._rods[c.id] = cached
        return cached[1]

    # ---- actions ---------------------------------------------------------------

    async def switch(self, c: Consumer, on: bool, reason: str, now: float, source: str | None = None) -> None:
        """Switched devices: on/off. Adjustable devices: full power or off (manual test). source: who switched by
        hand if not the web app, for the control log (#305)."""
        if c.adjustable:
            await self.set_power(c, c.power_w if on else 0, reason, now, force_log=True, source=source)
            return
        if c.addresses_lost:
            return  # its switch addresses could not be read: never switched until they are entered again (#392)
        state = self.states.setdefault(c.id, State())
        details = {"from": {"consumer": c.name, "on": state.on}, "to": {"consumer": c.name, "on": on},
                   **({"source": source} if source else {})}
        dry = self.runtime.config.control.dry_run
        # switching off what OpenAmpere itself switched on is the safe direction: also in test mode, like the grid
        # charging, otherwise the device keeps running while OpenAmpere believes it is off (#217)
        if dry and (on or not state.switched_on):
            self._log(details, True, f"nicht geschaltet (Testmodus): {reason}")
        else:
            if state.failures and now < state.retry_at:
                return  # not reachable: tried again later, not on every tick (#243)
            try:
                await asyncio.to_thread(_call, switch_url(c, on))
            except Exception as error:  # noqa: BLE001
                err = _failure(error)  # never the text of the error: it can quote the address with its password
                state.error = f"Nicht erreichbar: {err}"
                if self._failed(state, now):
                    self._log(details, False, f"Fehler: {err}")
                return
            state.error, state.failures, state.switched_on = None, 0, on
            if dry:
                reason = f"trotz Testmodus ausgeschaltet, OpenAmpere hatte es eingeschaltet: {reason}"
            # the state first: a log that cannot be written must not hide a relay that is on (#243)
            state.on, state.power_w = on, c.power_w if on else 0
            state.since, state.want_on, state.want_off = now, 0, 0
            self._remember(c, state)
            self._log(details, False, reason)
            return
        state.on, state.power_w = on, c.power_w if on else 0
        state.since, state.want_on, state.want_off = now, 0, 0

    async def set_power(self, c: Consumer, watts: int, reason: str, now: float, *, force_log: bool = False,
                        source: str | None = None) -> None:
        state = self.states.setdefault(c.id, State())
        watts = max(0, min(int(watts), c.power_w))
        starting, stopping = watts > 0 and not state.on, watts == 0 and bool(state.on)
        details = {"from": {"consumer": c.name, "power_w": state.power_w}, "to": {"consumer": c.name, "power_w": watts},
                   **({"source": source} if source else {})}
        dry = self.runtime.config.control.dry_run
        # 0 W to a heater OpenAmpere really set to power is the safe direction, also in test mode (#243)
        if dry and not (watts == 0 and state.written_w > 0):
            if starting or stopping or force_log:
                self._log(details, True, f"nicht gesendet (Testmodus): {reason}")
        else:
            if state.failures and now < state.retry_at:
                return  # not reachable: tried again later (#243)
            try:
                await self._rod(c).set_power(watts)
            except Exception as err:  # noqa: BLE001
                state.error = str(err)
                if self._failed(state, now) and (starting or force_log):
                    self._log(details, False, f"Fehler: {err}")
                return
            state.error, state.failures, state.written_w = None, 0, watts
            if dry:
                reason = f"trotz Testmodus ausgeschaltet, OpenAmpere hatte es eingeschaltet: {reason}"
            if starting or stopping or force_log or dry:
                self._log(details, False, reason)
        if starting or stopping:
            state.since = now
        state.on, state.power_w = watts > 0, watts

    async def _read_rods(self, consumers: list[Consumer]) -> None:
        """All at once: a heating rod that does not answer must not hold back the others (#351)."""
        async def read(c: Consumer) -> None:
            state = self.states.setdefault(c.id, State())
            try:
                reading = await self._rod(c).read()
            except Exception as err:  # noqa: BLE001
                state.error, state.actual_w = str(err), None
                return
            state.error = None
            state.temperature_c, state.target_c = reading.temperature_c, reading.target_c
            state.temperature2_c = reading.temperature2_c
            state.status, state.actual_w = reading.status_text, reading.power_w
            state.read_setpoint_w = reading.setpoint_w
        await asyncio.gather(*(read(c) for c in consumers if c.adjustable))

    def _price_now(self, now: float) -> float | None:
        tariffs = self.runtime.tariffs
        tariff = tariffs.at(datetime.fromtimestamp(now, self.runtime.tz).date().isoformat())
        if tariff.kind == "fixed":
            return None
        return tariffs.price_at(now, self.runtime.tz)

    def _wallbox_reserve(self) -> float:
        """Room for a waiting car when the wallbox comes first (evcc needs its minimum power to start)."""
        if self.evcc is None or not self.wallbox_first():
            return 0.0
        state = self.evcc.fresh()
        if not state:
            return 0.0
        from .evcc import min_power_w, wants_surplus
        return sum(min_power_w(lp) for lp in state["loadpoints"] if wants_surplus(lp) and not lp["charging"])

    async def _safe_off(self, consumers: list[Consumer], reason: str, now: float) -> None:
        """All at once: a device that answers slowly must not hold back switching off the others."""
        async def off(c: Consumer) -> None:
            state = self.states.get(c.id)
            if state and (state.on or state.switched_on or state.written_w):
                if c.adjustable:
                    await self.set_power(c, 0, reason, now)
                else:
                    await self.switch(c, False, reason, now)
        await asyncio.gather(*(off(c) for c in consumers))

    async def tick(self, now: float | None = None) -> None:
        async with self._lock:
            await self._tick(time.time() if now is None else now)

    async def _tick(self, now: float) -> None:
        runtime = self.runtime
        self._restore()
        await self._retire(now)
        consumers = [c for c in self.consumers if c.enabled and not c.addresses_lost]  # those wait for new addresses
        native = self.wallboxes
        wallboxes = []
        if native is not None:
            native.restore()
            await native.retire(now)
            wallboxes = native.enabled()
        if not consumers and not wallboxes:
            return
        # switching off first: heating rods that answer slowly must not hold it back (#351); status and water
        # temperature are read and shown even without control
        if not runtime.config.control.enabled:
            await asyncio.gather(self._safe_off(consumers, "Steuerung ausgeschaltet", now),
                                 *([native.release_all("Steuerung ausgeschaltet")] if wallboxes else []))
            await self._read_rods(consumers)
            await self._simulate(wallboxes, now)  # writes nothing: runs with the master switch off, too (#440)
            return
        snap = runtime.collector.latest
        if snap is None or runtime.collector.stale or snap.grid_power is None:
            await self._safe_off(consumers, "keine aktuellen Messwerte", now)  # safe state
            for wb in wallboxes:  # no surplus known: solar charging winds down after its minimum time
                await native.step(wb, 0.0, now)
            await self._read_rods(consumers)
            return
        await self._read_rods(consumers)
        dry = runtime.config.control.dry_run
        soc = snap.battery_soc or 0
        battery = snap.battery_power or 0  # + = discharging
        grid = snap.grid_power  # + = import

        def own_power(c: Consumer) -> float:
            state = self.states.get(c.id, State())
            if dry:
                return 0.0  # nothing was really switched
            if c.adjustable:
                return float(state.actual_w if state.actual_w is not None else state.power_w)
            return float(c.power_w if state.on else 0)

        # wallboxes OpenAmpere controls count like its own devices: their charging is surplus they may keep
        controlled = [wb for wb in wallboxes if native.controls(wb)]
        wallbox_w = 0.0 if dry else sum(native.power(wb, now) for wb in controlled)
        # what would be free if all our devices were off; battery charging is shared separately
        free = -grid - max(0.0, battery) + sum(own_power(c) for c in consumers) + wallbox_w - self._wallbox_reserve()
        charge = max(0.0, -battery)
        price = self._price_now(now)
        by_key = {f"c:{c.id}": c for c in consumers}

        def take(used: float) -> None:
            nonlocal free, charge
            from_free = min(max(free, 0.0), used)
            free -= from_free
            charge = max(0.0, charge - (used - from_free))

        for key in self.order()["order"]:
            if key == "wallbox":
                for wb in wallboxes:
                    if native.simulates(wb):
                        # a simulated control (#440) sees the surplus at its place in the order, as if the charger
                        # were off (its real charging added back), but takes nothing: the charger charges by itself
                        # as it is set, its real power stays in the measured house load, and what the simulation
                        # plans never happens, so other devices must neither count on it nor give way to it
                        battery_first = soc < self.evcc_priority_soc()
                        await native.step(wb, free + native.power(wb, now) + (0.0 if battery_first else charge), now)
                        continue
                    if not native.controls(wb):
                        await native.step(wb, 0.0, now)  # "manual": only lets go of it
                        continue
                    own = native.power(wb, now) if dry else 0.0  # test mode: its charging is not in `free`
                    battery_first = soc < self.evcc_priority_soc()
                    used = await native.step(wb, free + own + (0.0 if battery_first else charge), now)
                    if not dry:
                        take(used)
                continue
            c = by_key.get(key)
            if c is None:
                continue
            state = self.states.setdefault(c.id, State())
            available = free + (charge if soc >= self.battery_first_soc(c) else 0.0)
            cheap = c.price_limit_ct is not None and price is not None and price <= c.price_limit_ct
            override = self.override(c.id, now)
            if override:
                used = await self._manual(c, state, override["mode"], now)
            elif c.adjustable:
                used = await self._adjust(c, state, available, cheap, now)
            else:
                used = await self._switch_step(c, state, available, cheap, now)
            take(used)

    async def _simulate(self, wallboxes: list, now: float) -> None:
        """With the master switch off nothing is controlled, but a simulated wallbox control (#440) goes on: it sees
        the measured surplus as if the charger were off and takes nothing from it (see the order in _tick)."""
        native = self.wallboxes
        simulated = [wb for wb in wallboxes if native.simulates(wb)] if native is not None else []
        if not simulated:
            return
        snap = self.runtime.collector.latest
        fresh = snap is not None and not self.runtime.collector.stale and snap.grid_power is not None
        battery = (snap.battery_power or 0) if fresh else 0.0
        free = -snap.grid_power - max(0.0, battery) - self._wallbox_reserve() if fresh else 0.0
        charge = 0.0 if not fresh or (snap.battery_soc or 0) < self.evcc_priority_soc() else max(0.0, -battery)
        for wb in simulated:
            await native.step(wb, free + native.power(wb, now) + charge if fresh else 0.0, now)

    async def _retire(self, now: float) -> None:
        """Devices that were disabled or removed: switched off if OpenAmpere switched them on, then forgotten (#217)."""
        # remembered before a restart, or a backup was restored: switched off with the configuration it was switched
        # on with if it is not enabled any more (#243)
        configured = {c.id: c for c in self.consumers}
        for c_id in [k for k in self.states if not (k in configured and configured[k].enabled) and k not in self._retired]:
            known = configured.get(c_id) or self._known.get(c_id)
            if known is not None and self.states[c_id].switched_on:
                self._retired[c_id] = known
            else:
                self._forget(c_id)
        for c_id, c in list(self._retired.items()):
            if c.addresses_lost and c_id not in configured:
                # removed while its switch addresses could not be read: it can never be switched off (#392)
                state = self.states.get(c_id)
                if state and state.switched_on:
                    self._log({"from": {"consumer": c.name}, "to": {"consumer": c.name, "on": False}}, False,
                              "Schaltadressen nicht lesbar, OpenAmpere kann es nicht ausschalten")
                self._retired.pop(c_id, None)
                self._forget(c_id)
        # all at once: a device that answers slowly must not hold back switching off the others
        await asyncio.gather(*(self._retire_one(c_id, c, now) for c_id, c in list(self._retired.items())))

    async def _retire_one(self, c_id: str, c: Consumer, now: float) -> None:
        state = self.states.get(c_id)
        if state and state.failures and now - state.failing_since > GIVE_UP_S:
            self._log({"from": {"consumer": c.name}, "to": {"consumer": c.name, "on": False}}, False,
                      "seit einem Tag nicht erreichbar, OpenAmpere schaltet es nicht mehr")
        elif state and c.adjustable and (state.power_w or state.written_w):
            await self.set_power(c, 0, "Gerät deaktiviert, entfernt oder geändert", now)
            if state.written_w:
                return  # not reachable: again later
        elif state and (state.on or state.switched_on):
            await self.switch(c, False, "Gerät deaktiviert, entfernt oder geändert", now)
            if state.switched_on:
                return
        self._retired.pop(c_id, None)  # also when it was enabled again meanwhile (#243)
        self._forget(c_id)

    async def _manual(self, c: Consumer, state: State, mode: str, now: float) -> float:
        on = mode == "boost"
        reason = "von Hand: volle Leistung" if on else "von Hand: aus"
        if c.adjustable:
            if state.power_w != (c.power_w if on else 0):
                await self.set_power(c, c.power_w if on else 0, reason, now)
            elif on:
                await self.set_power(c, c.power_w, reason, now)  # keep-alive within the device's control timeout
            return float(state.power_w)
        if state.on is None or bool(state.on) != on:  # also when unknown after a restart (#243)
            await self.switch(c, on, reason, now)
        return float(c.power_w if state.on else 0)

    async def _adjust(self, c: Consumer, state: State, available: float, cheap: bool, now: float) -> float:
        running = bool(state.on)
        if cheap:
            target, reason = c.power_w, "günstiger Strompreis"
        elif available - ADJUST_MARGIN_W >= (ADJUST_STEP_W if running else c.min_power_w):
            target, reason = min(c.power_w, available - ADJUST_MARGIN_W), f"Überschuss {available:.0f} W"
        else:
            target, reason = 0, f"kein Überschuss ({available:.0f} W)"
        if target and not running:
            state.want_on += 1
            if state.want_on < CONFIRM_TICKS or (state.since and now - state.since < c.min_off_min * 60):
                return 0.0
        state.want_on = 0
        if running and not target and now - state.since < c.min_on_min * 60:
            target = ADJUST_STEP_W  # keep the minimum run time with the smallest step
        if target > state.power_w:
            target = state.power_w + 0.7 * (target - state.power_w)  # ramp up gently, react fast downwards
        target = int(round(target / ADJUST_STEP_W) * ADJUST_STEP_W)
        await self.set_power(c, target, reason, now)
        return float(state.power_w)

    async def _switch_step(self, c: Consumer, state: State, available: float, cheap: bool, now: float) -> float:
        if state.on is None and state.switched_on:
            # after a restart it may be on or off (#243): send what is wanted now, once
            wanted = cheap or available >= c.power_w
            await self.switch(c, wanted, "nach dem Neustart abgeglichen", now)
            return float(c.power_w if state.on else 0)
        if state.on:
            if cheap or available >= c.power_w:
                state.want_off = 0
            else:
                state.want_off += 1
                if state.want_off >= CONFIRM_TICKS and now - state.since >= c.min_on_min * 60:
                    await self.switch(c, False, f"zu wenig Überschuss ({available:.0f} W)", now)
        else:
            if cheap or available >= c.power_w + MARGIN_W:
                if state.since and now - state.since < c.min_off_min * 60:
                    state.want_on = 0
                else:
                    state.want_on += 1
                    if state.want_on >= CONFIRM_TICKS:
                        await self.switch(c, True, "günstiger Strompreis" if cheap else f"Überschuss {available:.0f} W", now)
            else:
                state.want_on = 0
        return float(c.power_w if state.on else 0)

    async def stop(self) -> None:
        """On shutdown: adjustable devices to 0 (their own timeout would do it as well)."""
        for state in self.states.values():
            state.retry_at = 0.0  # the last try, whenever the one before was
        await self._safe_off([c for c in self.consumers if c.adjustable], "OpenAmpere wird beendet", time.time())
        for _key, rod in self._rods.values():
            rod.close()


REPORT_KINDS = {"mypv": "Heizstab von my-PV", "shelly2": "Shelly (ab 2. Generation)", "shelly1": "Shelly (1. Generation)",
                "http": "eigene Schaltadresse"}
REPORT_MODES = {None: "Automatik", "boost": "volle Leistung (von Hand)", "off": "aus (von Hand)"}


def report_markdown(consumer: dict) -> list[str]:
    """One device in the diagnostics report as text for an issue (German, like the rest of the report)."""
    def shown(key: str, unit: str) -> str:
        value = consumer.get(key)
        return "–" if value is None else f"{value} {unit}".replace(".", ",")

    on = {None: "unbekannt", True: "an", False: "aus"}[consumer["on"]]
    lines = [f"- Art: {REPORT_KINDS.get(consumer['kind'], consumer['kind'])}, "
             f"eingeschaltet in OpenAmpere: {'ja' if consumer['enabled'] else 'nein'}, "
             f"Betrieb: {REPORT_MODES.get(consumer['override'], consumer['override'])}",
             f"- Zustand: {on}, von OpenAmpere eingeschaltet: {'ja' if consumer['switched_on'] else 'nein'}, "
             f"Fehlversuche: {consumer['failures']}"]
    if consumer["kind"] == "mypv":
        if consumer.get("error") and consumer.get("status"):
            lines.append("- Der Heizstab antwortet gerade nicht richtig: Status, gemeldete Vorgabe und Temperaturen "
                         "stammen vom letzten erfolgreichen Lesen.")
        lines += [f"- Status des Heizstabs: {consumer.get('status') or 'noch nicht gelesen'}, "
                  f"Modbus-Geräte-ID {consumer.get('unit')}",
                  f"- Leistung: Vorgabe {shown('setpoint_w', 'W')}, zuletzt geschrieben {shown('written_w', 'W')}, "
                  f"vom Heizstab gemeldete Vorgabe {shown('read_setpoint_w', 'W')}, "
                  f"geschätzte Aufnahme {shown('estimated_w', 'W')} (nicht gemessen)",
                  f"- Temperaturen: Wasser {shown('temperature_c', '°C')}, zweiter Fühler "
                  f"{shown('temperature2_c', '°C')}, Ziel {shown('target_c', '°C')}"]
    if consumer.get("addresses_lost"):
        lines.append("- Schaltadressen: nicht lesbar, neu eintragen")
    if consumer.get("error"):
        lines.append(f"- Meldung: {consumer['error']}")
    return lines
