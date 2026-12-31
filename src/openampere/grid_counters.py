# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Grid energy when the inverter's own grid counters do not measure the grid connection (#812).

On some SAJ the live grid power is right, but the counters for import and export follow what the inverter itself
gives, not what flows at the grid connection. The day values of the grid are wrong then, and the consumption, which is
worked out from them, too. OpenAmpere compares both all the time. With the owner's setting it counts the grid energy
from the live power instead.

The totals go on without a jump when the setting changes: once it was switched on, OpenAmpere keeps lifetime counters
of its own, which grow by the integral of the power or, switched off again, by the inverter's counters."""

from __future__ import annotations

from .drivers.base import Snapshot, energy_balance
from .storage import MAX_INTEGRATION_GAP_S

FLOWS = ("grid_import", "grid_export")
KEEP_S = 7 * 86400  # the comparison looks back about this long: older energy counts half
MIN_S = 3 * 3600  # shorter or with less energy than MIN_WH, the comparison says nothing
MIN_WH = 2000
MAX_SHARE = 0.4  # counter and power may differ by this share of the larger one (sampling, counter steps)


def _powers(snap: Snapshot) -> dict[str, float] | None:
    grid = snap.grid_power
    return None if grid is None else {"grid_import": max(0.0, grid), "grid_export": max(0.0, -grid)}


class GridCounters:
    """Compares the grid counters of one inverter with its grid power, and replaces them when the owner wants it."""

    def __init__(self, storage, key: str) -> None:
        self.storage, self.key = storage, key
        state = storage.get_meta(key) if storage is not None else None
        self.state: dict = state if isinstance(state, dict) else {}

    def add(self, snap: Snapshot, from_power: bool) -> None:
        """Takes one reading; with from_power, or once that was on, its grid counters are OpenAmpere's own."""
        counters = {f: getattr(snap.totals, f) for f in FLOWS}
        if any(v is None for v in counters.values()):
            return
        state = self.state
        before, watts, last_ts = state.get("counters"), state.get("w"), state.get("ts")
        if before and any(counters[f] == 0 and before[f] > 100 for f in FLOWS):
            return  # the device is starting: the storage ignores this reading as well
        by_counter = {f: max(0.0, counters[f] - before[f]) for f in FLOWS} if before else dict.fromkeys(FLOWS, 0.0)
        dt = snap.timestamp - last_ts if last_ts is not None else 0.0
        by_power = None
        if watts and 0 < dt <= MAX_INTEGRATION_GAP_S:  # not across a gap: a guess would be wrong
            by_power = {f: watts[f] * dt / 3600 for f in FLOWS}
            self._compare(by_counter, by_power, dt)
        if from_power and "total" not in state:
            state["total"] = dict(before or counters)  # goes on from the inverter's counters
        if "total" in state:
            grown = (by_power or {}) if from_power else by_counter
            for f in FLOWS:
                state["total"][f] += grown.get(f, 0.0)
                setattr(snap.totals, f, round(state["total"][f], 1))
            self._balance(snap.totals)
        if from_power:  # the inverter's day counters are as wrong as its totals
            snap.today.grid_import = snap.today.grid_export = None
            self._balance(snap.today)
        state.update(counters=counters, w=_powers(snap), ts=snap.timestamp)
        if self.storage is not None:
            self.storage.keep_with_next_snapshot(self.key, state)  # with the reading: one write per poll, not two

    @staticmethod
    def _balance(counters) -> None:
        balance = energy_balance(counters.__dict__)
        counters.consumption = None if balance is None else max(0.0, balance)

    def _compare(self, by_counter: dict[str, float], by_power: dict[str, float], dt: float) -> None:
        check = self.state.setdefault("check", {"s": 0.0, "counter": dict.fromkeys(FLOWS, 0.0),
                                                "power": dict.fromkeys(FLOWS, 0.0)})
        if check["s"] > KEEP_S:
            check["s"] /= 2
            for part in ("counter", "power"):
                check[part] = {f: v / 2 for f, v in check[part].items()}
        check["s"] += dt
        for f in FLOWS:
            check["counter"][f] += by_counter[f]
            check["power"][f] += by_power[f]

    def check(self) -> dict | None:
        """Import and export in Wh over the same recent time, by the inverter's counters and by the live power, and
        whether they are too far apart for one and the same meter; None while there is too little to tell."""
        check = self.state.get("check")
        if not check or check["s"] < MIN_S or sum(check["power"].values()) < MIN_WH:
            return None
        differs = any(abs(check["counter"][f] - check["power"][f])
                      > max(MIN_WH / 2, MAX_SHARE * max(check["counter"][f], check["power"][f])) for f in FLOWS)
        return {"hours": round(check["s"] / 3600), "differs": differs,
                "counter": {f: round(check["counter"][f]) for f in FLOWS},
                "power": {f: round(check["power"][f]) for f in FLOWS}}
