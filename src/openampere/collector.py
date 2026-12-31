# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Polls the inverter, keeps the latest snapshot, stores it and notifies subscribers."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from .drivers.base import DeviceInfo, InverterDriver, Snapshot, raise_if_cancelled
from .drivers.modbus import WrongDevice, friendly_error
from . import privacy
from .grid_counters import GridCounters
from .outages import Outages
from .power_counters import PowerCounters
from .storage import Storage

log = logging.getLogger(__name__)

T = TypeVar("T")
MAX_TRANSIENT = 3  # consecutive temporary errors tolerated before the inverter counts as disconnected
# below this, the owner is warned: SQLite needs room for its journal, and a full disk stops the history (#170)
LOW_DISK_BYTES = 200 * 1024 * 1024
# meta: when the daily counters were reset (#731: was "daily_resets"), as {"ts": first low reading, "since": the
# reading before}: the reset happened somewhere in between
DAILY_RESETS = "daily_reset_times"
DAILY_RESET_MAX_GAP_S = 300.0  # a drop seen only after a longer gap in the readings tells nothing about the time
DAILY_RESET_MIN_DROP_WH = 50.0
STORAGE_LOG_EVERY_S = 3600  # while writing keeps failing, repeat the error in the log only this often
WRONG_DEVICE_GONE_AFTER = 3  # other errors in a row after which another device counts as gone (#567)
KNOWN_DEVICE = "known_device"  # meta: serial number and address of the owner's inverter (#351, #567)
# waiting time after a failed connection attempt: doubled each time up to the maximum, so an inverter that is back
# (e.g. after its network cable was unplugged for a while) is read again within about a minute (#640)
RETRY_FIRST_S = 5.0
RETRY_MAX_S = 60.0
JOB_MARGIN_S = 30.0  # on_connection waits a poll interval plus this long for the next reading
CANCEL_WAIT_S = 10.0  # a cancelled on_connection waits at most this long for a job that already started


def storage_problem(err: BaseException) -> str:
    """What kind of storage error this is, for the notice in the app: full | read_only | other."""
    text = str(err).lower()
    errno = getattr(err, "errno", None)
    if errno == 28 or "disk is full" in text or "no space" in text:  # ENOSPC
        return "full"
    if errno in (13, 30) or "readonly" in text or "read-only" in text or "permission denied" in text:  # EACCES, EROFS
        return "read_only"
    return "other"


class Collector:
    # the meta entry with the serial number and address of this inverter: one per inverter (#619)
    known_key = KNOWN_DEVICE
    power_counters_key = "power_counters"  # energy integrated from the powers of a device without counters (#636)
    grid_counters_key = "grid_counters"  # the grid energy counted from the live power (#812)

    def __init__(self, driver: InverterDriver | None, storage: Storage, interval: float, retention_days: int,
                 *, release_connection: bool = False) -> None:
        self.driver = driver
        self.release_connection = release_connection  # close the TCP connection after every reading
        self.storage = storage
        self.outages = Outages(storage)
        self.interval = interval
        self.retention_days = retention_days
        self.latest: Snapshot | None = None
        self._own: Snapshot | None = None  # see own
        self.extras: list = []  # the further inverters (inverters.ExtraCollector), #619
        self.main_name = ""  # the owner's name for this inverter and its battery's capacity (kWh), for combining
        self.main_capacity = 0.0
        self._extra_counters = None  # inverters.ExtraCounters, made with the first further inverter
        self._power_counters: PowerCounters | None = None  # made when the driver has no counters (#636)
        # count the grid energy from the live power (setting grid.energy_from_power, #812); only for this inverter, the
        # grid values of further ones are not used
        self.grid_from_power = False
        self._grid_counters: GridCounters | None = None  # made for a driver whose grid counters can be wrong
        self.device: DeviceInfo | None = None
        self.connected = False
        self.connected_at: float | None = None  # when the current connection was established (#143)
        self.last_error: str | None = None
        self.disconnected_since: float | None = None  # first failed attempt since the last good reading
        # readings cannot be written to the database (e.g. disk full) since this time; None while it works (#170)
        self.storage_failing_since: float | None = None
        self.storage_error: str | None = None  # full | read_only | other
        self._storage_logged = 0.0
        self._last_today_pv: tuple[float, float] | None = None  # (timestamp, value) of the last reading with it
        # (timestamp, value before, timestamp before) of a drop not yet sure
        self._reset_candidate: tuple[float, float, float] | None = None
        self.external_pv = False  # count an extra PV inverter the inverter measures (setting pv.external, #419)
        self.rated_power = (0, 0)  # (reported, confirmed) rated power the owner confirmed (grid.rated_power_w, #492)
        self.external_pv_w: float | None = None  # what that meter reads, also before the owner counts it
        # the serial number of the owner's inverter (#567): readings and writes only while it answers; a device
        # whose detection reads none is not checked. Older versions remembered it only with the firmware.
        # A stored device without one (set up or taken over that way) keeps it so after a restart.
        known = storage.get_meta(self.known_key)
        # older versions remembered it only with the firmware, which is the first inverter's
        legacy = (storage.get_meta("firmware") or {}).get("serial") if self.known_key == KNOWN_DEVICE else None
        self.known_serial: str | None = known.get("serial") if isinstance(known, dict) else legacy
        self.wrong_device: dict | None = None  # another device answers at the address: since, shortened numbers
        self._wrong_serial: str | None = None  # its full serial number, for accept_device()
        self._new_host: str | None = None  # the address of a device the owner just set up, until it answers
        self._other_errors = 0  # other errors in a row since another device answered
        self._subscribers: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        self._retry_now = asyncio.Event()  # set by retry_now(): ends the waiting time before the next attempt (#640)
        self._retry_noted = float("-inf")  # when a press was last written to the connection history
        # jobs for the connection of the next reading in the per-poll mode, with the future of their result (#711)
        self._jobs: list[tuple[Callable[[], Awaitable], asyncio.Future]] = []

    @property
    def own(self) -> Snapshot | None:
        """This inverter's own reading: latest combines it with the further inverters (#619), grid charging and the
        control log need this one. The same as latest with one inverter."""
        return self._own if self.extras else self.latest

    @own.setter
    def own(self, snap: Snapshot | None) -> None:
        self._own = snap

    @property
    def configured(self) -> bool:
        return self.driver is not None

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=5)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def _publish(self, snap: Snapshot) -> None:
        for queue in list(self._subscribers):
            if queue.full():
                queue.get_nowait()  # slow client: drop the oldest reading
            queue.put_nowait(snap)

    def start(self, *, app_start: bool = False) -> None:
        """app_start: OpenAmpere itself just started (not a new connection setup), noted in the connection history."""
        if self.driver is not None:
            self._task = asyncio.create_task(self._run(app_start), name=self.label)
            # only with the first inverter: its collector combines and stores their readings (#619)
            for extra in self.extras:
                extra.start(app_start=app_start)

    async def set_extras(self, extras: list) -> None:
        """Replaces the further inverters (#619); started at once when this collector runs."""
        old, self.extras = self.extras, []
        for extra in old:
            await extra.stop()
        self.extras = extras
        if self._task is not None:  # running: start() started the others
            for extra in extras:
                extra.start()

    async def on_connection(self, job: Callable[[], Awaitable[T]]) -> T:
        """Runs job with the driver. In the per-poll mode it runs right after the next good reading, before the
        connection is closed, so it takes no connection of its own: a device with a single connection (SAJ) drops one
        opened right after another (#711). Waits at most a poll interval plus JOB_MARGIN_S; raises ConnectionError
        when no reading came in that time (the job is then not run). Without the per-poll mode, or while the
        collector does not run, the job runs at once."""
        if not self.release_connection or self._task is None or self._task.done():
            return await job()
        entry = (job, asyncio.get_running_loop().create_future())
        entry[1].add_done_callback(lambda f: f.cancelled() or f.exception())  # retrieved also when nobody waits
        self._jobs.append(entry)
        try:
            try:
                return await asyncio.wait_for(asyncio.shield(entry[1]), self.poll_interval() + JOB_MARGIN_S)
            except asyncio.TimeoutError:
                if entry in self._jobs:  # not started: dropped
                    self._jobs.remove(entry)
                    raise ConnectionError("no reading from the inverter in time") from None
            # started already: it is waited for, so it never writes on after the caller gave up and let go of its locks
            return await asyncio.shield(entry[1])
        except asyncio.CancelledError:  # the caller was cancelled (e.g. when OpenAmpere stops), also after the deadline
            if entry in self._jobs:  # not started: dropped
                self._jobs.remove(entry)
            elif not entry[1].done():  # started: its end is awaited for a while, so the caller keeps its locks
                with contextlib.suppress(BaseException):
                    await asyncio.wait_for(asyncio.shield(entry[1]), CANCEL_WAIT_S)
            raise

    async def _run_jobs(self) -> None:
        """The jobs waiting for this connection (on_connection); an error goes to the one who waits, not here."""
        while self._jobs:
            job, future = self._jobs.pop(0)
            if future.done():
                continue
            try:
                result = await job()
            except asyncio.CancelledError:
                if not future.done():
                    future.set_exception(ConnectionError("the reading of the inverter was stopped"))
                raise
            except Exception as err:  # noqa: BLE001 - handed to the one who waits
                if not future.done():
                    future.set_exception(err)
            else:
                if not future.done():
                    future.set_result(result)

    async def stop(self) -> None:
        for extra in self.extras:
            await extra.stop()
        if self._task:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            self._task = None
        if self.driver is not None:
            await self.driver.close()

    async def reconfigure(self, driver: InverterDriver | None, interval: float, *, release_connection: bool = False,
                          new_device: str | None = None) -> None:
        """Switch to a new inverter connection without restarting the app. new_device: the address of another
        device the owner set up (address, port, unit id or driver), so the device found there is theirs (#567)."""
        await self.stop()
        self.driver = driver
        self.interval = interval
        self.release_connection = release_connection
        self.device = None
        self.connected = False
        self.connected_at = None
        self.disconnected_since = None
        self.last_error = None
        self.latest = self.own = None
        self.wrong_device = self._wrong_serial = None
        if new_device is not None:
            # stored with the new address as soon as it answers (_note_identity), so a restart right after keeps it;
            # until then the stored one stays, e.g. for a wrong port or unit id
            self.known_serial, self._new_host = None, new_device
        self.start()

    def retry_now(self) -> bool:
        """The owner asks to connect again at once (#640), like a restart: the waiting time after failed attempts ends
        and starts over. Never sooner than the device stands (min_gap, #521). False while connected or not running."""
        if self._task is None or self.connected:
            return False
        now = time.monotonic()
        # in the connection history of the diagnostics, at most once a minute: many presses must not push the
        # disconnects out of its last 100 entries
        if now - self._retry_noted >= RETRY_MAX_S:
            self._retry_noted = now
            self._event("jetzt_verbinden")
        self._retry_now.set()
        return True

    async def _wait_retry(self, delay: float) -> bool:
        """Waits `delay` seconds before the next connection attempt; True if retry_now() ended the wait early."""
        started = time.monotonic()
        sleeper = asyncio.ensure_future(asyncio.sleep(delay))
        asked = asyncio.ensure_future(self._retry_now.wait())
        try:
            await asyncio.wait((sleeper, asked), return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            asked.cancel()
            woken = self._retry_now.is_set()
            self._retry_now.clear()
        if not woken:
            return False
        # never sooner than the device stands (a Senec restarts when asked too often, #521)
        await asyncio.sleep(max(0.0, self.min_gap() - (time.monotonic() - started)))
        return True

    async def accept_device(self, host: str) -> bool:
        """The owner confirms that the other device at `host` is their (new) inverter. False if there is none. One
        without a serial number cannot be checked from then on, like a device whose detection finds none."""
        if self.wrong_device is None:
            return False
        self.known_serial, self._wrong_serial, self.wrong_device = self._wrong_serial, None, None
        self.storage.set_meta(self.known_key, {"serial": self.known_serial, "host": host})
        if self.driver is not None:
            await self.stop()  # at once, not after the waiting time of the next attempt
            self.start()
        return True

    def _note_identity(self, device: DeviceInfo) -> None:
        """The first inverter seen is the owner's (stored with its address here after a new setup, otherwise by
        Rediscovery.remember)."""
        self.wrong_device = self._wrong_serial = None
        if device.serial and not self.known_serial:
            self.known_serial = device.serial
        if self._new_host is not None:
            # set up by the owner: stored at once, not only by the next watchdog round, also without a serial number
            # (otherwise a restart would expect the previous inverter's again)
            try:
                self.storage.set_meta(self.known_key, {"serial": device.serial, "host": self._new_host})
            except Exception:  # noqa: BLE001 - must never disturb polling
                pass
            self._new_host = None

    def _note_wrong_device(self, err: WrongDevice) -> None:
        self._other_errors = 0
        if self.wrong_device is None or self._wrong_serial != err.found:
            log.warning("another device answers at the inverter's address (serial number %s instead of %s): not "
                        "read and not controlled", privacy.shorten(err.found), privacy.shorten(err.expected))
            self._event("anderes_geraet", f"{privacy.shorten(err.found)} statt {privacy.shorten(err.expected)}")
        self._wrong_serial = err.found
        self.wrong_device = {"since": (self.wrong_device or {}).get("since") or time.time(),
                             "found": privacy.shorten(err.found), "expected": privacy.shorten(err.expected)}

    def _note_other_error(self) -> None:
        """Another error after another device: that device is gone too (e.g. no Wi-Fi) and there is nothing left to
        take over, but not after a single timeout, which a weak link or a proxy gives now and then."""
        if self.wrong_device is None:
            return
        self._other_errors += 1
        if self._other_errors >= WRONG_DEVICE_GONE_AFTER:
            self.wrong_device = self._wrong_serial = None

    @property
    def stale(self) -> bool:
        """True when the last reading is too old to be shown as live."""
        return self.stale_after(30)

    def stale_after(self, seconds: float) -> bool:
        """Not connected, or no reading for three poll intervals and at least `seconds`."""
        if self.latest is None:
            return True
        return not self.connected or time.time() - self.latest.timestamp > max(3 * self.poll_interval(), seconds)

    def min_gap(self) -> float:
        """The shortest time between two requests the device stands, 0 for none."""
        try:
            return getattr(self.driver, "MIN_POLL_S", 0.0)
        except ConnectionError:  # the automatic driver before it detected the device
            return 0.0

    def token_expires(self) -> float | None:
        """When the device's access token runs out (Enphase, #538), None without one."""
        try:
            return getattr(self.driver, "token_expires", None)
        except ConnectionError:  # the automatic driver before it detected the device
            return None

    def token_days_left(self, tz=None) -> int | None:
        """Whole days until the access token runs out (negative: since it ran out), None without one: what the app,
        Home Assistant and the diagnostics show."""
        from .drivers.enphase.driver import token_days_left
        return token_days_left(self.token_expires(), tz=tz)

    def poll_interval(self) -> float:
        """The poll interval, but at least what the device stands (a Senec restarts when asked too often, #521)."""
        return max(self.interval, self.min_gap())

    def _check_firmware(self) -> None:
        """An update can change registers: remember the firmware and note when it changes."""
        if not self.device:
            return
        try:
            change = self.storage.note_firmware(self.device.serial, self.device.firmware)
        except Exception:  # noqa: BLE001 - must never disturb polling
            return
        if change:
            log.warning("inverter firmware changed: %s -> %s", change["old"], change["new"])
            self._event("firmware", f"{change['old']} -> {change['new']}")

    def _event(self, kind: str, detail: str = "") -> None:
        """Connection history for the diagnostics (e.g. does the inverter refuse connections at night?)."""
        try:
            events = (self.storage.get_meta("connection_events") or [])[-99:]
            event = {"ts": time.time(), "event": kind, "detail": detail[:200]}
            if self.event_source:  # a further inverter (#619), so its outages are told apart (#640)
                event["inverter"] = self.event_source
            events.append(event)
            self.storage.set_meta("connection_events", events)
        except Exception:  # noqa: BLE001 - diagnostics must never disturb polling
            pass

    def _watch_daily_reset(self, snap: Snapshot) -> None:
        """Remembers when the inverter resets its daily counters (its own clock, maybe without DST).

        Only a drop between two readings close together counts, and only once the next reading stays low (#731): a
        drop seen first after a connection gap (e.g. across midnight) would get the time of the reconnect, and a single
        wrong reading that goes back up is no reset."""
        value = snap.today.pv
        if value is None:
            return
        last, self._last_today_pv = self._last_today_pv, (snap.timestamp, value)
        candidate, self._reset_candidate = self._reset_candidate, None
        if candidate is not None and value < candidate[1] - DAILY_RESET_MIN_DROP_WH:
            self._note_daily_reset(candidate[0], candidate[2])
            return
        if last is None or value >= last[1] - DAILY_RESET_MIN_DROP_WH:
            return
        gap = max(DAILY_RESET_MAX_GAP_S, 3 * self.interval)
        if snap.timestamp - last[0] <= gap:
            self._reset_candidate = (snap.timestamp, last[1], last[0])

    def _note_daily_reset(self, ts: float, since: float) -> None:
        try:
            resets = (self.storage.get_meta(DAILY_RESETS) or [])[-9:]
            resets.append({"ts": ts, "since": since})
            self.storage.set_meta(DAILY_RESETS, resets)
        except Exception:  # noqa: BLE001
            pass

    async def _store(self, snap: Snapshot) -> None:
        """Storage problems (e.g. disk full) must not tear down the Modbus connection. They are shown in the app and
        sent as a notification instead (#170); the log gets them once and then only every hour, not every poll."""
        try:
            await asyncio.to_thread(self.storage.add_snapshot, snap)
            # the second PV inverter (#419): a lifetime counter of its own for Home Assistant's energy dashboard, and
            # part of the consumption like in the app. Switched off, the integral stays as it is, so the consumption
            # counter never goes back (Home Assistant would count that as a meter reset).
            external = self.storage.external_total()
            if external and snap.totals.consumption is not None:
                snap.totals.consumption += external
            if snap.pv_external_power is not None:
                snap.totals.pv_external = external
        except Exception as err:  # noqa: BLE001
            now = time.time()
            self.storage_error = storage_problem(err)
            if self.storage_failing_since is None:
                self.storage_failing_since = now
                self._storage_logged = now
                log.error("could not store reading: %s", err)
            elif now - self._storage_logged >= STORAGE_LOG_EVERY_S:
                self._storage_logged = now
                log.error("still cannot store readings (for %.0f min): %s", (now - self.storage_failing_since) / 60, err)
            return
        if self.storage_failing_since is not None:
            log.info("readings are stored again after %.0f min", (time.time() - self.storage_failing_since) / 60)
            self.storage_failing_since = None
            self.storage_error = None

    def _integrate_power(self, snap: Snapshot) -> None:
        """A device without energy counters (#636): its powers integrated into counters of OpenAmpere's own, before a
        second PV inverter is added to the PV power (that one has its own integral, #419)."""
        if not getattr(self.driver, "integrates_power", False):
            return
        if self._power_counters is None:
            self._power_counters = PowerCounters(self.storage, self.power_counters_key)
        self._power_counters.add(snap)

    def _count_grid(self, snap: Snapshot) -> None:
        """The grid energy (#812), only for a driver whose grid counters do not always measure the grid connection."""
        if not getattr(self.driver, "GRID_COUNTERS_UNSURE", False):
            return
        if self._grid_counters is None:
            self._grid_counters = GridCounters(self.storage, self.grid_counters_key)
        self._grid_counters.add(snap, self.grid_from_power)

    def grid_check(self) -> dict | None:
        """The inverter's grid counters compared with the live power (GridCounters.check)."""
        return self._grid_counters.check() if self._grid_counters is not None else None

    def storage_state(self) -> dict:
        """Whether readings get stored (#170): a failed write and how much space is left on the disk."""
        free = self.storage.free_bytes()
        return {"failing_since": self.storage_failing_since, "error": self.storage_error, "free_bytes": free,
                "low_space": free is not None and free < LOW_DISK_BYTES}

    def energy_step_wh(self) -> int:
        """Step of the energy counters in Wh (#194), so the app shows no decimal the inverter does not count:
        what the recorded data shows, else what the driver's register map says, else 0.01 kWh."""
        # the integrated counters (#636) have no step; the register map's would hide their decimals
        integrated = getattr(self.driver, "integrates_power", False)
        hint = self.device.energy_step_wh if self.device and not integrated else None
        return self.storage.energy_step_wh() or hint or 10

    label = "inverter"  # in the log
    event_source: str | None = None  # in the connection history: None for the first inverter, else its id
    prunes = True  # removes old readings from the database (one collector does it)

    async def _reading(self, snap: Snapshot) -> None:
        """A good reading of this inverter: combined with the further ones (#619), stored and handed out."""
        self.own = snap
        self._watch_daily_reset(snap)
        try:
            self.outages.observe(snap)
        except Exception as err:  # noqa: BLE001 - statistics must never disturb polling
            log.warning("could not record power cut: %s", err)
        if self.extras:
            from .inverters import ExtraCounters, combine  # inverters imports this module
            if self._extra_counters is None:
                self._extra_counters = ExtraCounters(self.storage)
            snap = combine(snap, self.extras, self.main_name, self.main_capacity, counters=self._extra_counters)
        await self._store(snap)
        # shown only once stored: storing adds the second PV inverter's counter to the totals (#419), a reader in
        # between would see the consumption without it
        self.latest = snap
        self._publish(snap)

    def _unreachable(self) -> None:
        try:
            self.outages.unreachable(time.time())  # OpenAmpere runs, only the inverter is gone (#93)
        except Exception as note_err:  # noqa: BLE001 - statistics must never disturb polling
            log.warning("could not record power cut: %s", note_err)

    async def _run(self, app_start: bool = False) -> None:
        assert self.driver is not None
        if app_start:
            # ends an outage that was still open in the history: the time OpenAmpere did not run is no outage (#640).
            # Not after a new connection setup or the address search (reconfigure), during which it kept running.
            self._event("start")
        backoff = RETRY_FIRST_S
        last_prune = 0.0
        transient_failures = 0
        while True:
            try:
                if not self.connected:
                    self.driver.expected_serial = self.known_serial
                    # a driver checks the device behind every new connection against it before reading (#567)
                    self.device = await self.driver.connect()
                    self.device.confirm_rated_power(*self.rated_power)
                if self.external_pv:
                    # a second inverter the owner counts is there at night too (the Solarmax driver reports one only
                    # once it saw it, which a restart forgets, #519)
                    getattr(self.driver, "assume_external", lambda: None)()
                started = time.monotonic()
                snap = (await self.driver.read()).sanitize()
                self._integrate_power(snap)
                self._count_grid(snap)
                self.external_pv_w = snap.pv_external_power
                snap.count_external_pv(self.external_pv)
                log.debug("reading took %.0f ms", (time.monotonic() - started) * 1000)
                # only a successful read counts as "connected" (connect() may just return cached device info)
                if not self.connected:
                    self._note_identity(self.device)
                    log.info("%s connected", self.label)
                    self.connected_at = time.time()
                    self._event("verbunden")
                    self._check_firmware()
                self.connected = True
                self._retry_now.clear()  # pressed during the attempt that worked: not for the next outage (#640)
                self.disconnected_since = None
                self.last_error = None
                backoff = RETRY_FIRST_S
                transient_failures = 0
                if self.release_connection:
                    await self._run_jobs()
                    if hasattr(self.driver, "disconnect"):
                        await self.driver.disconnect()
                await self._reading(snap)
                if time.time() - last_prune > 3600 and self.prunes:
                    try:
                        await asyncio.to_thread(self.storage.prune, self.retention_days)
                    except Exception as err:  # noqa: BLE001
                        log.error("could not prune old samples: %s", err)
                    last_prune = time.time()
                await asyncio.sleep(max(0.0, self.poll_interval() - (time.monotonic() - started)))
            except asyncio.CancelledError:
                raise
            except Exception as err:  # keep running whatever the inverter does
                raise_if_cancelled()
                if isinstance(err, WrongDevice):
                    self._note_wrong_device(err)
                else:
                    self._note_other_error()
                self._unreachable()
                # Single hiccups (timeouts, a Modbus proxy that briefly cannot reach the inverter) keep the
                # connection; only repeated failures count as "disconnected".
                if getattr(err, "transient", False) and self.connected and transient_failures < MAX_TRANSIENT:
                    transient_failures += 1
                    log.info("%s: temporary read error (%d/%d): %s", self.label, transient_failures, MAX_TRANSIENT, err)
                    await asyncio.sleep(self.poll_interval())
                    continue
                transient_failures = 0
                if self.connected or self.disconnected_since is None:
                    self.disconnected_since = time.time()
                    self._event("getrennt", str(err) or type(err).__name__)
                message = friendly_error(err)
                if self.connected or self.last_error != message:
                    log.warning("%s error: %s (retry in %.0fs)", self.label, str(err) or type(err).__name__, backoff)
                self.connected = False
                self.last_error = message
                # a Modbus driver may keep the local port to free the device's slot on the next connect (#644)
                close_lost = getattr(type(self.driver), "close_lost", None)
                await (self.driver.close_lost() if close_lost else self.driver.close())
                # never sooner than the device stands (a Senec restarts when asked too often, #521)
                if await self._wait_retry(max(backoff, self.min_gap())):
                    backoff = RETRY_FIRST_S  # asked by the owner: the waiting time starts over (#640)
                else:
                    backoff = min(backoff * 2, RETRY_MAX_S)
