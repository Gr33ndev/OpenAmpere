# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""When the inverter resets its daily counters (diagnostics, #731): only a drop between readings close together that
stays low counts, not one seen first after a connection gap or a single wrong reading."""

from openampere.collector import DAILY_RESETS, Collector
from openampere.drivers.base import EnergyCounters, Snapshot
from openampere.storage import Storage

T0 = 1_780_000_200.0


def collector(tmp_path) -> Collector:
    return Collector(None, Storage(tmp_path / "t.db"), 10, 30)  # type: ignore[arg-type]


def feed(c: Collector, *readings: tuple[float, float | None]) -> list[float]:
    for ts, pv in readings:
        c._watch_daily_reset(Snapshot(timestamp=T0 + ts, today=EnergyCounters(pv=pv)))
    return [ts - T0 for ts in c.storage.get_meta(DAILY_RESETS) or []]


def test_a_reset_between_close_readings_counts_with_its_own_time(tmp_path):
    assert feed(collector(tmp_path), (0, 30_000), (10, 30_000), (20, 0), (30, 0), (40, 10)) == [20]


def test_a_drop_seen_first_after_a_gap_does_not_count(tmp_path):
    """The connection broke before midnight and came back after it: the reconnect is not the time of the reset."""
    assert feed(collector(tmp_path), (0, 30_000), (3600, 0), (3610, 0), (3620, 0)) == []


def test_a_single_wrong_reading_is_no_reset(tmp_path):
    assert feed(collector(tmp_path), (0, 12_000), (10, 0), (20, 12_010), (30, 12_020)) == []


def test_small_steps_and_missing_values_change_nothing(tmp_path):
    c = collector(tmp_path)
    assert feed(c, (0, 12_000), (10, 11_980), (20, None), (30, 12_000)) == []
    assert feed(c, (40, 0), (50, None), (60, 0)) == [40]  # a reading without the counter is skipped


def test_the_last_ten_are_kept(tmp_path):
    c = collector(tmp_path)
    readings = []
    for day in range(12):
        base = day * 100
        readings += [(base, 5000), (base + 10, 0), (base + 20, 0)]
    assert feed(c, *readings) == [day * 100 + 10 for day in range(2, 12)]
