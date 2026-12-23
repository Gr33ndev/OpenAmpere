# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Measuring devices (#751): an energy meter in the supply of one device, e.g. a Shelly Pro 3EM in front of a heat
pump. OpenAmpere only reads them, it never switches anything here; switching (SG Ready) stays with the switched
devices in consumers.py.

Their power is part of the house load the inverter measures: the app shows the device on its own and the household as
what the devices do not use, so nothing is counted twice. A meter that does not answer counts 0 W and shows an error,
never an old value.

Shelly Gen2 and newer, local RPC API (Shelly's public API documentation):
- "shelly_em": EM.GetStatus?id=<channel>, total_act_power in W (three-phase profile of the Pro 3EM and 3EM),
- "shelly_em1": EM1.GetStatus?id=<channel>, act_power in W (one-phase profile, Pro EM, EM Gen3).

First generation (#778), which has no RPC API (Shelly's public Gen1 API documentation):
- "shelly_3em_gen1": /status, total_power in W (Shelly 3EM, the sum of its three channels),
- "shelly_emeter_gen1": /emeter/<channel>, power in W (one channel of a Shelly 3EM or Shelly EM).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

from .consumers import HOST, _failure
from .outbound import fetch_within
from .runtime import Runtime

log = logging.getLogger(__name__)

KINDS = ("shelly_em", "shelly_em1", "shelly_3em_gen1", "shelly_emeter_gen1")
GEN1 = ("shelly_3em_gen1", "shelly_emeter_gen1")
POWER_FIELD = {"shelly_em": "total_act_power", "shelly_em1": "act_power", "shelly_3em_gen1": "total_power",
               "shelly_emeter_gen1": "power"}
MAX_METERS = 8
TIMEOUT_S, DEADLINE_S, LIMIT = 4, 6, 16_384
MAX_W = 100_000  # a larger value is a misreading, not a device in a house
META = "submeters"
STALE_S = 120  # a reading older than this (the loop stalled) counts as none


@dataclass
class SubMeter:
    name: str
    host: str = ""
    kind: str = "shelly_em"  # one of KINDS
    channel: int = 0  # the id of the EM or EM1 component or the Gen1 channel; unused for shelly_3em_gen1
    heat_pump: bool = True  # shown as a heat pump, otherwise as another device
    consumer: str = ""  # the switched device it measures (e.g. the SG Ready relay of the heat pump), "" for none
    enabled: bool = True
    id: str = field(default_factory=lambda: secrets.token_hex(4))


@dataclass
class Reading:
    power_w: float | None = None
    error: str | None = None
    at: float = 0.0


def validate(raw: object) -> list[SubMeter]:
    if not isinstance(raw, list) or len(raw) > MAX_METERS:
        raise ValueError(f"Höchstens {MAX_METERS} Messgeräte.")
    meters = []
    for item in raw:
        try:
            m = SubMeter(**{k: v for k, v in item.items() if k in SubMeter.__dataclass_fields__})
            m.name, m.host, m.id = str(m.name).strip()[:40], str(m.host).strip(), str(m.id)
            m.channel, m.heat_pump, m.enabled = int(m.channel), bool(m.heat_pump), bool(m.enabled)
            m.consumer = str(m.consumer or "")[:40]
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Ungültige Angaben bei einem Messgerät.") from None
        if not m.name:
            raise ValueError("Bitte jedem Messgerät einen Namen geben.")
        if m.kind not in KINDS:
            raise ValueError(f"{m.name}: Unbekannte Art des Messgeräts.")
        if not HOST.fullmatch(m.host):  # becomes part of the address that is read
            raise ValueError(f"{m.name}: Bitte die IP-Adresse des Messgeräts angeben.")
        if not 0 <= m.channel <= 2:
            raise ValueError(f"{m.name}: Der Kanal muss 0, 1 oder 2 sein.")
        meters.append(m)
    if len({m.id for m in meters}) != len(meters):
        raise ValueError("Ungültige Angaben bei einem Messgerät.")
    return meters


def status_url(m: SubMeter) -> str:
    if m.kind == "shelly_3em_gen1":
        return f"http://{m.host}/status"
    if m.kind == "shelly_emeter_gen1":  # never with reset_totals, that would clear the energy counters
        return f"http://{m.host}/emeter/{m.channel}"
    method = "EM.GetStatus" if m.kind == "shelly_em" else "EM1.GetStatus"
    return f"http://{m.host}/rpc/{method}?id={m.channel}"


def _broken_channel(m: SubMeter, data: dict) -> bool:
    """A Gen1 Shelly marks a channel that does not measure properly; the sum of the 3EM would then be too low."""
    channels = data.get("emeters") if m.kind == "shelly_3em_gen1" else [data]
    return any(isinstance(c, dict) and c.get("is_valid") is False
               for c in (channels if isinstance(channels, list) else []))


def parse_power(m: SubMeter, body: bytes) -> float:
    """The active power in W; ValueError with a text for the owner when the answer holds none."""
    try:
        data = json.loads(body)
        value = data[POWER_FIELD[m.kind]]
    except (ValueError, TypeError, KeyError):
        if m.kind in GEN1:
            reason = "Das Messgerät liefert keine Leistung. Bitte prüfe unter „Erweitert“ die Messart und den Kanal."
        elif m.kind == "shelly_em":
            reason = "Das Messgerät liefert keine Leistung. Bitte prüfe den Kanal oder stelle die Messart auf „Einphasig (EM1)“."
        else:
            reason = "Das Messgerät liefert keine Leistung. Bitte prüfe den Kanal oder stelle die Messart auf „Dreiphasig (EM)“."
        raise ValueError(reason) from None
    if m.kind in GEN1 and _broken_channel(m, data):
        raise ValueError("Der Shelly meldet, dass einer seiner Messkanäle nicht richtig misst. Bitte prüfe die "
                         "Messklemmen und die Anzeige in der Shelly-App.")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or abs(value) > MAX_W:
        raise ValueError("Das Messgerät liefert keinen gültigen Wert für die Leistung.")
    return float(value)


def read_power(m: SubMeter) -> float:
    """Blocking: reads the power once. ValueError with a text for the owner, never the address or the error text."""
    request = urllib.request.Request(status_url(m), headers={"User-Agent": "OpenAmpere"})
    try:
        status, _, _, body = fetch_within(request, timeout=TIMEOUT_S, deadline=DEADLINE_S, limit=LIMIT,
                                          redirect=False, handlers=(urllib.request.ProxyHandler({}),))
    except urllib.error.HTTPError as err:  # an answer, only not a reading: its status says why
        err.close()
        status, body = err.code, b""
    except Exception as err:  # noqa: BLE001 - turned into fixed words, the text could hold the address
        reason = _failure(err)
        raise ValueError(f"Messgerät nicht erreichbar: {reason}.") from None
    if status == 401:
        raise ValueError("Der Shelly verlangt ein Passwort. Bitte schalte in der Shelly-App unter Einstellungen den "
                         "Passwortschutz (Authentifizierung) aus. OpenAmpere liest nur.")
    if status == 404 and m.kind in GEN1:  # a newer Shelly, or a channel this one does not have
        raise ValueError("Das Gerät kennt diese Abfrage nicht (HTTP-Status 404). Bitte prüfe unter „Erweitert“ die "
                         "Messart und den Kanal: Ein Shelly EM der 1. Generation hat nur die Kanäle 0 und 1, neuere "
                         "Shelly brauchen „Dreiphasig (EM)“ oder „Einphasig (EM1)“.")
    if status == 404:  # a first-generation Shelly, or a device that is no Shelly meter
        raise ValueError("Das Gerät kennt diese Abfrage nicht (HTTP-Status 404). Bitte prüfe unter „Erweitert“ die "
                         "Messart: Für einen Shelly 3EM oder Shelly EM der 1. Generation gibt es dort eigene Einträge.")
    if status != 200:
        raise ValueError(f"Messgerät nicht erreichbar: das Gerät meldet HTTP-Status {status}.")
    return parse_power(m, body)


class SubMeters:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.readings: dict[str, Reading] = {}

    @property
    def meters(self) -> list[SubMeter]:
        """Checked like a change in the app also when read: the stored list may come from a restored backup."""
        stored = self.runtime.storage.get_meta(META) or []
        meters = []
        for raw in stored if isinstance(stored, list) else []:
            try:
                meters += validate([raw])
            except ValueError as err:
                log.warning("stored measuring device ignored: %s", err)
        return meters

    def save(self, raw: object) -> list[SubMeter]:
        meters = validate(raw)
        self.runtime.storage.set_meta(META, [asdict(m) for m in meters])
        kept = {m.id for m in meters}
        self.readings = {k: v for k, v in self.readings.items() if k in kept}
        return meters

    def view(self) -> dict:
        return {"meters": [{**asdict(m), "reading": asdict(self.readings.get(m.id, Reading()))} for m in self.meters]}

    async def refresh(self, now: float | None = None) -> None:
        """All at once and in threads: a meter that does not answer must not hold back the others or the loop."""
        now = time.time() if now is None else now

        async def read(m: SubMeter) -> None:
            try:
                power = await asyncio.to_thread(read_power, m)
            except ValueError as err:
                self.readings[m.id] = Reading(None, str(err), now)
                return
            self.readings[m.id] = Reading(power, None, now)
        await asyncio.gather(*(read(m) for m in self.meters if m.enabled))

    @staticmethod
    async def test(raw: object) -> float:
        """Reads a meter as entered in the app, before it is saved."""
        (m,) = validate([raw])
        return await asyncio.to_thread(read_power, m)

    def power(self, m: SubMeter) -> float:
        """The power drawn now; 0 W without a reading (no old value). A meter fed backwards counts 0 W too."""
        reading = self.readings.get(m.id)
        if reading is None or reading.power_w is None or reading.at < time.time() - STALE_S:
            return 0.0
        return max(0.0, reading.power_w)

    def measured(self, consumer_id: str) -> float | None:
        """The measured power of a switched device a meter is linked to (#751); None without a fresh reading."""
        for m in self.meters:
            reading = self.readings.get(m.id)
            if m.enabled and m.consumer == consumer_id and reading and reading.power_w is not None \
                    and reading.at >= time.time() - STALE_S:
                return max(0.0, reading.power_w)
        return None

    def error(self, consumer_id: str) -> str | None:
        """Why the meter linked to a switched device gives no value: shown on that device's card (#752)."""
        for m in self.meters:
            reading = self.readings.get(m.id)
            if m.enabled and m.consumer == consumer_id and reading and reading.error:
                return reading.error
        return None

    def live(self, linked: set[str] = frozenset()) -> list[dict]:
        """linked: switched devices that are set up: a meter linked to one shows its power there, not twice."""
        devices = []
        for m in self.meters:
            if not m.enabled or m.consumer in linked:
                continue
            reading = self.readings.get(m.id, Reading())
            power = self.power(m)
            devices.append({
                "key": f"m:{m.id}", "id": m.id, "source": "meter", "name": m.name,
                "kind": "heat_pump" if m.heat_pump else "switch", "enabled": True,
                "power_w": power, "active": power > 0, "on": None, "temperature_c": None, "target_c": None,
                "status": None, "error": reading.error, "override": None, "connected": None,
                "soc": None, "range_km": None,
            })
        return devices
