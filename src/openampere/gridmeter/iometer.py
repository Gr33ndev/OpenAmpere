# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""IOmeter: the grid meter read by a meter reader in the home network, without the grid operator (#740).

An IOmeter has two parts: the "Core" on the optical interface of the meter and the "Bridge" in the home network. The
Bridge has a documented local HTTP API (IOmeter's public example repository "iometer-local-api-example", doc/api.md;
facts only, no code taken over): GET http://<bridge>/v1/reading answers with the meter's registers by OBIS code, the
counters 1.8.0 (grid import) and 2.8.0 (feed-in) in Wh, and the time of the reading. A field the meter does not send
is left out. The Bridge serves at most four requests at a time and answers 503 or 408 when busy.

The meter has no history, only the counters as they are now. OpenAmpere reads them every few minutes and keeps the
last reading. When a reading falls on a new day, the counter at midnight is interpolated between the reading before
and the one after, if they are at most MAX_GAP apart. A day's energy is the difference of the counters at its two
midnights; a day without both stays unknown, never 0.
"""

from __future__ import annotations

import http.client
import json
import time as clock
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from ..outbound import fetch_within, in_home_network
from .base import Meter, Provider, ProviderError

OBIS = {"import": "01-00:01.08.00*ff", "export": "01-00:02.08.00*ff"}
TO_WH = {"wh": 1.0, "kwh": 1000.0}
EVERY_S = 300  # a reading every five minutes keeps the interpolated midnight within minutes
MAX_GAP = timedelta(hours=1)  # readings further apart around midnight: the day stays unknown
KEEP_DAYS = 400  # like the customer portals: the running billing year and a bit of the one before
TIMEOUT_S = 5
DEADLINE_S = 15
MAX_ANSWER_BYTES = 64 * 1024  # a reading is well under 1 kB
FALLBACK_TZ = ZoneInfo("Europe/Berlin")


class IOmeter(Provider):
    key = "iometer"
    label = "IOmeter"
    portal = ""
    login = "host"
    every_s = EVERY_S

    def __init__(self, host: str, port: int = 80) -> None:
        super().__init__("", "")
        self.host, self.port = host, port

    @classmethod
    def create(cls, cfg) -> IOmeter:
        return cls(cfg.host)

    @classmethod
    def ready(cls, cfg) -> bool:
        return bool(cfg.host)

    def _url(self) -> str:
        host = self.host if self.host.startswith("[") or ":" not in self.host else f"[{self.host}]"
        return f"http://{host}:{self.port}/v1/reading"

    def _read(self) -> tuple[datetime, dict[str, float]]:
        """The time of the reading and the counters in Wh by kind ("import", "export")."""
        if not in_home_network(self.host.strip("[]")):
            raise ProviderError("Das IOmeter muss im Heimnetz sein. Bitte seine IP-Adresse im Heimnetz eintragen.")
        request = urllib.request.Request(self._url(), headers={"User-Agent": "OpenAmpere", "Accept": "application/json"})
        try:
            status, _, _, body = fetch_within(request, timeout=TIMEOUT_S, deadline=DEADLINE_S, limit=MAX_ANSWER_BYTES,
                                              redirect=False, handlers=(urllib.request.ProxyHandler({}),))
        except urllib.error.HTTPError as err:
            err.close()
            if err.code in (408, 503):
                raise ProviderError("Das IOmeter ist gerade ausgelastet. OpenAmpere versucht es gleich nochmal.") from err
            status = err.code
            raise ProviderError(f"Das IOmeter antwortet mit Fehler {status}. Ist die Firmware aktuell?") from err
        except (TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException) as err:
            raise ProviderError("Das IOmeter ist nicht erreichbar. Bitte die Adresse prüfen und ob die Bridge im "
                                "WLAN ist.") from err
        if status != 200:
            raise ProviderError(f"Das IOmeter antwortet mit Fehler {status}. Ist die Firmware aktuell?")
        return parse_reading(body)

    def meters(self) -> list[Meter]:
        moment, counters = self._read()
        if not counters:
            raise ProviderError("Das IOmeter liefert keinen Zählerstand. Ist der Lesekopf am Zähler angebracht und "
                                "der Zähler freigeschaltet (PIN)?")
        now = self.now or clock.time()
        # the Bridge's time only says whether the reading is new; it is recorded at OpenAmpere's own time, read every
        # few minutes: a Bridge clock that is off, or jumps back, must neither skip readings nor move energy into
        # another day (#747)
        if moment.isoformat() != self.state.get("bridge_time"):
            self.state["bridge_time"] = moment.isoformat()
            self.record(datetime.fromtimestamp(now, timezone.utc), counters)
            self.state["moved_at"] = now
        elif "moved_at" not in self.state:
            self.state["moved_at"] = now
        elif now - self.state["moved_at"] > MAX_GAP.total_seconds():
            # the Bridge answers, but the Core brings no new readings: every day would stay unknown unnoticed
            raise ProviderError("Das IOmeter liefert seit über einer Stunde keinen neuen Zählerstand. Bitte den "
                                "Lesekopf am Zähler und die Batterie des IOmeter Core prüfen.")
        return [Meter(id="meter", name=self.label, kinds=[k for k in OBIS if k in counters])]

    def record(self, moment: datetime, counters: dict[str, float]) -> None:
        """Takes a reading: the counter at each midnight since the last reading, then the reading as the last one."""
        tz = self.tz or FALLBACK_TZ
        last, days = self.state.setdefault("last", {}), self.state.setdefault("midnights", {})
        for kind, value in counters.items():
            known = days.setdefault(kind, {})
            before = last.get(kind)
            if before:
                at, counter = datetime.fromisoformat(before[0]), float(before[1])
                if moment <= at:  # the same reading again, or one from before
                    continue
                if value >= counter and moment - at <= MAX_GAP:  # a lower value: a new meter, nothing to bridge
                    day = at.astimezone(tz).date() + timedelta(days=1)
                    while (midnight := datetime.combine(day, time(), tz)) <= moment:
                        share = (midnight - at) / (moment - at)
                        known[day.isoformat()] = round(counter + (value - counter) * share, 1)
                        day += timedelta(days=1)
            last[kind] = [moment.isoformat(), value]
            oldest = (moment.astimezone(tz).date() - timedelta(days=KEEP_DAYS)).isoformat()
            for old in [d for d in known if d < oldest]:
                del known[old]

    def daily(self, meter: Meter, kind: str, first: date, last: date) -> dict[str, float]:
        known = self.state.get("midnights", {}).get(kind, {})
        result = {}
        day = first
        while day < last:
            start, end = known.get(day.isoformat()), known.get((day + timedelta(days=1)).isoformat())
            if start is not None and end is not None and end >= start:
                result[day.isoformat()] = round((end - start) / 1000, 3)
            day += timedelta(days=1)
        return result


def parse_reading(body: bytes) -> tuple[datetime, dict[str, float]]:
    """Time and counters (Wh by kind) of an answer of /v1/reading."""
    try:
        reading = json.loads(body)["meter"]["reading"]
        moment = datetime.fromisoformat(str(reading["time"]).replace("Z", "+00:00"))
        registers = reading.get("registers") or []
    except (ValueError, KeyError, TypeError) as err:
        raise ProviderError("Das IOmeter hat eine unerwartete Antwort geschickt. Bitte ein Issue öffnen.") from err
    if moment.tzinfo is None:
        raise ProviderError("Das IOmeter hat eine unerwartete Antwort geschickt. Bitte ein Issue öffnen.")
    counters = {}
    for register in registers:
        if not isinstance(register, dict):
            continue
        kind = next((k for k, code in OBIS.items() if str(register.get("obis", "")).lower() == code), None)
        factor = TO_WH.get(str(register.get("unit", "")).lower())
        value = register.get("value")
        if kind and factor and isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            counters[kind] = float(value) * factor
    return moment, counters
