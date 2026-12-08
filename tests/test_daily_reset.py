# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""When the inverter resets its daily counters (diagnostics, #731): only a drop between readings close together that
stays low counts, not one seen first after a connection gap or a single wrong reading."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from openampere.collector import DAILY_RESETS, Collector
from openampere.diagnostics import reset_on_time
from openampere.drivers.base import EnergyCounters, Snapshot
from openampere.storage import Storage

T0 = 1_780_000_200.0


def collector(tmp_path) -> Collector:
    return Collector(None, Storage(tmp_path / "t.db"), 10, 30)  # type: ignore[arg-type]


def feed(c: Collector, *readings: tuple[float, float | None]) -> list[float]:
    for ts, pv in readings:
        c._watch_daily_reset(Snapshot(timestamp=T0 + ts, today=EnergyCounters(pv=pv)))
    return [reset["ts"] - T0 for reset in c.storage.get_meta(DAILY_RESETS) or []]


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


def test_the_reading_before_is_stored_with_the_reset(tmp_path):
    c = collector(tmp_path)
    feed(c, (0, 30_000), (200, 0), (210, 0))  # a gap of a few minutes, still close enough to count
    assert c.storage.get_meta(DAILY_RESETS) == [{"ts": T0 + 200, "since": T0}]


TZ = ZoneInfo("Europe/Berlin")


def at(hour: int, minute: int, second: int = 0, day: int = 2) -> float:
    return datetime(2026, 6, day, hour, minute, second, tzinfo=TZ).timestamp()


@pytest.mark.parametrize(("since", "ts", "on_time"), [
    (at(23, 59, 50, day=1), at(0, 0), True),
    (at(0, 1), at(0, 1, 10), True),
    (at(23, 58, 30, day=1), at(0, 3, 20), True),  # a gap of a few minutes across midnight (#731)
    (at(0, 2, 50), at(0, 3, 30), True),  # the reset can have been at 00:02:5x
    (at(0, 3), at(0, 3, 10), False),
    (at(6, 47), at(6, 47, 10), False),  # the inverter's clock is off
])
def test_a_reset_is_on_time_when_its_readings_include_the_first_minutes(since, ts, on_time):
    assert reset_on_time({"ts": ts, "since": since}, TZ) is on_time
    assert reset_on_time({"ts": ts + timedelta(days=1).total_seconds(), "since": since + 86400}, TZ) is on_time


@pytest.mark.parametrize(("resets", "status"), [
    ([], "info"),
    ([{"ts": at(0, 3, 20), "since": at(23, 58, 30, day=1)}], "ok"),
    ([{"ts": at(0, 3, 20), "since": at(23, 58, 30, day=1)}, {"ts": at(6, 47, 10), "since": at(6, 47)}], "warn"),
])
def test_the_diagnostics_warn_only_about_resets_off_midnight(tmp_path, resets, status):
    from openampere.diagnostics import Diagnostics
    from openampere.runtime import Runtime
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    runtime.config.timezone = "Europe/Berlin"
    runtime.storage.set_meta(DAILY_RESETS, resets)
    check = next(c for c in Diagnostics(runtime)._history_checks() if c.id == "daily_reset")
    assert check.status == status
