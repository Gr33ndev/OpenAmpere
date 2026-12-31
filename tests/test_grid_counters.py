# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Grid energy from the live power when the inverter's grid counters do not measure the grid connection (#812)."""

import asyncio

import pytest

from openampere.diagnostics import Diagnostics
from openampere.drivers.base import EnergyCounters, Snapshot
from openampere.grid_counters import GridCounters
from openampere.runtime import Runtime
from openampere.simulator import SajSimulatedInverter
from openampere.storage import Storage


async def serve(sim):
    server = await asyncio.start_server(sim.serve_client, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


T0 = 1_780_000_200.0  # a quarter hour's start, after the plausible-clock limit


def snap(minute: float, grid_w: float | None = 6000.0, *, imported: float = 1_000_000.0,
         exported: float = 2_000_000.0) -> Snapshot:
    """A house drawing grid_w while the PV gives 1 kW. The counters are what the inverter says."""
    pv = 3_000_000.0 + minute * 1000 / 60
    return Snapshot(timestamp=T0 + minute * 60, pv_power=1000, grid_power=grid_w, battery_power=0, battery_soc=50,
                    totals=EnergyCounters(pv=pv, grid_import=imported, grid_export=exported, battery_charge=0,
                                          battery_discharge=0),
                    today=EnergyCounters(pv=100, grid_import=0, grid_export=100, battery_charge=0,
                                         battery_discharge=0)).sanitize()


def wrong(minute: float) -> Snapshot:
    """The counters of the report: the export follows the inverter's output, the import stands still."""
    return snap(minute, exported=2_000_000.0 + minute * 1000 / 60)


def test_counters_that_follow_the_inverter_are_noticed():
    counters = GridCounters(None, "grid_counters")
    for minute in range(120):
        counters.add(wrong(minute), False)
    assert counters.check() is None  # two hours say too little
    for minute in range(120, 300):
        counters.add(wrong(minute), False)
    check = counters.check()
    assert check is not None and check["differs"]
    assert check["counter"]["grid_import"] == 0 and check["power"]["grid_import"] == pytest.approx(6000 * 299 / 60, abs=1)


def test_right_counters_do_not_differ_and_stay_as_they_are():
    counters = GridCounters(None, "grid_counters")
    for minute in range(300):
        reading = snap(minute, imported=1_000_000.0 + minute * 100)  # 6 kW
        counters.add(reading, False)
        assert reading.totals.grid_import == 1_000_000.0 + minute * 100
    check = counters.check()
    assert check is not None and not check["differs"]


def test_a_gap_is_left_out_of_both_sides():
    """The counter goes on while OpenAmpere is away, the power is not known then."""
    counters = GridCounters(None, "grid_counters")
    for minute in [*range(200), *range(2000, 2200)]:
        counters.add(snap(minute, imported=1_000_000.0 + minute * 100), False)
    check = counters.check()
    assert check is not None and not check["differs"]
    assert check["power"]["grid_import"] == pytest.approx(398 * 100, abs=1)


def test_the_totals_go_on_without_a_jump_when_the_setting_changes():
    counters = GridCounters(None, "grid_counters")
    counters.add(wrong(0), False)
    values = []
    for minute in range(1, 31):
        reading = wrong(minute)
        counters.add(reading, 10 <= minute < 20)  # on for ten minutes
        values.append((minute, reading.totals.grid_import, reading.totals.grid_export))
    imports = [i for _, i, _ in values]
    exports = [e for _, _, e in values]
    assert imports == sorted(imports) and exports == sorted(exports)  # never backwards
    assert imports[-1] - 1_000_000 == pytest.approx(10 * 100, abs=1)  # 6 kW for ten minutes
    assert max(b - a for a, b in zip(exports, exports[1:])) < 20  # no jump to the inverter's counter


def test_the_day_values_of_the_inverter_are_not_used_with_the_setting():
    counters = GridCounters(None, "grid_counters")
    reading = wrong(0)
    counters.add(reading, True)
    assert reading.today.grid_import is None and reading.today.consumption is None and reading.today.pv == 100


def test_a_missing_power_or_a_starting_device_counts_nothing():
    counters = GridCounters(None, "grid_counters")
    counters.add(snap(0), True)
    counters.add(snap(1, None), True)
    after = snap(2)
    counters.add(after, True)  # the minute before had no grid power
    assert after.totals.grid_import == pytest.approx(1_000_000 + 100)
    starting = snap(3, imported=0.0, exported=0.0)
    counters.add(starting, True)
    assert starting.totals.grid_import == 0  # the storage ignores such a reading
    later = snap(4)
    counters.add(later, True)
    assert later.totals.grid_import == pytest.approx(1_000_000 + 300)  # power known before and after, two minutes


def test_consumption_in_the_history_is_right_with_the_setting(tmp_path):
    """The bug in #812: 7 kW in the house, but a consumption of 0 in the report. It goes on after a restart."""
    storage = Storage(tmp_path / "t.db")
    counters = GridCounters(storage, "grid_counters")
    for minute in range(16):
        reading = wrong(minute)
        counters.add(reading, False)
        storage.add_snapshot(reading)
    assert storage.energy(T0, T0 + 900)[0]["load"] == pytest.approx(0, abs=1)
    for minute in range(16, 24):
        reading = wrong(minute)
        counters.add(reading, True)
        storage.add_snapshot(reading)
    storage.close()
    storage = Storage(tmp_path / "t.db")
    counters = GridCounters(storage, "grid_counters")
    for minute in range(24, 47):
        reading = wrong(minute)
        counters.add(reading, True)
        storage.add_snapshot(reading)
    row = storage.energy(T0 + 1800, T0 + 2700)[0]
    assert row["grid_import"] == pytest.approx(1500, abs=1) and row["grid_export"] == 0
    assert row["load"] == pytest.approx(1750, abs=1)
    storage.close()


async def test_the_diagnosis_compares_and_the_setting_applies_at_once(tmp_path):
    server, port = await serve(SajSimulatedInverter(max_connections=3))
    async with server:
        runtime = Runtime({}, Storage(tmp_path / "t.db"))
        try:
            await runtime.update_settings({"inverter.driver": "saj", "inverter.host": "127.0.0.1", "inverter.port": port,
                                           "inverter.poll_interval": 2})
            while runtime.collector.latest is None:
                await asyncio.sleep(0.05)
            diagnostics = Diagnostics(runtime)
            assert runtime.collector.grid_check() is None
            assert "noch zu wenig" in diagnostics._saj_grid_counters().summary
            state = runtime.collector._grid_counters.state
            state["check"] = {"s": 36_000.0, "counter": {"grid_import": 10.0, "grid_export": 5000.0},
                              "power": {"grid_import": 18_000.0, "grid_export": 100.0}}
            check = diagnostics._saj_grid_counters()
            assert check.status == "warn" and "Bezug 0 %, Einspeisung –" in check.summary
            assert "18000" not in str(check.details)  # no real energy in a report that is shared
            await runtime.update_settings({"grid.energy_from_power": True})
            assert runtime.collector.grid_from_power
            assert diagnostics._saj_grid_counters().status == "info"
            first = runtime.collector.latest
            while runtime.collector.latest is first:
                await asyncio.sleep(0.05)
            assert runtime.collector.latest.today.grid_import is None
        finally:
            await runtime.collector.stop()
