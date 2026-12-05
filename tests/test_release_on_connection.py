# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""In the per-poll mode a later attempt to switch the remote control off goes with the next reading instead of
opening a connection of its own: a device with a single connection (SAJ) drops one opened right after another
(#711)."""

import asyncio
from datetime import datetime

import pytest

from openampere import collector as collector_module
from openampere.charging import REMOTE_COMMAND, GridCharging
from openampere.collector import Collector
from openampere.runtime import Runtime
from openampere.simulator import SajSimulatedInverter
from openampere.storage import Storage

from test_detection import serve
from waiting import wait_for

MONDAY_10 = datetime(2026, 10, 12, 10, 0)  # a Monday


async def per_poll_runtime(tmp_path, sim):
    server, port = await serve(sim)
    runtime = Runtime({}, Storage(tmp_path / "t.db"))
    await runtime.update_settings({"inverter.host": "127.0.0.1", "inverter.port": port, "inverter.poll_interval": 2,
                                   "inverter.connection_mode": "per_poll", "control.enabled": True,
                                   "control.dry_run": False})

    async def cleanup():
        await runtime.collector.stop()
        server.close()
    await wait_for(lambda: runtime.collector.connected and runtime.collector.latest, "no connection to the simulator",
                   cleanup=cleanup)
    return server, runtime


async def test_a_job_runs_on_the_connection_of_the_next_reading(tmp_path):
    sim = SajSimulatedInverter(max_connections=1)
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            assert collector.release_connection
            driver = collector.driver._driver  # the automatic driver's SAJ driver

            async def job():
                return driver._client is not None  # the reading's connection is still open
            assert await collector.on_connection(job) is True
            assert driver._client is None  # closed after the job, as after every reading

            async def failing():
                raise ValueError("refused")
            with pytest.raises(ValueError, match="refused"):  # the error goes to the one who waits
                await collector.on_connection(failing)
            assert await collector.on_connection(job) is True  # and the reading goes on
        finally:
            await collector.stop()


async def test_without_the_per_poll_mode_or_a_running_collector_the_job_runs_at_once(tmp_path):
    collector = Collector(None, Storage(tmp_path / "t.db"), 10, 30, release_connection=True)  # not started

    async def job():
        return "done"
    assert await collector.on_connection(job) == "done"
    collector.release_connection = False
    assert await collector.on_connection(job) == "done"


class Unreachable:
    async def connect(self):
        raise ConnectionError("gone")

    async def close(self):
        pass


async def test_without_a_reading_in_time_the_job_is_not_run(tmp_path, monkeypatch):
    monkeypatch.setattr(collector_module, "JOB_MARGIN_S", 0.2)
    collector = Collector(Unreachable(), Storage(tmp_path / "t.db"), 0.1, 30, release_connection=True)
    collector.start()
    ran = []

    async def job():
        ran.append(True)
    try:
        with pytest.raises(ConnectionError, match="in time"):
            await collector.on_connection(job)
        assert ran == [] and collector._jobs == []
    finally:
        await collector.stop()


async def test_a_failed_switch_off_is_tried_again_with_the_next_reading(tmp_path):
    sim = SajSimulatedInverter(max_connections=1)
    sim.clock = lambda: MONDAY_10
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            assert charging.active and sim.energy.remote_enabled

            driver = collector.driver._driver
            release, calls = driver.release_remote_power, []

            async def failing_once(*args, **kwargs):
                calls.append(asyncio.current_task() is collector._task)  # with a reading of the collector?
                if len(calls) == 1:
                    raise ConnectionError("closed the connection right after connecting")
                return await release(*args, **kwargs)
            driver.release_remote_power = failing_once
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()  # charging ended: switched off at once, which fails here
            assert not charging.active and not runtime.storage.get_meta(REMOTE_COMMAND).get("released")
            await charging.tick(wait_for_reading=True)  # the background job: tried again with the next reading
            assert calls == [False, True]
            assert runtime.storage.get_meta(REMOTE_COMMAND)["released"] and not sim.energy.remote_enabled
        finally:
            await collector.stop()


async def test_a_started_job_is_waited_for_after_the_deadline(tmp_path, monkeypatch):
    """The caller never lets go of its locks while the job still writes to the inverter."""
    monkeypatch.setattr(collector_module, "JOB_MARGIN_S", 3)  # long enough for the next reading to start it
    sim = SajSimulatedInverter(max_connections=1)
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            async def slow():
                await asyncio.sleep(collector.poll_interval() + 4)  # past the deadline
                return "done"
            assert await collector.on_connection(slow) == "done"
        finally:
            await collector.stop()


@pytest.mark.parametrize("how", ["stop", "request"])
async def test_a_stop_or_a_request_switches_a_pending_release_off_at_once(tmp_path, how):
    """When OpenAmpere stops, and in a request of the app or another app (PUT /api/charging, /v1/grid-charging),
    nothing waits for a reading."""
    sim = SajSimulatedInverter(max_connections=1)
    sim.clock = lambda: MONDAY_10
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick()
            driver = collector.driver._driver
            release, calls = driver.release_remote_power, []

            async def failing_once(*args, **kwargs):
                calls.append(asyncio.current_task() is collector._task)
                if len(calls) == 1:
                    raise ConnectionError("closed the connection right after connecting")
                return await release(*args, **kwargs)
            driver.release_remote_power = failing_once
            charging.save({**charging.view()["settings"], "enabled": False})
            await charging.tick()  # fails: pending
            if how == "stop":
                await charging.stop("OpenAmpere wird beendet")
            else:
                await charging.tick()
            # not waiting for a reading; whether it works next to the readings of a device with one connection is
            # left open here: that is what the background job's later attempt is for
            assert calls == [False, False]
        finally:
            await collector.stop()


async def test_a_cancelled_caller_waits_for_a_started_job(tmp_path):
    """E.g. the background job cancelled when OpenAmpere stops: its locks are kept until the job wrote its last
    value, so the stop that follows never writes next to it."""
    sim = SajSimulatedInverter(max_connections=1)
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            started, ended = asyncio.Event(), []

            async def slow():
                started.set()
                await asyncio.sleep(0.5)
                ended.append(True)
            caller = asyncio.ensure_future(collector.on_connection(slow))
            await asyncio.wait_for(started.wait(), 10)
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller
            assert ended == [True]
        finally:
            await collector.stop()


async def test_a_refused_first_command_is_switched_off_at_once_in_the_background_job(tmp_path):
    sim = SajSimulatedInverter(max_connections=1)
    sim.clock = lambda: MONDAY_10
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            driver = collector.driver._driver
            release, calls = driver.release_remote_power, []

            async def refused(*args, **kwargs):
                raise ConnectionError("power refused")

            async def recording(*args, **kwargs):
                calls.append(asyncio.current_task() is collector._task)
                return await release(*args, **kwargs)
            driver.set_remote_power, driver.release_remote_power = refused, recording
            charging = GridCharging(runtime)
            charging.save({"enabled": True, "legal_confirmed": True, "mode": "window", "window_start": 0,
                           "window_end": 0, "target_soc": 100, "power_w": 3000})
            await charging.tick(wait_for_reading=True)
            assert not charging.active and calls == [False]  # not waiting for a reading
        finally:
            await collector.stop()


async def test_grid_charging_waiting_for_a_reading_holds_up_no_other_background_job(tmp_path, monkeypatch):
    from openampere import api as api_module
    from openampere import charging as charging_module
    from openampere.notify import Notifier
    monkeypatch.setattr(api_module, "BACKGROUND_EVERY_S", 0.05)
    waiting, checks = asyncio.Event(), []

    async def tick(self, now=None, *, wait_for_reading=False):
        assert wait_for_reading  # the background loop lets it wait for the next reading
        waiting.set()
        await asyncio.Event().wait()  # waits for a reading that does not come

    async def check(self):
        checks.append(True)
    monkeypatch.setattr(charging_module.AllGridCharging, "tick", tick)
    monkeypatch.setattr(Notifier, "check", check)
    app = api_module.create_app(Runtime({}, Storage(tmp_path / "t.db")))
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(waiting.wait(), 10)
        await wait_for(lambda: len(checks) >= 3, "the notifications go on while grid charging waits")


async def test_a_caller_cancelled_after_the_deadline_still_waits_for_a_started_job(tmp_path, monkeypatch):
    monkeypatch.setattr(collector_module, "JOB_MARGIN_S", 3)
    sim = SajSimulatedInverter(max_connections=1)
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            started, ended = asyncio.Event(), []

            async def slow():
                started.set()
                await asyncio.sleep(collector.poll_interval() + 4)  # past the deadline
                ended.append(True)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + collector.poll_interval() + 3
            caller = asyncio.ensure_future(collector.on_connection(slow))
            await asyncio.wait_for(started.wait(), 10)
            await asyncio.sleep(deadline + 0.5 - loop.time())  # past the deadline, the job still runs
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller
            assert ended == [True]
        finally:
            await collector.stop()


async def test_the_check_after_a_new_connection_does_not_wait_for_a_reading(tmp_path, monkeypatch):
    """Only a failed release waits: the FoxESS check (#143) must not hold the locks for a reading."""
    import time

    from openampere.drivers.saj.driver import SajDriver
    monkeypatch.setattr(SajDriver, "remote_comes_back", True, raising=False)  # as a FoxESS
    sim = SajSimulatedInverter(max_connections=2)  # a FoxESS takes more than one
    server, runtime = await per_poll_runtime(tmp_path, sim)
    async with server:
        collector = runtime.collector
        try:
            # a release that worked earlier
            runtime.storage.set_meta(REMOTE_COMMAND, {"ts": time.time(), "power_w": -3000, "timeout_s": 180,
                                                      "released": time.time()})
            driver, calls = collector.driver._driver, []

            async def recording(*args, **kwargs):
                calls.append(asyncio.current_task() is collector._task)
                return False
            driver.release_remote_power = recording
            collector.connected_at = time.time()  # a new connection
            await GridCharging(runtime).tick(wait_for_reading=True)
            assert calls == [False]  # checked, without waiting for a reading
        finally:
            await collector.stop()
