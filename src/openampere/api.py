# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""HTTP/WebSocket API and static web app."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import logging
import os
import secrets
import shutil
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from dataclasses import asdict
from pathlib import Path

from fastapi import BackgroundTasks, Body, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import HTTPConnection
from pydantic import BaseModel, Field

from . import android, discovery, cloud_import, external, ha_app, health, housepicture, i18n, privacy, probe
from .apitokens import ApiTokens, Pairing, connection_code
from .auth import CSRF_HEADER, DEVICE_COOKIE, DEVICE_TTL_S, SESSION_COOKIE, SESSION_TTL_S, Auth, host_allowed
from .config import MAIN_INVERTER, PRIVATE, SECRETS, restore_settings
from .drivers import registry
from .control import (BatteryControl, ConfirmationRequired, ControlDisabled, ExportLimitControl, NotConnected,
                      WriteFailed)
from .drivers.base import Snapshot
from .periods import PERIODS, bucket_start, parse_anchor, period_bounds, to_ts, year_ranges
from .runtime import Runtime
from .submeters import SubMeters
from .storage import EXTERNAL, FLOWS, MAX_PV_INPUTS, InvalidBackup, Storage
from .discovery import Rediscovery
from .billing import Billing
from .cars import Cars, SourceError
from .gridmeter import GridMeter
from .charging import AllGridCharging
from .consumers import SurplusControl
from .evcc import Evcc, EvccError
from .devices import Devices
from .mail import MailError
from .notify import Notifier
from .remote import Remote
from .updates import Updates
from .wallbox import WALLBOXES
from .outbound import in_home_network
from .tuya import TuyaDevice, TuyaError
from .tuya import search as tuya_search
from .wallbox.base import WallboxUnreachable
from .wallbox.native import MODELS as WALLBOX_MODELS
from .wallbox.native import NativeWallboxes
from .diagnostics import Diagnostics, report_markdown

log = logging.getLogger(__name__)

try:
    VERSION = version("openampere")
except PackageNotFoundError:  # running from source
    VERSION = "dev"

WEB_DIST = Path(__file__).parent / "web"
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
# a backup holds every detail reading (about 0.4 GB per year at the default interval); written to disk, not memory
MAX_BACKUP_BYTES = 4 * 1024 * 1024 * 1024
# every other request body is read into memory (JSON of settings, devices and the like, a few kB): also the ones
# possible without login, so a client in the home network must not be able to fill the memory with one
MAX_BODY_BYTES = 1024 * 1024
STREAMED_UPLOADS = ("/api/import/cloud/file", "/api/backup/restore")  # written to disk, with their own limits


class BodyLimit:
    """Refuses request bodies over MAX_BODY_BYTES while they arrive, also without a Content-Length header."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] in STREAMED_UPLOADS:
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        received = 0

        async def limited():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES or not declared.isdigit() or int(declared) > MAX_BODY_BYTES:
                raise HTTPException(413, "Die Anfrage ist zu groß.")
            return message

        await self.app(scope, limited, send)


def add_part(total: float | None, part: float | None) -> float | None:
    """Sums the energy of the second PV inverter (#419): None as long as no quarter had it, so the app shows it
    only where it exists."""
    return total if part is None else (total or 0.0) + part


def _quarter_power(row: dict, plus: str, minus: str | None = None) -> float | None:
    """Average power in W of a quarter hour from its energy in Wh (#600), `plus` minus `minus` for a flow with two
    directions; None if the quarter hour has neither."""
    values = [row.get(plus), row.get(minus) if minus else None]
    if values[0] is None and values[1] is None:
        return None
    return ((values[0] or 0.0) - (values[1] or 0.0)) * 4


def ratios(flows: dict) -> dict:
    """Autarky = share of consumption not drawn from the grid; self-consumption = share of PV used locally."""
    load, pv = flows.get("load") or 0, flows.get("pv") or 0
    grid_import, grid_export = flows.get("grid_import") or 0, flows.get("grid_export") or 0
    autarky = max(0.0, min(1.0, 1 - grid_import / load)) if load > 0 else None
    self_consumption = max(0.0, min(1.0, 1 - grid_export / pv)) if pv > 0 else None
    return {"autarky": autarky, "self_consumption": self_consumption}


class Target(BaseModel):
    host: str = Field(min_length=1)
    port: int = Field(502, ge=1, le=65535)
    unit: int = Field(0, ge=0, le=255)  # 0 = try the default ids of each device type
    # every driver the setup offers (it once allowed only FoxESS and SAJ, so choosing another failed the test)
    driver: str = Field("auto", pattern=f"^(auto|{'|'.join(registry.DRIVERS)})$")
    token: str = Field("", max_length=4096)  # a device that needs one (Enphase); empty: the stored one, if any


class PasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordRequest(BaseModel):
    current: str = Field("", max_length=200)  # not needed through the Home Assistant sidebar
    new: str = Field(min_length=1, max_length=200)


# reading these needs a login as well (secrets, grid-operator references, meter numbers, the Tailscale login link,
# the diagnostics report that can hold the full serial number); /api/settings hides its private values instead (#164)
# no framing by other sites (clickjacking), no guessing of content types, and no address of the app (LAN IP or tailnet
# name) sent to other sites in the Referer header when a link is followed
# and only the app's own files may run, load and connect: no inline scripts, no eval, no plugins, no <base> (#358).
# Matters most in the Home Assistant sidebar, where the app shares the origin and the login of Home Assistant.
# data: is the checkmark image in the CSS; 'self' also covers the live WebSocket. The UI tests serve the same policy
# (web/vite.config.ts), so they fail when the app needs more.
CONTENT_POLICY = "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; img-src 'self' data:"
SECURITY_HEADERS = {"Content-Security-Policy": f"{CONTENT_POLICY}; frame-ancestors 'none'", "X-Frame-Options": "DENY",
                    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
# the Home Assistant sidebar shows the app in a frame of its own origin (#300); other sites still cannot frame it
INGRESS_HEADERS = {"Content-Security-Policy": f"{CONTENT_POLICY}; frame-ancestors 'self'",
                   "X-Frame-Options": "SAMEORIGIN", "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer"}
MAX_HOST_SHOWN = 64  # the Host header comes from the client
OVERWRITE_SHOWN_S = 7 * 86400  # the app explains a setting another device overwrote for this long
PROTECTED_READS = ("/api/backup", "/api/house-picture", "/api/control/log", "/api/control/log/report", "/api/diagnostics", "/api/wallbox/ocpp", "/api/gridmeter", "/api/remote",
                   "/api/tokens", "/api/evcc/sessions",  # last two: when and how far the car was driven
                   "/api/cars/sessions",
                   "/api/notify/status")  # whether e-mails of the owner fail, shown next to the private mail settings
BEECH_KG_PER_YEAR = 12.5  # CO₂ a beech binds in a year (Wald-Zentrum, University of Münster), #792
PUBLIC_WRITES = ("/api/auth/login", "/api/auth/setup", "/api/auth/logout")


class TokenRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    scope: str = Field(pattern="^(read|control)$")


class ExportLimitRequest(BaseModel):
    limit_w: int = Field(ge=0, le=99_999)
    grid_operator_confirmed: bool = False
    confirmation_reference: str = Field("", max_length=200)


class HousePictureRequest(BaseModel):
    picture: str = Field(min_length=1, max_length=900_000)  # base64 of a JPEG


class ScanRequest(BaseModel):
    prefix: str
    port: int = Field(502, ge=1, le=65535)
    unit: int = Field(0, ge=0, le=255)


class ProbeReadRequest(BaseModel):
    """Reading any device in the home network (#324): only function codes 3 and 4, a few hundred registers."""
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(502, ge=1, le=65535)
    unit: int = Field(1, ge=0, le=255)
    function: int = Field(3, ge=3, le=4)
    start: int = Field(ge=0, le=65535)
    count: int = Field(ge=1, le=probe.MAX_REGISTERS)


class ProbeHostRequest(BaseModel):
    host: str = Field(min_length=1, max_length=253)


class WallboxCheckRequest(BaseModel):
    """The read-only wallbox check of the setup (#325) and what the owner says about the wallbox."""
    model: str = Field(min_length=1, max_length=40)
    host: str = Field(min_length=1, max_length=253)
    port: int | None = Field(None, ge=1, le=65535)  # None: the wallbox's usual ports
    unit: int | None = Field(None, ge=1, le=255)
    app_mode: str = Field("unknown", pattern="^(default|modbus_tcp|ocpp|unknown)$")
    wired: str = Field("unknown", pattern="^(yes|no|unknown)$")



class WallboxTestRequest(BaseModel):
    """A wallbox OpenAmpere reads itself, read once from the setup form."""
    model: str = Field("de_tuya", pattern="^(de_tuya|foxess_ac|weidmueller_ac_smart|goe)$")
    host: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9.-]+$")
    local_key: str = Field("", max_length=64)  # Tuya
    port: int | None = Field(None, ge=1, le=65535)  # Modbus; None: the model's usual port
    unit: int | None = Field(None, ge=1, le=255)
    id: str | None = Field(None, max_length=16)


UPLOAD_PREFIXES = (".cloud-upload-", ".restore-upload-")


def remove_stale_uploads(folder: Path) -> None:
    """Uploads left behind by a crash or a power cut while a file arrived: no upload runs before the start (#245)."""
    for prefix in UPLOAD_PREFIXES:
        for path in folder.glob(f"{prefix}*"):
            try:
                path.unlink()
                log.info("removed a left-over upload: %s", path.name)
            except OSError as err:
                log.warning("could not remove the left-over upload %s: %s", path.name, err)
BACKGROUND_EVERY_S = 30.0  # the background jobs and grid charging run this often


def create_app(runtime: Runtime) -> FastAPI:
    storage, collector = runtime.storage, runtime.collector
    installation_id = storage_installation_id(storage)
    battery = BatteryControl(runtime)
    export_limit = ExportLimitControl(runtime)
    extra_batteries: dict[str, BatteryControl] = {}  # the further inverters' battery settings (#619)

    def battery_of(inverter: str | None) -> BatteryControl:
        """The battery settings of the first inverter, or of a further one by its id (#619)."""
        if not inverter or inverter == MAIN_INVERTER:
            return battery
        extra = runtime.extra(inverter)
        if extra is None:
            raise HTTPException(404, "Diesen Wechselrichter gibt es nicht (mehr). Bitte die Seite neu laden.")
        control = extra_batteries.get(inverter)
        if control is None or control.source is not extra:  # made again after a change of its settings
            control = extra_batteries[inverter] = BatteryControl(runtime, extra)
        return control

    def battery_capacity() -> float:
        """The size of all batteries: with further inverters (#619) the sum of their sizes when each is known (the
        combined counters count all batteries), else the size entered for the battery."""
        sizes = [runtime.config.inverter.capacity_kwh, *(e.entry.capacity_kwh for e in collector.extras
                                                          if not e.entry.no_battery)]
        if collector.extras and all(size > 0 for size in sizes):
            return sum(sizes)
        return runtime.config.battery.capacity_kwh

    def inverters_view(serial_shown: bool) -> list[dict]:
        """Every inverter once there is more than one (#619): name, connection and device; empty with one."""
        if not collector.extras:
            return []
        items = [{"id": MAIN_INVERTER, "name": runtime.config.inverter.name, "connected": collector.connected,
                  "last_error": collector.last_error, "wrong_device": collector.wrong_device,
                  "device": collector.device, "capacity_kwh": runtime.config.inverter.capacity_kwh, "own_grid": False,
                  "in_first": False, "no_battery": False}]
        items += [{"id": e.entry.id, "name": e.entry.name, "connected": e.connected, "last_error": e.last_error,
                   "wrong_device": e.wrong_device, "device": e.device, "capacity_kwh": e.entry.capacity_kwh,
                   "own_grid": e.entry.own_grid, "in_first": e.entry.in_first,
                   "no_battery": e.entry.no_battery, "stale": not e.fresh()}
                  for e in collector.extras]
        for item in items:
            device = item["device"]
            item["device"] = dict(device.__dict__) if device else None
            if item["device"] and not serial_shown:  # identifies the installation (#164)
                item["device"]["serial"] = privacy.shorten(item["device"].get("serial"))
        return items

    rediscovery = Rediscovery(runtime)
    charging = AllGridCharging(runtime)  # every battery OpenAmpere controls (#619)
    runtime.before_extras_change = charging.release_removed
    gridmeter = GridMeter(runtime)
    billing = Billing(runtime.storage, runtime.tariffs, gridmeter)
    evcc = Evcc(runtime)
    wallboxes = NativeWallboxes(runtime)
    surplus = SurplusControl(runtime, evcc, wallboxes)
    cars = Cars(runtime, wallboxes)
    submeters = SubMeters(runtime)
    devices = Devices(runtime, surplus, evcc, wallboxes, cars, submeters)
    notifier = Notifier(runtime, evcc, wallboxes)
    diagnostics = Diagnostics(runtime)
    diagnostics.wallboxes = wallboxes
    diagnostics.cars = cars
    diagnostics.consumers = surplus
    diagnostics.probe.exclusive = wallboxes.exclusive  # the check and the poll of a wallbox never overlap (#439)
    updates = Updates(runtime, VERSION)
    remote = Remote(runtime)
    home_assistant = ha_app.HomeAssistant()
    admins = ha_app.Admins()

    async def watchdog() -> None:
        """Background jobs: find the inverter after an IP change, exchange prices, notifications."""
        while True:
            await asyncio.sleep(BACKGROUND_EVERY_S)
            for job in (lambda: rediscovery.check(time.time()), runtime.tariffs.refresh_prices, notifier.check, updates.tick, gridmeter.tick,
                        diagnostics.watch_remote, home_assistant.refresh):
                try:
                    await job()
                except asyncio.CancelledError:
                    raise
                except Exception as err:  # noqa: BLE001 - never stop the watchdog
                    log.warning("background job failed: %s", err)

    async def charging_loop() -> None:
        """Grid charging, in a task of its own: in the per-poll mode a later switch-off waits for the next reading
        (#711), which must not hold up the notifications and the other background jobs."""
        while True:
            await asyncio.sleep(BACKGROUND_EVERY_S)
            try:
                await charging.tick(wait_for_reading=True)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - never stop the loop
                log.warning("grid charging failed: %s", err)

    async def refresh_wallboxes() -> None:
        wallboxes.refresh()  # in the background: an unplugged wallbox must not hold up the loop

    async def refresh_cars() -> None:
        cars.tick()  # the charges at the wallboxes; the manufacturer's data in the background (#401)

    async def fast_loop() -> None:
        """Every few seconds: read evcc and the wallboxes and share the solar surplus (the heating rod follows the
        sun)."""
        while True:
            await asyncio.sleep(max(5.0, min(runtime.config.inverter.poll_interval, 15.0)))
            for job in (evcc.refresh, refresh_wallboxes, surplus.tick, refresh_cars, submeters.refresh,
                        devices.record_async):
                try:
                    await job()
                except asyncio.CancelledError:
                    raise
                except Exception as err:  # noqa: BLE001 - never stop the loop
                    log.warning("surplus control failed: %s", err)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        remove_stale_uploads(Path(storage.path).resolve().parent)
        collector.start(app_start=True)
        runtime.cloud_import.resume_if_running()
        await home_assistant.refresh()
        if ha_app.active() and runtime.config.server.tls_port:  # the integration connects over HTTPS
            await home_assistant.announce(installation_id, runtime.config.server.tls_port, runtime.tls.fingerprint)
        await home_assistant.notify_integration(Path(storage.path).resolve().parent)
        watchdog_task = asyncio.create_task(watchdog())
        fast_task = asyncio.create_task(fast_loop())
        charging_task = asyncio.create_task(charging_loop())
        yield
        watchdog_task.cancel()
        fast_task.cancel()
        charging_task.cancel()
        # each step on its own, the remote control of the inverter first: an error in one must not skip the others;
        # a wallbox keeps charging as it is (it has no watchdog, and a restart for an update should not stop the car),
        # except one whose watchdog would charge on with its fallback current: let go of, a charge started stopped (#465)
        steps = (lambda: charging.stop("OpenAmpere wird beendet"), surplus.stop, wallboxes.wait,
                 lambda: wallboxes.release_real("OpenAmpere wird beendet"),
                 lambda: runtime.cloud_import.stop(status="running"),  # keeps running after the next start
                 collector.stop,
                 notifier.close)  # last: it may wait a few seconds for an e-mail being sent
        for step in steps:
            try:
                await step()
            except Exception:  # noqa: BLE001
                log.exception("error while shutting down")

    # no /docs, /redoc and /openapi.json: the app does not need them and they are open on the home network (#164)
    app = FastAPI(title="OpenAmpere", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(BodyLimit)
    auth = Auth(storage)
    tokens = ApiTokens(storage)
    pairing = Pairing(tokens, lambda: runtime.tls.fingerprint)
    live_apps: dict[str, dict] = {}  # apps with an open live connection right now (#79)
    # short-lived links for downloads that open in their own window (iPhone home-screen app, see /api/backup/link):
    # token -> (valid until, the session that asked for it)
    download_links: dict[str, tuple[float, str]] = {}

    def use_download_link(token: str | None, method: str) -> bool:
        """A link works once, and only while the session that asked for it is valid (no longer after logging out,
        logging out everywhere or a new password, GHSA-f9rp-mp8c-m936). HEAD does not use it up."""
        now = time.time()
        for key in [k for k, (until, _) in download_links.items() if until < now]:
            del download_links[key]
        link = download_links.get(token or "")
        if link is None or not auth.valid(link[1]):
            return False
        if method == "GET":
            del download_links[token]
        return True

    def origin_ok(origin: str | None, host: str | None) -> bool:
        """Requests from other web sites carry their own Origin; same-origin requests match the Host."""
        if not origin or origin == "null":
            return origin is None
        return origin.split("://", 1)[-1].rstrip("/").lower() == (host or "").lower()

    origin_warned: dict[tuple[str, str], float] = {}
    ORIGIN_WARNINGS_PER_HOUR = 5  # in all: foreign sites choose their Origin and must not fill the log

    def warn_origin(origin: str | None, host: str | None) -> None:
        """A refused Origin, at most once an hour per pair (#460): usually a reverse proxy that does not pass on the
        host name, so the browser's domain does not match the Host. In the log, so the diagnostics report shows it
        (host names pseudonymised there)."""
        key, now = (str(origin)[:MAX_HOST_SHOWN], str(host)[:MAX_HOST_SHOWN]), time.time()
        if now - origin_warned.get(key, 0.0) < 3600 \
                or sum(now - at < 3600 for at in origin_warned.values()) >= ORIGIN_WARNINGS_PER_HOUR:
            return
        if len(origin_warned) >= 50:  # foreign sites choose their Origin: never a growing list
            origin_warned.clear()
        origin_warned[key] = now
        log.warning("refused a request from origin %s to host %s: a reverse proxy probably does not pass on the "
                    "original host name (nginx: proxy_set_header Host $host;)", *key)

    def host_ok(conn: HTTPConnection) -> bool:
        """Against DNS rebinding. Through the Home Assistant sidebar the Host is the address Home Assistant was opened
        with, also a remote one (#344): Home Assistant checked the login there. For requests and WebSockets alike."""
        return ha_app.via_ingress(conn) or host_allowed(conn.headers.get("host"), runtime.config.server.allowed_hosts)

    @app.middleware("http")
    async def security(request: Request, call_next):
        host = request.headers.get("host")
        # through the Home Assistant sidebar only admins of Home Assistant count as logged in: the Supervisor forwards
        # every user (#300)
        ingress = ha_app.via_ingress(request)
        request.state.ha_admin = ingress and await admins.is_admin(request.headers.get(ha_app.USER_HEADER))
        if not host_ok(request):
            if len(host or "") > MAX_HOST_SHOWN:
                host = f"{host[:MAX_HOST_SHOWN]}…"
            return JSONResponse({"detail": f"Zugriff über „{host}“ ist nicht erlaubt. Öffne OpenAmpere über die "
                                           "IP-Adresse und trage den Namen unter Mehr → Zugriffsschutz → Eigene "
                                           "Adressen ein."}, 421)
        path = request.scope["path"]  # the path the routes see, not one read from the URL with the Host in it
        writing = request.method not in ("GET", "HEAD", "OPTIONS")
        if path.startswith(external.PREFIX + "/") or path == external.PREFIX:
            # other apps (#76): only with a token in the Authorization header and only over HTTPS; no cookies,
            # so cross-site requests cannot use it and the CSRF checks of the web app do not apply
            if request.url.scheme != "https":
                return JSONResponse({"detail": "Nur über HTTPS erreichbar.", "code": "https_required"}, 403)
            if path.startswith(external.PREFIX + "/pair/"):
                return await call_next(request)  # pairing: the app gets its token only after approval in the web app
            token = tokens.check(external.bearer(request.headers.get("authorization")))
            if token is None:
                return JSONResponse({"detail": "Zugang ungültig oder widerrufen.", "code": "token_invalid"}, 401)
            if writing and token["scope"] != "control":
                return JSONResponse({"detail": "Dieser Zugang darf nur lesen.", "code": "read_only"}, 403)
            request.state.token = token
            return await call_next(request)
        if path == "/api/backup" and not writing and use_download_link(request.query_params.get("token"), request.method):
            return await call_next(request)
        if path.startswith("/api/") and (writing or path in PROTECTED_READS):
            if writing and (not origin_ok(request.headers.get("origin"), host) or request.headers.get(CSRF_HEADER) != "1"):
                if request.headers.get("origin") and not origin_ok(request.headers.get("origin"), host):
                    warn_origin(request.headers.get("origin"), host)
                return JSONResponse({"detail": "Anfrage abgelehnt (fremde Herkunft)."}, 403)
            if ingress and path not in PUBLIC_WRITES:
                if not request.state.ha_admin:
                    return JSONResponse({"detail": "Nur Administratoren von Home Assistant dürfen in OpenAmpere etwas "
                                                   "ändern.", "code": "home_assistant_admin"}, 403)
            elif path not in PUBLIC_WRITES:
                if not auth.configured:
                    return JSONResponse({"detail": "Bitte zuerst ein Passwort festlegen.", "code": "setup_required"}, 401)
                if not auth.valid(request.cookies.get(SESSION_COOKIE)):
                    return JSONResponse({"detail": "Bitte anmelden.", "code": "login_required"}, 401)
        return await call_next(request)

    # added after the security check, so it also translates the errors that check returns
    @app.middleware("http")
    async def translate_errors(request: Request, call_next):
        """Error messages in the language of the web app, if it asks for one (#104)."""
        response = await call_next(request)
        lang = request.headers.get(i18n.HEADER)
        if (not lang or lang == "de" or response.status_code < 400
                or response.headers.get("content-type") != "application/json"):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        headers = {k: v for k, v in response.headers.items() if k.lower() not in ("content-length", "content-type")}
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("detail"), str):
            data["detail"] = i18n.translate(data["detail"], lang)
            return JSONResponse(data, status_code=response.status_code, headers=headers)
        return Response(body, status_code=response.status_code, headers=headers, media_type="application/json")

    # added last, so it covers every answer, also the errors of the checks above
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in (INGRESS_HEADERS if ha_app.via_ingress(request) else SECURITY_HEADERS).items():
            response.headers.setdefault(name, value)
        return response

    def ha_admin(request: Request) -> bool:
        """An admin of Home Assistant through its sidebar (set by the security check)."""
        return getattr(request.state, "ha_admin", False)

    def actor(request: Request) -> str | None:
        """Who changed something, for the control log: an admin of Home Assistant through its sidebar, with the name
        from the list of users of Home Assistant, not from a header (#305). None in the web app itself."""
        if not ha_admin(request):
            return None
        return f"{admins.name(request.headers.get(ha_app.USER_HEADER)) or '?'} (Home Assistant)"

    def by(request: Request) -> dict:
        """The "source" of a control log entry, if any."""
        source = actor(request)
        return {"source": source} if source else {}

    def logged_in(request: Request) -> bool:
        return ha_admin(request) or auth.valid(request.cookies.get(SESSION_COOKIE))

    def start_session(response: Response, request: Request, salt: str) -> None:
        """salt: of the password entry the login was checked against (the session ends with it)."""
        if ha_app.via_ingress(request):
            return  # no cookies: they would belong to the address of Home Assistant
        # Secure where the request came over HTTPS: the cookies then never travel over plain HTTP. In the home
        # network the app is opened over HTTP, so it cannot be set there.
        secure = request.url.scheme == "https"
        response.set_cookie(SESSION_COOKIE, auth.create_session(salt), max_age=SESSION_TTL_S, httponly=True,
                            samesite="strict", path="/", secure=secure)
        remember_device(response, request)

    def remember_device(response: Response, request: Request) -> None:
        """A new device cookie (see Auth.remember_device), not through the Home Assistant sidebar."""
        if ha_app.via_ingress(request):
            return
        device = auth.remember_device(request.cookies.get(DEVICE_COOKIE))
        response.set_cookie(DEVICE_COOKIE, device, max_age=DEVICE_TTL_S, httponly=True, samesite="strict",
                            path="/api/auth", secure=request.url.scheme == "https")

    def verify_password(request: Request, password: str) -> str | None:
        return auth.verify_password(password, request.client.host if request.client else None,
                                   request.cookies.get(DEVICE_COOKIE))

    @app.get("/api/health")
    async def liveness():
        """For Docker's HEALTHCHECK and the watchdog of Home Assistant (__main__.HEALTH_PATH, ha-app/config.yaml): no
        login, no inverter. Answered on the event loop without the database lock or the thread pool, so a slow
        database or busy threads do not count as a hang, and a hung event loop does."""
        return {"ok": True}

    # ---- access protection ---------------------------------------------------

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        status = {"configured": auth.configured, "authenticated": logged_in(request)}
        if auth.locked:
            status["locked"] = True
        if ha_app.active():
            status["home_assistant"] = "ingress" if ha_app.via_ingress(request) else "direct"
        return status

    @app.post("/api/auth/setup")
    def auth_setup(body: PasswordRequest, request: Request, response: Response):
        if ha_app.active() and not ha_admin(request):
            # otherwise anybody in the home network (or any user of Home Assistant) could set it before its owner
            raise HTTPException(403, "Das Passwort legt ein Administrator von Home Assistant fest: OpenAmpere in der "
                                     "Seitenleiste öffnen, dann Mehr → Zugriffsschutz.")
        if auth.locked and not ha_admin(request):
            raise HTTPException(403, "Die Datenbank war beschädigt, und das bisherige Passwort ließ sich nicht "
                                     "übernehmen. Damit niemand sonst im Heimnetz ein Passwort festlegen kann, bitte "
                                     "zuerst auf dem Server im Terminal „openampere reset-password“ ausführen (wie "
                                     "bei einem vergessenen Passwort). Danach hier ein neues Passwort festlegen.")
        try:
            salt = auth.setup(body.password)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        if not salt:
            raise HTTPException(409, "Es ist bereits ein Passwort festgelegt.")
        start_session(response, request, salt)
        return {"configured": True, "authenticated": True}

    @app.post("/api/auth/login")
    def auth_login(body: PasswordRequest, request: Request, response: Response):
        try:
            salt = verify_password(request, body.password)
        except PermissionError as err:
            raise HTTPException(429, str(err)) from None
        if not salt:
            raise HTTPException(401, "Falsches Passwort.")
        start_session(response, request, salt)
        return {"configured": True, "authenticated": True}

    @app.post("/api/auth/logout")
    def auth_logout(request: Request, response: Response, everywhere: bool = False):
        token = request.cookies.get(SESSION_COOKIE)
        # logging out every device is only allowed for a logged-in device (or through the Home Assistant sidebar)
        if everywhere and (auth.valid(token) or ha_admin(request)):
            auth.revoke(token, everywhere=True)
            auth.forget_devices()
            # the device that asked stays known: others trying passwords cannot lock its owner out (as after a new
            # password)
            remember_device(response, request)
        else:
            auth.revoke(token)
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"authenticated": False}

    @app.post("/api/auth/password")
    def auth_change_password(body: ChangePasswordRequest, request: Request, response: Response):
        try:
            # through the Home Assistant sidebar an admin of Home Assistant asks: also when the password is forgotten
            admin = ha_admin(request)
            current = None if admin else verify_password(request, body.current)
            # replaces only the entry the current password was checked against, not one changed or reset meanwhile
            salt = auth.set_password(body.new, replacing=current) if admin or current else None
            if not salt:
                raise HTTPException(401, "Das bisherige Passwort stimmt nicht.")
        except PermissionError as err:
            raise HTTPException(429, str(err)) from None
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        auth.revoke(None, everywhere=True)  # other devices must log in again
        auth.forget_devices()
        start_session(response, request, salt)
        return {"authenticated": True}

    # ---- access tokens for other apps (#76) --------------------------------------

    def tls_view() -> dict:
        port = runtime.config.server.tls_port
        return {"port": port or None, "fingerprint": runtime.tls.fingerprint if port else None, "error": runtime.tls_error}

    def tokens_view() -> dict:
        return {"tokens": [{**t, "live_since": (live_apps.get(t["id"]) or {}).get("since")} for t in tokens.list()],
                "pairing": pairing.pending(), "tls": tls_view()}

    @app.get("/api/tokens")
    def get_tokens():
        return tokens_view()

    @app.post("/api/tokens/pairing/{request_id}")
    def decide_pairing(request_id: str, request: Request, body: dict = Body(...)):
        approve, scope = bool(body.get("approve")), str(body.get("scope") or "read")
        if scope not in ("read", "control"):
            raise HTTPException(400, "Unbekannte Berechtigung.")
        try:
            entry = pairing.decide(request_id, approve, scope)
        except KeyError:
            raise HTTPException(404, "Die Anfrage ist abgelaufen. Bitte die Kopplung in der App neu starten.") from None
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        if approve:
            storage.log_control("token_created", {"name": entry["name"], "scope": entry["scope"], "via": "Kopplung",
                                                  **by(request)}, False, "ok")
        return tokens_view()

    @app.post("/api/tokens")
    def create_token(body: TokenRequest, request: Request):
        port = runtime.config.server.tls_port
        if not port:
            raise HTTPException(409, "Der HTTPS-Port ist ausgeschaltet (server.tls_port). Ohne ihn können sich "
                                     "andere Apps nicht sicher verbinden.")
        try:
            token, entry = tokens.create(body.name, body.scope)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        storage.log_control("token_created", {"name": entry["name"], "scope": entry["scope"], **by(request)}, False,
                            "ok")
        # the address the browser uses is usually the one Home Assistant can reach, too
        code = connection_code(request.url.hostname or "", port, runtime.tls.fingerprint, token)
        return {"token": entry, "code": code, **tokens_view()}

    @app.delete("/api/tokens/{token_id}")
    def delete_token(token_id: str, request: Request):
        try:
            name = next(t["name"] for t in tokens.list() if t["id"] == token_id)
            tokens.revoke(token_id)
        except (StopIteration, KeyError):
            raise HTTPException(404, "Zugang nicht gefunden.") from None
        storage.log_control("token_revoked", {"name": name, **by(request)}, False, "ok")
        return tokens_view()

    external.register(app, runtime, tokens, pairing, installation_id=installation_id, version=VERSION, battery=battery,
                      charging=charging, surplus=surplus, devices=devices, live_apps=live_apps, wallboxes=wallboxes,
                      battery_of=battery_of)

    # ---- live ------------------------------------------------------------

    @app.get("/api/status")
    def status(request: Request):
        latest = collector.latest
        control = runtime.config.control
        device = dict(collector.device.__dict__) if collector.device else None
        firmware = storage.get_meta("firmware") or {}
        database = {key: storage.get_meta(f"database_{key}") for key in ("damaged", "restored", "rollback")}
        database["ha_backup"] = storage.get_meta(ha_app.BACKUP_RESTORED)  # Home Assistant restored a backup (#350)
        if not logged_in(request):  # the serial number identifies the installation (#164): shortened without login
            if device:
                device["serial"] = privacy.shorten(device.get("serial"))
            firmware = {**firmware, "serial": privacy.shorten(firmware.get("serial"))} if firmware else firmware
            database = {key: bool(value) for key, value in database.items()}  # what happened, not when or which file
        else:  # only the name of a kept file: older versions stored the whole path, which says nothing to the owner
            database = {key: {k: Path(v).name if k in ("file", "kept") and isinstance(v, str) else v
                              for k, v in value.items()} if isinstance(value, dict) else value
                        for key, value in database.items()}
        return {
            "version": VERSION,
            "configured": collector.configured,
            "connected": collector.connected,
            "last_error": collector.last_error,
            # another device answers at the inverter's address (#567): since when, serial numbers shortened
            "wrong_device": collector.wrong_device,
            "android": android.active(),  # runs in the Android app on a tablet (#567)
            "last_update": latest.timestamp if latest else None,
            "stale": collector.stale,
            "timezone": runtime.config.timezone,
            "clock_wrong": storage.clock_wrong,
            "web_build": WEB_BUILD,
            "relocated": storage.get_meta("relocated"),
            "database": database,
            "devices": {"grid_charging": charging.active, "items": [d for d in devices.live() if d["enabled"]]},
            "poll_interval": collector.poll_interval(),
            "device": device,
            "inverters": inverters_view(logged_in(request)),  # with more than one (#619)
            # the access token of the device runs out (Enphase, #538); in days, as the diagnostics, whose report is
            # shared and must not tell the day the owner made the token (on the home network that is no secret)
            "token_days_left": collector.token_days_left(runtime.tz),
            "energy_step_wh": collector.energy_step_wh(),
            # what a meter at the inverter reads for a second PV inverter (SAJ Meter B), also before it is counted
            # (#419); None if the inverter has no such meter
            "external_pv_w": collector.external_pv_w,
            # the inverter's grid counters do not fit the live grid power (#812); None: too little recorded, or a
            # device that needs no comparison
            "grid_counters_differ": check["differs"] if (check := collector.grid_check()) else None,
            "firmware": {**firmware, "history": storage.get_meta("firmware_history") or []},
            "control": {"enabled": control.enabled, "dry_run": control.dry_run},
            "home_assistant": home_assistant.view(),  # only for the Home Assistant app (#300)
            "storage": collector.storage_state(),
            # only which settings, not their values: the status is open without login (#164)
            "overwritten": storage.last_overwrite(time.time() - OVERWRITE_SHOWN_S),
        }

    # ---- settings & setup ------------------------------------------------

    @app.get("/api/settings")
    def get_settings(request: Request):
        return runtime.settings_view(authenticated=logged_in(request))

    @app.put("/api/settings")
    async def put_settings(request: Request, changes: dict = Body(...)):
        expected = changes.pop("_revision", None)
        # null is the placeholder of a value hidden without login (#164): never store it over the real value
        changes = {k: v for k, v in changes.items() if not (k in PRIVATE and v is None)}
        if expected is not None and expected != runtime.settings_revision:
            raise HTTPException(409, "Die Einstellungen wurden inzwischen auf einem anderen Gerät geändert. "
                                     "Bitte die Seite neu laden und die Änderung wiederholen.")
        try:
            return await runtime.update_settings(changes, source=actor(request))
        except PermissionError as err:
            raise HTTPException(409, str(err)) from None
        except (ValueError, KeyError) as err:
            raise HTTPException(400, str(err)) from None

    @app.get("/api/setup/networks")
    def setup_networks():
        return {"prefixes": discovery.local_prefixes()}

    @app.get("/api/setup/drivers")
    def setup_drivers():
        return {"drivers": [{"key": k, "label": v} for k, v in registry.LABELS.items()]}

    @app.post("/api/setup/scan")
    async def setup_scan(request: ScanRequest):
        try:
            return {"devices": await discovery.scan(runtime, request.prefix, request.port, request.unit)}
        except ValueError as err:
            raise HTTPException(400, str(err)) from None

    @app.post("/api/setup/test")
    async def setup_test(target: Target):
        return await discovery.test_connection(runtime, target.host.strip(), target.port, target.unit, target.driver,
                                               token=target.token.strip())

    @app.post("/api/setup/accept-device")
    async def setup_accept_device(request: Request, inverter: str | None = Query(None, max_length=12)):
        """The other device at the address is the owner's new inverter (#567): read and controlled from now on.
        inverter: the id of a further inverter (#619); none for the first one."""
        target, host, named = collector, runtime.config.inverter.host, {}
        if inverter and inverter != MAIN_INVERTER:
            target = runtime.extra(inverter)
            if target is None:
                raise HTTPException(404, "Diesen Wechselrichter gibt es nicht (mehr). Bitte die Seite neu laden.")
            host, named = target.entry.host, {"inverter": target.entry.name or target.entry.id}
        wrong = target.wrong_device
        if wrong is None or not await target.accept_device(host):
            raise HTTPException(409, "Unter der Adresse antwortet kein anderer Wechselrichter.")
        storage.log_control("inverter_accepted", {"from": {"serial": wrong["expected"]}, "to": {"serial": wrong["found"]},
                                                  **named, **by(request)}, False, "ok")
        return {"ok": True}

    @app.post("/api/inverter/reconnect")
    async def inverter_reconnect(inverter: str | None = Query(None, max_length=12)):
        """Connect to the inverter again at once instead of after the waiting time (#640), like a restart.
        inverter: the id of a further inverter (#619); none for the first one."""
        target = collector
        if inverter and inverter != MAIN_INVERTER:
            target = runtime.extra(inverter)
            if target is None:
                raise HTTPException(404, "Diesen Wechselrichter gibt es nicht (mehr). Bitte die Seite neu laden.")
        if not target.configured:
            raise HTTPException(409, "Es ist noch kein Wechselrichter eingerichtet.")
        # connected already: nothing to do, the app shows it with the next status
        return {"ok": True, "retrying": target.retry_now()}

    # ---- battery control -------------------------------------------------

    @app.get("/api/battery/health")
    def battery_health():
        return health.battery(storage, collector.latest, battery_capacity())

    @app.get("/api/battery/settings")
    async def get_battery_settings(inverter: str | None = Query(None, max_length=12)):
        """inverter: the id of a further inverter (#619); none for the first one."""
        control = battery_of(inverter)
        try:
            return await control.read(shared=True)
        except NotConnected as err:
            raise HTTPException(503, str(err)) from None
        except Exception as err:  # e.g. timeout through a proxy; the technical text goes to the log, not to the app
            log.warning("reading from the inverter failed: %s", err)
            raise HTTPException(504, "Der Wechselrichter antwortet nicht. Bitte gleich noch einmal versuchen.") from None

    @app.put("/api/battery/settings")
    async def put_battery_settings(request: Request, changes: dict = Body(...),
                                   inverter: str | None = Query(None, max_length=12)):
        confirm = changes.pop("confirm_low_reserve", False) is True  # the warning in the app was confirmed (#313)
        control = battery_of(inverter)
        try:
            return await control.write(changes, source=actor(request), confirm_low_reserve=confirm)
        except ControlDisabled as err:
            raise HTTPException(403, str(err)) from None
        except ConfirmationRequired as err:
            raise HTTPException(428, str(err)) from None
        except NotConnected as err:
            raise HTTPException(503, str(err)) from None
        except WriteFailed as err:
            raise HTTPException(502, str(err)) from None
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except Exception:  # reading the current values failed, e.g. timeout through a proxy
            raise HTTPException(504, "Der Wechselrichter antwortet nicht. Bitte später erneut versuchen.") from None

    @app.get("/api/grid/export-limit")
    async def get_export_limit():
        try:
            return await export_limit.read(shared=True)
        except NotConnected as err:
            raise HTTPException(503, str(err)) from None
        except Exception as err:  # e.g. timeout through a proxy; the technical text goes to the log, not to the app
            log.warning("reading from the inverter failed: %s", err)
            raise HTTPException(504, "Der Wechselrichter antwortet nicht. Bitte gleich noch einmal versuchen.") from None

    @app.put("/api/grid/export-limit")
    async def put_export_limit(request: ExportLimitRequest, http: Request):
        try:
            return await export_limit.write(request.limit_w, confirmed=request.grid_operator_confirmed,
                                            reference=request.confirmation_reference, source=actor(http))
        except ControlDisabled as err:
            raise HTTPException(403, str(err)) from None
        except ConfirmationRequired as err:
            raise HTTPException(428, str(err)) from None
        except NotConnected as err:
            raise HTTPException(503, str(err)) from None
        except WriteFailed as err:
            raise HTTPException(502, str(err)) from None
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except Exception:
            raise HTTPException(504, "Der Wechselrichter antwortet nicht. Bitte später erneut versuchen.") from None

    @app.get("/api/control/log")
    def get_control_log(request: Request, limit: int = Query(50, ge=0)):
        """limit=0: the whole log, for the export. "note": the reason or error in the language of the app (#153)."""
        lang = request.headers.get(i18n.HEADER)
        return {"entries": [{**e, "note": i18n.log_note(e["result"], lang)} for e in storage.control_log(limit)]}

    @app.get("/api/control/log/report")
    def get_control_log_report(request: Request, limit: int = Query(100, ge=1, le=1000)):
        """The newest entries for a report (#329): masked by privacy.py like every export for a report."""
        lang = request.headers.get(i18n.HEADER)
        entries = [{**e, "note": i18n.log_note(e["result"], lang)} for e in storage.control_log(limit)]
        return {"entries": privacy.control_log_for_report(runtime, entries, time.time())}

    # ---- history import from the former vendor cloud ---------------------

    @app.get("/api/import/cloud")
    def cloud_import_status():
        return {**runtime.cloud_import.view(), "key_set": bool(runtime.config.cloud.api_key)}

    @app.post("/api/import/cloud/start")
    async def cloud_import_start():  # async: the job is an asyncio task on the server's event loop
        try:
            runtime.cloud_import.start()
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return cloud_import_status()

    @app.post("/api/import/cloud/stop")
    async def cloud_import_stop():
        await runtime.cloud_import.stop()
        return cloud_import_status()

    @app.post("/api/import/cloud/file")
    async def cloud_import_file(request: Request):
        # written to a file while it arrives: a large upload must not fill the memory of a Raspberry Pi (#223)
        folder = Path(storage.path).resolve().parent
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            raise HTTPException(400, "Ungültige Anfrage.") from None
        if length > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Datei zu groß (max. 500 MB).")
        if length > shutil.disk_usage(folder).free:  # like the restore of a backup (#245)
            raise HTTPException(507, "Nicht genug freier Speicherplatz für die Datei.")
        fd, name = tempfile.mkstemp(prefix=".cloud-upload-", dir=folder)
        upload, size = Path(name), 0
        try:
            with open(fd, "wb") as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "Datei zu groß (max. 500 MB).")
                    file.write(chunk)
            return await asyncio.to_thread(cloud_import.import_zip, storage, upload)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except OSError as err:
            log.warning("could not store the uploaded export: %s", err)
            raise HTTPException(507, "Die Datei ließ sich nicht speichern. Bitte prüfen, ob genug freier "
                                     "Speicherplatz da ist.") from None
        finally:
            upload.unlink(missing_ok=True)

    # ---- data ------------------------------------------------------------

    @app.get("/api/outages")
    def outages():
        """Power cuts: the running one and the history (off-grid mode of the inverter)."""
        return collector.outages.view()

    @app.delete("/api/outages/{start}")
    def remove_outage(start: float, request: Request):
        """"Das war kein Stromausfall": remove an entry from the history (#95)."""
        if not collector.outages.remove(start):
            raise HTTPException(404, "Diesen Stromausfall gibt es nicht.")
        when = datetime.datetime.fromtimestamp(start, runtime.tz).strftime("%d.%m.%Y %H:%M")
        storage.log_control("outage_removed", {"from": {"outage": when}, "to": {"outage": "entfernt"},
                                               **by(request)}, False, "kein Stromausfall")
        return collector.outages.view()

    @app.get("/api/storage")
    def storage_usage():
        """Database size, free space and an estimate per year of detail readings (retention setting)."""
        usage = storage.usage()
        # one detail row per poll; about 130 bytes each including index and device readings
        per_day = 86400 / max(1.0, runtime.config.inverter.poll_interval) * 130
        return {**usage, "bytes_per_year": round(per_day * 365), "retention_days": runtime.config.storage.raw_retention_days}

    @app.post("/api/backup/link")
    def backup_link(request: Request):
        """A download link valid for 10 minutes without the login cookie: on the iPhone, downloads from the
        home-screen app must open in their own window (with a "Done" button), which does not share the cookie."""
        token = secrets.token_urlsafe(24)
        download_links[token] = (time.time() + 600, request.cookies.get(SESSION_COOKIE, ""))
        return {"url": f"/api/backup?token={token}", "valid_s": 600}

    @app.get("/api/backup")
    def backup(background: BackgroundTasks):
        tmp = Path(tempfile.mkdtemp()) / "openampere.db"
        storage.backup(tmp, drop_settings=SECRETS)
        background.add_task(shutil.rmtree, tmp.parent, ignore_errors=True)  # incl. SQLite side files
        name = time.strftime("openampere-backup-%Y-%m-%d.db")
        return FileResponse(tmp, filename=name, media_type="application/vnd.sqlite3")

    @app.post("/api/backup/restore")
    async def restore_backup(request: Request):
        """Replaces the database with an uploaded backup and starts OpenAmpere again (#165). The current database
        is kept as a copy; password, sessions and secrets stay those of the running installation."""
        folder = Path(storage.path).resolve().parent
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            raise HTTPException(400, "Ungültige Anfrage.") from None
        if length > MAX_BACKUP_BYTES:
            raise HTTPException(413, "Datei zu groß (max. 4 GB).")
        if length > shutil.disk_usage(folder).free:
            raise HTTPException(507, "Nicht genug freier Speicherplatz für die Sicherung.")
        fd, name = tempfile.mkstemp(prefix=".restore-upload-", dir=folder)
        upload, size = Path(name), 0
        try:
            with open(fd, "wb") as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_BACKUP_BYTES:
                        raise HTTPException(413, "Datei zu groß (max. 4 GB).")
                    file.write(chunk)
            outside = runtime.outside_secrets()  # the backup does not move them (GHSA-8mjv-f2x6-2v3h)
            await asyncio.to_thread(storage.stage_restore, upload, source=actor(request),
                                    settings=lambda backup, current: restore_settings(backup, current, outside))
        except InvalidBackup as err:
            raise HTTPException(400, str(err)) from None
        except OSError as err:
            log.warning("could not store the uploaded backup: %s", err)
            raise HTTPException(507, "Die Sicherung ließ sich nicht speichern. Bitte prüfen, ob genug freier "
                                     "Speicherplatz da ist.") from None
        finally:
            for suffix in ("", "-wal", "-shm", "-journal"):  # its data was copied when it was valid
                Path(f"{upload}{suffix}").unlink(missing_ok=True)
        log.warning("backup uploaded, OpenAmpere starts again to restore it")
        return {"restarting": runtime.request_restart()}

    @app.delete("/api/database/damaged")
    def dismiss_damaged_database():
        """The owner has read the notice about the damaged database (and restored a backup or not)."""
        storage.delete_meta("database_damaged")
        return {"ok": True}

    @app.delete("/api/database/rollback")
    def dismiss_database_rollback():
        """The owner has read that an older version continues with the copy from before an upgrade (#166)."""
        storage.delete_meta("database_rollback")
        return {"ok": True}

    @app.delete("/api/database/ha-backup")
    def dismiss_ha_backup():
        """The owner has read that Home Assistant restored a backup with the password and app accesses of then."""
        storage.delete_meta(ha_app.BACKUP_RESTORED)
        return {"ok": True}

    def live_values(snap: Snapshot) -> dict:
        # the powers of the devices with every snapshot: the energy flow takes them from the same moment, not from a
        # status read up to 15 s earlier that would put a car just starting to charge into the house (#563)
        return {**snap.to_dict(), "device_power": devices.live_power()}

    @app.get("/api/live")
    def live():
        if not collector.latest:
            raise HTTPException(503, "Noch keine Messwerte")
        return live_values(collector.latest)

    @app.websocket("/api/live/ws")
    async def live_ws(ws: WebSocket):
        # live data reveals presence at home: only same-origin pages may subscribe
        host = ws.headers.get("host")
        origin = ws.headers.get("origin")
        if not host_ok(ws) or (origin is not None and not origin_ok(origin, host)):
            if host_ok(ws):
                warn_origin(origin, host)
            await ws.close(code=1008)
            return
        await ws.accept()
        queue = collector.subscribe()

        async def push():
            if collector.latest:
                await ws.send_json(live_values(collector.latest))
            while True:
                snap: Snapshot = await queue.get()
                await ws.send_json(live_values(snap))

        async def watch_close():
            # Returns as soon as the client disconnects or the server shuts down, even when no new
            # readings arrive (otherwise a stalled inverter would block a clean shutdown).
            while True:
                if (await ws.receive())["type"] == "websocket.disconnect":
                    return

        tasks = [asyncio.create_task(push()), asyncio.create_task(watch_close())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            for task in tasks:
                task.cancel()
            collector.unsubscribe(queue)

    # ---- energy ----------------------------------------------------------

    def bounds(period: str, date: str | None) -> tuple[float, float]:
        tz = runtime.tz
        if period == "all":  # the whole running time (#791): from the first recorded day to the end of today
            now = time.time()
            first = storage.first_quarter(0, now)
            day, today = (datetime.datetime.fromtimestamp(ts, tz).date() for ts in (now if first is None else first, now))
            return to_ts(day, tz), to_ts(today + datetime.timedelta(days=1), tz)
        if period not in PERIODS:
            raise HTTPException(400, "Unbekannter Zeitraum")
        try:
            start, end = period_bounds(period, parse_anchor(period, date, tz))
            return to_ts(start, tz), to_ts(end, tz)
        except OverflowError:  # a date at the end of the calendar, e.g. 9999-12-31 (#223)
            raise HTTPException(400, "Ungültiges Datum") from None
        except ValueError as err:
            raise HTTPException(400, str(err)) from None

    def bucket_bounds(period: str, date: str | None, resolution: str) -> tuple[float, float]:
        """bounds() of a history. The whole running time only per year: those are added up in the database, everything
        else would read the quarter hours of all years into memory (#791)."""
        if period == "all" and resolution != "year":
            raise HTTPException(400, "Für die gesamte Laufzeit gibt es nur Werte pro Jahr.")
        return bounds(period, date)

    @app.get("/api/energy/summary")
    def energy_summary(period: str = "day", date: str | None = None):
        start, end = bounds(period, date)
        flows = storage.energy_sum(start, end)
        quarters = flows.pop("quarters")
        latest = collector.latest
        running = storage.running_quarter(latest)
        partial_since = recorded_since = None
        money_rows = None
        if running and start <= running["ts"] < end:
            # stored quarters + the quarter hour that is still running = exactly what the counters say
            flows = {**{f: (flows[f] or 0) + running[f] for f in FLOWS},
                     EXTERNAL: add_part(flows.get(EXTERNAL), running.get(EXTERNAL))}
            quarters += 1
            first = storage.first_quarter(start, end) or running["ts"]
            if period == "day" and first > start + 900:
                # first day: recording started during the day; the inverter's daily counters are complete
                recorded_since = first
                today = {**latest.today.__dict__, "load": latest.today.consumption}  # not the load counter (#346)
                if today["pv"] is not None and today["load"] is not None and flows.get(EXTERNAL):
                    # the second PV inverter has no daily counter: what OpenAmpere recorded of it (#419)
                    today["pv"] += flows[EXTERNAL]
                    today["load"] += flows[EXTERNAL]
                if all(today.get(f) is not None for f in FLOWS) and today["pv"] >= flows["pv"]:
                    flows = {**{f: today[f] for f in FLOWS}, EXTERNAL: flows.get(EXTERNAL)}
                    money_rows = [{"ts": start, **flows}]  # the money must follow the same values (#15)
                else:
                    partial_since = first
        extra = [running] if running and start <= running["ts"] < end and money_rows is None else []
        if period == "all":  # one year after the other, so the quarter hours of all years are never in memory at once
            parts = [runtime.tariffs.money(a, b, runtime.tz, [r for r in extra if a <= r["ts"] < b])
                     for a, b in year_ranges(start, end, runtime.tz)]
            money = {key: any(p[key] for p in parts) if key == "incomplete" else round(sum(p[key] for p in parts), 2)
                     for key in parts[0]}
        else:
            money = runtime.tariffs.money(start, end, runtime.tz, extra, money_rows)
        # the inverter counted before OpenAmpere recorded: its own counter goes with the whole running time (#791)
        counted = {"inverter_pv_wh": latest.totals.pv if latest else None} if period == "all" else {}
        return {"period": period, "from": start, "to": end, "quarters": quarters, **counted,
                "partial_since": partial_since, "recorded_since": recorded_since, "energy_wh": flows,
                **ratios(flows), "money": money}

    @app.get("/api/energy/co2")
    def energy_co2():
        """CO₂ avoided by the solar power (#792): in total and this year, with the owner's factors."""
        start, end = bounds("all", None)
        year_start, _ = bounds("year", None)
        running = storage.running_quarter(collector.latest)

        def recorded(since: float) -> dict:
            flows = storage.energy_sum(since, end)
            now_running = running if running and since <= running["ts"] < end else {}
            return {f: (flows[f] or 0) + (now_running.get(f) or 0) for f in ("pv", EXTERNAL)}

        everything, this_year = recorded(start), recorded(year_start)["pv"]
        # The inverter counted before OpenAmpere recorded, but not what a second PV inverter on its meter produced.
        latest = collector.latest
        counter = latest.totals.pv if latest and latest.totals.pv is not None else storage.pv_counter()
        total = max(everything["pv"], (counter or 0) + everything[EXTERNAL])
        before = total > everything["pv"] * 1.01  # part of it from before the recording
        first = storage.first_quarter(start, end)
        since = datetime.datetime.fromtimestamp(first, runtime.tz).year if first else None
        if before:  # only the owner knows since when the inverter counts
            commissioned = runtime.config.pv.commissioning_date
            since = int(commissioned[:4]) if commissioned[:4].isdecimal() else None
        factors = runtime.config.co2
        total_kg, year_kg = (wh / 1000 * factors.grid_g_per_kwh / 1000 for wh in (total, this_year))
        return {"pv_wh": total, "since": since, "co2_kg": total_kg, "year_co2_kg": year_kg,
                "year": datetime.datetime.fromtimestamp(year_start, runtime.tz).year,
                # the recording began during this year: what was before it is missing in the year's value
                "year_from": first if before and first and first >= year_start + 86400 else None,
                "beech_kg_per_year": BEECH_KG_PER_YEAR, "beeches": total_kg / BEECH_KG_PER_YEAR,
                # config.yaml and the environment can hold 0, the app refuses it
                "year_km": year_kg * 1000 / factors.car_g_per_km if factors.car_g_per_km > 0 else None,
                "grid_g_per_kwh": factors.grid_g_per_kwh, "car_g_per_km": factors.car_g_per_km}

    # ---- tariffs & exchange prices ------------------------------------------

    @app.get("/api/tariffs")
    def get_tariffs():
        return {"tariffs": [asdict(t) for t in runtime.tariffs.all()], "eeg": runtime.eeg_view()}

    # ---- the owner's picture of the house (#793) ----

    @app.get("/api/house-picture")
    def get_house_picture():
        return {"picture": housepicture.load(storage)}

    @app.put("/api/house-picture")
    def put_house_picture(body: HousePictureRequest):
        try:
            housepicture.store(storage, body.picture)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return {"picture": housepicture.load(storage)}

    @app.delete("/api/house-picture")
    def delete_house_picture():
        storage.delete_meta(housepicture.META)
        return {"picture": None}

    @app.get("/api/update")
    def get_update():
        return updates.view()

    @app.post("/api/update")
    async def post_update(body: dict = Body(...)):
        if body.get("action") == "check":
            await updates.check(force=True)
        elif body.get("action") == "install":
            if not updates.available:
                raise HTTPException(409, "Es gibt keine neuere Version.")
            try:
                updates.request()
            except RuntimeError as err:
                raise HTTPException(409, str(err)) from None
        else:
            raise HTTPException(400, "Unbekannte Aktion.")
        return updates.view()

    # ---- access from anywhere with Tailscale (#83) ----------------------------

    @app.get("/api/remote")
    def get_remote():
        return remote.view()

    @app.post("/api/remote")
    def post_remote(body: dict = Body(...)):
        try:
            remote.request(str(body.get("action")))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except RuntimeError as err:
            raise HTTPException(409, str(err)) from None
        return remote.view()

    # ---- meter values of the grid operator (#60) -----------------------------

    @app.get("/api/gridmeter")
    def get_gridmeter(request: Request):
        return translated_gridmeter(request)

    def translated_gridmeter(request: Request) -> dict:
        """The view with its error in the app's language (#740)."""
        view = gridmeter.view()
        return {**view, "error": i18n.translate(view["error"], request.headers.get(i18n.HEADER)) if view["error"] else None}

    @app.post("/api/gridmeter/sync")
    async def sync_gridmeter(request: Request):
        """Fetch now, e.g. right after entering the login. The answer says whether it worked."""
        await gridmeter.sync(force=True)
        return translated_gridmeter(request)

    @app.get("/api/billing")
    def get_billing():
        return {"settings": billing.settings(), "status": billing.status(runtime.tz)}

    @app.put("/api/billing")
    def put_billing(body: dict = Body(...)):
        try:
            billing.save(body.get("settings") or {})
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return get_billing()

    @app.put("/api/tariffs")
    async def put_tariffs(body: dict = Body(...)):
        try:
            tariffs = runtime.tariffs.save(body.get("tariffs"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        await runtime.tariffs.refresh_prices()
        return {"tariffs": [asdict(t) for t in tariffs], "eeg": runtime.eeg_view()}

    @app.get("/api/charging")
    def get_charging():
        return charging.view()

    @app.put("/api/charging")
    async def put_charging(request: Request, body: dict = Body(...)):
        try:
            charging.save(body, source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        await charging.tick()
        return charging.view()

    @app.get("/api/devices")
    def get_devices():
        return {"devices": devices.live(), "today_wh": devices.today_wh(),
                "evcc": {"configured": evcc.configured, "error": evcc.error},
                "wallbox_first": surplus.wallbox_first()}

    @app.get("/api/devices/energy")
    def devices_energy(period: str = "day", date: str | None = None,
                       resolution: str = Query("60m", pattern="^(15m|60m|day|month|year)$")):
        start, end = bucket_bounds(period, date, resolution)
        return {"period": period, "resolution": resolution, "from": start, "to": end,
                **devices.energy(start, end, resolution)}

    @app.get("/api/devices/power")
    def devices_power(date: str | None = None, step: int = Query(300, ge=60, le=3600)):
        start, end = bounds("day", date)
        return {"from": start, "to": end, **devices.power(start, end, step)}

    def order_view() -> dict:
        o = surplus.order()
        names = {f"c:{c.id}": c for c in surplus.consumers}
        lps = (evcc.fresh() or {}).get("loadpoints", [])
        items = []
        for key in o["order"]:
            if key == "battery":
                items.append({"key": key, "name": "Speicher", "kind": "battery"})
            elif key == "wallbox":
                native = [wb.name for wb in wallboxes.enabled()]
                if evcc.configured or native:
                    titles = [lp["title"] for lp in lps if not lp["heating"]] + native
                    items.append({"key": key, "name": " / ".join(titles) or "Wallbox", "kind": "wallbox"})
            else:
                c = names[key]
                items.append({"key": key, "name": c.name, "kind": "heating_rod" if c.adjustable else "switch"})
        return {"items": items, "order": o["order"], "battery_soc": o["battery_soc"]}

    @app.get("/api/surplus-order")
    def get_surplus_order():
        return order_view()

    @app.put("/api/surplus-order")
    async def put_surplus_order(body: dict = Body(...)):
        order = list(body.get("order") or [])
        if "wallbox" not in order:  # the app hides the wallbox when none is set up
            order.insert(order.index("battery") + 1 if "battery" in order else 0, "wallbox")
        try:
            surplus.save_order(order, body.get("battery_soc", 50))
        except (TypeError, ValueError) as err:
            raise HTTPException(400, str(err)) from None
        result = order_view()
        if evcc.configured:
            try:
                result["evcc_synced"] = await evcc.set_priority_soc(surplus.evcc_priority_soc())
            except EvccError as err:
                result["evcc_synced"], result["evcc_error"] = False, err.message
        return result

    @app.post("/api/consumers/{consumer_id}/mode")
    async def consumer_mode(consumer_id: str, request: Request, body: dict = Body(...)):
        try:
            surplus.set_override(consumer_id, str(body.get("mode")), body.get("hours"), source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        await surplus.tick()
        return {"devices": devices.live()}

    @app.get("/api/consumers")
    def get_consumers(request: Request):
        return surplus.view(hide_urls=not logged_in(request))

    @app.put("/api/consumers")
    def put_consumers(body: dict = Body(...)):
        try:
            surplus.save(body.get("consumers"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return surplus.view()

    @app.post("/api/consumers/{consumer_id}/switch")
    async def switch_consumer(consumer_id: str, on: bool, request: Request):
        """Manual switch, e.g. to test the connection to a Shelly."""
        consumer = next((c for c in surplus.consumers if c.id == consumer_id), None)
        if consumer is None:
            raise HTTPException(404, "Verbraucher nicht gefunden")
        if not runtime.config.control.enabled:
            raise HTTPException(403, "Steuerung ist deaktiviert")
        if consumer.addresses_lost:
            raise HTTPException(409, "Die Schaltadressen dieses Geräts sind nicht lesbar, zum Beispiel nach dem "
                                     "Wiederherstellen einer Sicherung auf einem anderen Rechner. Bitte trage sie unter "
                                     "Mehr → Verbindung → Heizstab und weitere Geräte neu ein.")
        await surplus.switch(consumer, on, "von Hand geschaltet", time.time(), source=actor(request))
        return surplus.view()

    @app.get("/api/submeters")
    def get_submeters():
        return submeters.view()

    @app.put("/api/submeters")
    def put_submeters(body: dict = Body(...)):
        try:
            submeters.save(body.get("meters"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return submeters.view()

    @app.post("/api/submeters/test")
    async def test_submeter(body: dict = Body(...)):
        """Reads a measuring device as entered, before it is saved (#751); only reads, never switches."""
        try:
            return {"power_w": await submeters.test(body)}
        except ValueError as err:
            raise HTTPException(400, str(err)) from None

    @app.post("/api/notify/test")
    async def notify_test():
        if not runtime.config.notify.ntfy_url:
            raise HTTPException(400, "Bitte zuerst eine ntfy-Adresse eintragen.")
        if not await notifier.push_ntfy("OpenAmpere", "Test: Benachrichtigungen funktionieren.", "tada"):
            raise HTTPException(502, notifier.last_error or "Senden fehlgeschlagen")
        return {"ok": True}

    @app.post("/api/notify/mail/test")
    async def notify_mail_test():
        """Sends a test e-mail with the saved settings at once (#594); the error as a text for the owner."""
        try:
            await notifier.send_mail("Test-E-Mail", "Test: Benachrichtigungen per E-Mail funktionieren. Ab jetzt "
                                     "bekommst du die Nachrichten von OpenAmpere auch auf diesem Weg.", time.time())
        except MailError as err:
            raise HTTPException(502, str(err)) from None
        return {"ok": True}

    @app.get("/api/notify/status")
    def notify_status(request: Request):
        """Whether e-mails wait to be sent and why the last one failed, in the language of the app."""
        status = notifier.mail_status()
        return {"mail": {**status, "error": i18n.translate(status["error"] or "", request.headers.get(i18n.HEADER))
                         or None}}

    @app.get("/api/diagnostics")
    def get_diagnostics():
        return {"running": diagnostics.running, "report": diagnostics.last,
                "markdown": report_markdown(diagnostics.last) if diagnostics.last else None}

    @app.post("/api/diagnostics")
    async def run_diagnostics(connection_test: bool = False, include_serial: bool = False):
        try:
            report = await diagnostics.run(connection_test=connection_test, include_serial=include_serial)
        except RuntimeError as err:
            raise HTTPException(409, str(err)) from None
        return {"running": False, "report": report, "markdown": report_markdown(report)}

    # ---- reading any device (#324) -------------------------------------------
    # POST only: every request needs the login (or an admin of Home Assistant), none goes through the API for apps

    @app.post("/api/diagnostics/read")
    async def probe_read(request: ProbeReadRequest):
        try:
            result = await diagnostics.probe.read(request.host, request.port, request.unit, request.function,
                                                  request.start, request.count)
        except probe.ProbeError as err:
            raise HTTPException(400, err.message) from None
        return {"read": probe.read_view(result)}

    @app.post("/api/diagnostics/identify")
    async def probe_identify(request: ProbeHostRequest):
        try:
            return await diagnostics.probe.identify(request.host)
        except probe.ProbeError as err:
            raise HTTPException(400, err.message) from None

    @app.post("/api/diagnostics/search")
    async def probe_search():
        try:
            return await diagnostics.probe.search()
        except probe.ProbeError as err:
            raise HTTPException(409, err.message) from None
        except OSError as err:  # no network for multicast
            log.warning("mDNS search failed: %s", err)
            return {"available": False, "devices": []}

    # ---- wallbox without evcc (#318), so far only a read-only check (#325) -------

    @app.get("/api/wallbox/models")
    def wallbox_models():
        return {"models": [{"key": w.key, "label": w.label, "sold_by": list(w.sold_by)} for w in WALLBOXES.values()]}

    @app.post("/api/wallbox/check")
    async def wallbox_check(request: WallboxCheckRequest):
        try:
            return await diagnostics.wallbox.run(request.model, request.host, request.port, request.unit,
                                                 request.app_mode, request.wired)
        except probe.ProbeError as err:
            raise HTTPException(400, err.message) from None

    # ---- wallboxes OpenAmpere reads and controls itself (dé over Tuya; FoxESS read only, #439) ------

    @app.get("/api/wallboxes")
    def get_wallboxes(request: Request):
        return wallboxes.view(hide_device_id=not logged_in(request))

    @app.put("/api/wallboxes")
    async def put_wallboxes(body: dict = Body(...)):
        try:
            wallboxes.save(body.get("wallboxes"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        wallboxes.refresh()
        return wallboxes.view()

    @app.post("/api/wallboxes/{wallbox_id}/mode")
    async def wallbox_mode(wallbox_id: str, request: Request, body: dict = Body(...)):
        try:
            wallboxes.set_mode(wallbox_id, str(body.get("mode")), source=actor(request), current_a=body.get("current_a"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        await surplus.tick()
        return wallboxes.view()

    @app.post("/api/wallboxes/{wallbox_id}/work-mode")
    async def wallbox_work_mode(wallbox_id: str, request: Request, body: dict = Body(...)):
        """The work mode of a FoxESS charger, e.g. to unlock it (#464): a stored setting, written once."""
        try:
            result = await wallboxes.set_work_mode(wallbox_id, str(body.get("mode")), source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return {**result, **wallboxes.view()}

    @app.post("/api/wallboxes/{wallbox_id}/limit")
    async def wallbox_limit(wallbox_id: str, request: Request, body: dict = Body(...)):
        """The stored current limit of a Weidmüller wallbox (#671), written once on request."""
        try:
            result = await wallboxes.set_user_limit(wallbox_id, body.get("current_a"), source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return {**result, **wallboxes.view()}

    @app.post("/api/wallboxes/{wallbox_id}/phases")
    async def wallbox_phases(wallbox_id: str, request: Request, body: dict = Body(...)):
        """The stored phase setting of a Weidmüller wallbox (#671), written once on request."""
        try:
            result = await wallboxes.set_phases(wallbox_id, body.get("phases"), source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return {**result, **wallboxes.view()}

    @app.post("/api/wallboxes/{wallbox_id}/restart")
    async def wallbox_restart(wallbox_id: str, request: Request):
        """Restarts a Weidmüller wallbox on request (#671), not while it charges."""
        try:
            result = await wallboxes.restart(wallbox_id, source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return {**result, **wallboxes.view()}

    @app.post("/api/wallboxes/{wallbox_id}/control")
    async def wallbox_control(wallbox_id: str, request: Request, body: dict = Body(...)):
        """Real control of a FoxESS charger switched on or off by its owner, after the question in the app (#465)."""
        try:
            await wallboxes.set_control(wallbox_id, body.get("on") is True, source=actor(request))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        await surplus.tick()
        return wallboxes.view()

    @app.post("/api/wallboxes/test")
    async def wallbox_test(request: WallboxTestRequest):
        """Reads a wallbox once with the address and key from the form (a stored key if none is given); a Modbus
        wallbox with its port and unit id, only read (#439); a go-e Charger with a GET for its status (#597)."""
        if WALLBOX_MODELS[request.model].protocol in ("modbus", "http"):
            try:
                reading = await wallboxes.test(request.model, request.host, request.port, request.unit)
            except WallboxUnreachable as err:
                raise HTTPException(400, err.message) from None
            return {"reading": {k: v for k, v in asdict(reading).items() if k != "lifetime_kwh"}}
        stored = next((wb for wb in wallboxes.wallboxes if wb.id == request.id), None)
        key = request.local_key or (stored.local_key if stored else "")
        try:
            if not in_home_network(request.host):
                raise TuyaError("Bitte die IP-Adresse der Wallbox im Heimnetz angeben.")
            dps = await TuyaDevice(request.host.strip(), key).status()
        except TuyaError as err:
            raise HTTPException(400, err.message) from None
        reading = WALLBOX_MODELS[request.model].interpret(dps)
        return {"reading": {k: v for k, v in asdict(reading).items() if k != "lifetime_kwh"}}

    @app.post("/api/wallboxes/search")
    async def wallbox_search(body: dict = Body(default={})):
        """Tuya wallboxes that announce themselves; with {"model": "goe"} go-e Chargers that answer their status
        request in the local networks (#597), also in the Home Assistant app (no multicast needed)."""
        if isinstance(body, dict) and body.get("model") == "goe":
            return {"available": True, "devices": await discovery.find_goe()}
        if ha_app.active():
            return {"available": False, "devices": []}
        try:
            return {"available": True, "devices": await tuya_search()}
        except OSError as err:  # no network for broadcasts
            log.warning("Tuya search failed: %s", err)
            return {"available": False, "devices": []}

    # ---- cars and their manufacturer's data (#401), read-only ----------------

    @app.get("/api/cars")
    def get_cars(request: Request):
        return cars.view(logged_in=logged_in(request))

    @app.put("/api/cars")
    def put_cars(body: dict = Body(...)):
        try:
            cars.save(body.get("cars"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return cars.view()

    @app.post("/api/cars/vehicles")
    async def car_vehicles(body: dict = Body(...)):
        """Logs in with the account from the form (a stored password if none is given) and lists its cars."""
        try:
            found = await cars.vehicles(str(body.get("source") or ""), str(body.get("brand") or ""),
                                        str(body.get("username") or "").strip(), str(body.get("password") or ""),
                                        str(body.get("id") or "") or None, str(body.get("login") or "") or None)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except SourceError as err:
            raise HTTPException(400, err.message) from None
        return {"vehicles": found}

    @app.post("/api/cars/login")
    async def car_login_start(body: dict = Body(...)):
        """A source whose login the owner confirms in a browser (BMW CarData, #595): the address and the code."""
        try:
            return await cars.start_login(str(body.get("source") or ""), str(body.get("brand") or ""),
                                          str(body.get("username") or "").strip())
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except SourceError as err:
            raise HTTPException(400, err.message) from None

    @app.post("/api/cars/login/{login}")
    async def car_login_finish(login: str):
        """Whether the owner confirmed it; the app asks again at the interval the start named."""
        try:
            return {"done": await cars.finish_login(login)}
        except ValueError as err:
            raise HTTPException(400, str(err)) from None

    @app.post("/api/cars/{car_id}/refresh")
    async def car_refresh(car_id: str):
        try:
            await cars.refresh(car_id)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return cars.view()

    @app.get("/api/cars/sessions")
    def car_sessions(limit: int = Query(50, ge=1, le=500)):
        return {"sessions": cars.sessions(limit)}

    # ---- listening to a wallbox over OCPP (#328), read-only ------------------

    @app.get("/api/wallbox/ocpp")
    def ocpp_view():
        return diagnostics.ocpp.view()

    @app.post("/api/wallbox/ocpp/start")
    def ocpp_start():
        return diagnostics.ocpp.start()

    @app.post("/api/wallbox/ocpp/stop")
    async def ocpp_stop():
        return await diagnostics.ocpp.stop()

    # the wallbox connects here (the charge point id is usually appended); the listener checks its own rules, the
    # login middleware does not cover WebSockets
    @app.websocket("/ocpp")
    async def ocpp_socket(ws: WebSocket):
        await diagnostics.ocpp.serve(ws, None)

    @app.websocket("/ocpp/{charge_point}")
    async def ocpp_socket_with_id(ws: WebSocket, charge_point: str):
        await diagnostics.ocpp.serve(ws, charge_point[:64])

    # ---- evcc (wallbox) -----------------------------------------------------

    @app.get("/api/evcc")
    async def get_evcc(request: Request, refresh: bool = False):
        if refresh and logged_in(request):  # without login the state of the background job (no extra requests)
            await evcc.refresh()
        return evcc.view()

    @app.post("/api/evcc/loadpoints/{lp_id}")
    async def evcc_command(lp_id: int, body: dict = Body(...)):
        try:
            return await evcc.command(lp_id, str(body.get("action")), body.get("value"))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        except EvccError as err:
            raise HTTPException(502, err.message) from None

    @app.get("/api/evcc/sessions")
    async def evcc_sessions(limit: int = Query(50, ge=1, le=500)):
        try:
            return {"sessions": await evcc.sessions(limit)}
        except EvccError as err:
            raise HTTPException(502, err.message) from None

    @app.get("/api/evcc/site")
    def evcc_site():
        """Site meters for evcc ("custom" meters with source http): one inverter connection is enough.
        Signs as in evcc: grid + = import, battery + = discharging."""
        snap = collector.latest
        if snap is None or collector.stale:
            raise HTTPException(503, "Keine aktuellen Messwerte vom Wechselrichter")
        return {"grid_power": snap.grid_power, "pv_power": snap.pv_power, "battery_power": snap.battery_power,
                "battery_soc": snap.battery_soc, "grid_import_kwh": (snap.totals.grid_import or 0) / 1000 or None,
                "grid_export_kwh": (snap.totals.grid_export or 0) / 1000 or None,
                # with the energy of a second PV inverter OpenAmpere integrated (#419); it stays when that is switched
                # off, so the counter never goes back
                "pv_kwh": ((snap.totals.pv or 0) + storage.external_total()) / 1000 or None, "timestamp": snap.timestamp}

    @app.get("/api/prices")
    def get_prices(date: str | None = None):
        """Import price per quarter hour of a day (ct/kWh gross) for the tariff valid that day."""
        start, end = bounds("day", date)
        day = datetime.datetime.fromtimestamp(start, runtime.tz).date().isoformat()
        tariff = runtime.tariffs.at(day)
        exchange = storage.prices(start, end)
        prices = runtime.tariffs.quarter_prices(start, end, runtime.tz) if tariff.kind != "fixed" else {}
        entries = [{"ts": ts, "ct": round(ct, 2), "exchange_eur_mwh": exchange.get(ts)} for ts, ct in prices.items()]
        dynamic = tariff.kind == "dynamic"
        next_day = datetime.datetime.fromtimestamp(end, runtime.tz).date().isoformat()
        return {"kind": tariff.kind, "feed_in_ct": tariff.feed_in_ct, "fixed_ct": tariff.price_ct if tariff.kind == "fixed" else None,
                "entries": entries,
                # exchange prices of the next day are published in the early afternoon (#654)
                # (null when that day's tariff is not dynamic: there is no chart to switch to and none to wait for)
                "next_day": (bool(storage.prices(end, end + 86400))
                             if dynamic and runtime.tariffs.at(next_day).kind == "dynamic" else None),
                "fetch": runtime.tariffs.fetch_status(tariff.area) if dynamic else None}

    @app.get("/api/export/csv")
    def export_csv(start: str = Query(..., alias="from", pattern=r"^\d{4}-\d{2}-\d{2}$"),
                   end: str = Query(..., alias="to", pattern=r"^\d{4}-\d{2}-\d{2}$"),
                   resolution: str = Query("day", pattern="^(15m|60m|day|month)$")):
        """Energy per period as CSV for Excel & Co. (semicolon, decimal comma, local time)."""
        tz = runtime.tz
        try:
            first = datetime.date.fromisoformat(start)
            last = datetime.date.fromisoformat(end)
        except ValueError:
            raise HTTPException(400, "Ungültiges Datum") from None
        if last < first:
            raise HTTPException(400, "Das Enddatum liegt vor dem Startdatum")
        try:
            t0 = to_ts(first, tz)
            t1 = to_ts(last + datetime.timedelta(days=1), tz)
        except OverflowError:  # a date at the end of the calendar (#223)
            raise HTTPException(400, "Ungültiges Datum") from None
        buckets: dict[float, dict] = {}
        for row in storage.energy(t0, t1):
            key = bucket_start(row["ts"], resolution, tz)
            bucket = buckets.setdefault(key, {**dict.fromkeys(FLOWS, 0.0), EXTERNAL: None, "soc": None, "sources": set()})
            for f in FLOWS:
                bucket[f] += row[f] or 0
            bucket[EXTERNAL] = add_part(bucket[EXTERNAL], row[EXTERNAL])
            bucket["soc"] = row["soc"] if row["soc"] is not None else bucket["soc"]
            bucket["sources"].add(row["source"] or "local")
        fmt = {"15m": "%d.%m.%Y %H:%M", "60m": "%d.%m.%Y %H:%M", "day": "%d.%m.%Y", "month": "%m.%Y"}[resolution]
        num = lambda v: "" if v is None else f"{v:.3f}".replace(".", ",")  # noqa: E731
        # the second PV inverter (#419) gets a column at the end, only when there is one: other columns stay in place
        external = any(b[EXTERNAL] is not None for b in buckets.values())
        lines = ["Zeit;Erzeugung (kWh);Verbrauch (kWh);Netzbezug (kWh);Einspeisung (kWh);"
                 "Speicher geladen (kWh);Speicher entladen (kWh);Ladestand (%);Quelle"
                 + (";davon zweiter Wechselrichter (kWh)" if external else "")]
        for key in sorted(buckets):
            b = buckets[key]
            when = datetime.datetime.fromtimestamp(key, tz).strftime(fmt)
            source = "+".join(sorted({"local": "OpenAmpere", "cloud": "Cloud-Import"}.get(x, x) for x in b["sources"]))
            lines.append(";".join([when, *(num(b[f] / 1000) for f in FLOWS),
                                   "" if b["soc"] is None else f"{b['soc']:.0f}", source,
                                   *([num(None if b[EXTERNAL] is None else b[EXTERNAL] / 1000)] if external else [])]))
        body = "\ufeff" + "\r\n".join(lines) + "\r\n"  # BOM: Excel detects UTF-8 (umlauts)
        name = f"openampere-{start}-bis-{end}-{resolution}.csv"
        return Response(body, media_type="text/csv; charset=utf-8",
                         headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/energy/timeline")
    def energy_timeline(period: str = "day", date: str | None = None,
                        resolution: str = Query("15m", pattern="^(15m|60m|day|month|year)$")):
        start, end = bucket_bounds(period, date, resolution)
        buckets: dict[float, dict] = {}
        if resolution == "year":  # summed by the database: years of quarter hours would fill a small device's memory
            rows = [{"ts": a, **storage.energy_sum(a, b), "soc": None} for a, b in year_ranges(start, end, runtime.tz)]
            rows = [row for row in rows if row["quarters"]]
        else:
            rows = storage.energy(start, end)
        running = storage.running_quarter(collector.latest)
        if running and start <= running["ts"] < end:
            rows.append(running)  # show the running quarter hour too
        for row in rows:
            key = bucket_start(row["ts"], resolution, runtime.tz)
            bucket = buckets.setdefault(key, {"ts": key, **dict.fromkeys(FLOWS, 0.0), EXTERNAL: None, "soc": None})
            for f in FLOWS:
                bucket[f] += row[f] or 0
            bucket[EXTERNAL] = add_part(bucket[EXTERNAL], row.get(EXTERNAL))
            bucket["soc"] = row["soc"] if row["soc"] is not None else bucket["soc"]
        return {"period": period, "resolution": resolution, "from": start, "to": end,
                "entries": list(buckets.values())}

    @app.get("/api/power/timeline")
    def power_timeline(date: str | None = None, step: int = Query(60, ge=10, le=3600)):
        start, end = bounds("day", date)
        buckets: dict[float, list[dict]] = {}
        for row in storage.samples(start, end):
            buckets.setdefault(row["ts"] // step * step, []).append(row)
        entries = []
        for ts, rows in buckets.items():
            entry = {"ts": ts}
            for key in ("pv", "house", "grid", "battery", "soc", EXTERNAL):
                values = [r[key] for r in rows if r[key] is not None]
                entry[key] = sum(values) / len(values) if values else None
            entries.append(entry)
        # a quarter hour without local readings, e.g. a day imported from the cloud (#468) or older than the readings
        # are kept: the average power of the quarter hour from its energy (Wh × 4 = W, #600) and its state of charge,
        # with the signs of the live values; "quarter" tells the app that this point is such an average. A gap in
        # OpenAmpere's own readings (e.g. the tablet was off) has its counters spread evenly over its quarter hours; a flat
        # line there would be made up, so it stays a gap: after the oldest reading still kept every own quarter hour
        # without readings is such a gap; before it (pruned) the spread shows as neighbours with exactly the same energy
        # of which at least one has no state of charge (only the last quarter of a spread gets one, every quarter hour
        # with readings has one), looked up across midnight as well
        read = {row["ts"] // 900 * 900 for rows in buckets.values() for row in rows}
        kept_since = storage.first_sample_ts()
        rows = storage.energy(start - 900, end + 900)
        own = {row["ts"]: (tuple(row.get(f) for f in (*FLOWS, EXTERNAL)), row.get("soc"))
               for row in rows if row.get("source") == "local"}

        def spread(ts: int) -> bool:
            values, soc = own[ts]
            return any(n is not None and n[0] == values and (soc is None or n[1] is None)
                       for n in (own.get(ts - 900), own.get(ts + 900)))

        for row in rows:
            ts = row["ts"]
            if not start <= ts < end or ts // 900 * 900 in read:
                continue
            if ts in own and ((kept_since is not None and ts + 900 > kept_since) or spread(ts)):
                continue
            entry = {"ts": row["ts"], "pv": _quarter_power(row, "pv"), "house": _quarter_power(row, "load"),
                     "grid": _quarter_power(row, "grid_import", "grid_export"),
                     "battery": _quarter_power(row, "battery_discharge", "battery_charge"),
                     "soc": row.get("soc"), EXTERNAL: _quarter_power(row, EXTERNAL), "quarter": True}
            if any(entry[k] is not None for k in ("pv", "house", "grid", "battery", "soc")):
                entries.append(entry)
        entries.sort(key=lambda e: e["ts"])
        return {"from": start, "to": end, "step": step, "entries": entries}

    @app.get("/api/pv/inputs")
    def pv_inputs_timeline(period: str = "day", date: str | None = None, mode: str = Query("energy", pattern="^(energy|power)$"),
                           resolution: str = Query("60m", pattern="^(15m|60m|day|month|year)$")):
        """Per PV input (module array): energy per bucket, or for a day also the power curve."""
        if mode == "power" and period != "day":  # the curve reads every raw reading: one day only, like the other curves
            raise HTTPException(400, "Den Verlauf der Leistung gibt es nur für einen Tag.")
        start, end = bucket_bounds(period, date, resolution)
        names = runtime.config.pv.input_names
        if mode == "power":
            step = 300
            buckets: dict[float, list[dict]] = {}
            for row in storage.samples(start, end):
                buckets.setdefault(row["ts"] // step * step, []).append(row)
            entries = []
            for ts, rows in sorted(buckets.items()):
                values = []
                for i in range(1, MAX_PV_INPUTS + 1):
                    column = [r.get(f"pv{i}") for r in rows if r.get(f"pv{i}") is not None]
                    values.append(sum(column) / len(column) if column else None)
                entries.append({"ts": ts, "values": values})
            count = max((i + 1 for e in entries for i, v in enumerate(e["values"]) if v is not None), default=0)
            entries = [{"ts": e["ts"], "values": e["values"][:count]} for e in entries]
        else:
            totals: dict[float, dict[int, float]] = {}
            rows = (storage.pv_input_energy_sums(year_ranges(start, end, runtime.tz)) if resolution == "year"
                    else storage.pv_input_energy(start, end))
            for row in rows:
                key = bucket_start(row["ts"], resolution, runtime.tz)
                totals.setdefault(key, {})
                totals[key][row["input"]] = totals[key].get(row["input"], 0.0) + row["wh"]
            count = max((i for t in totals.values() for i in t), default=0)
            entries = [{"ts": ts, "values": [t.get(i, 0.0) for i in range(1, count + 1)]} for ts, t in sorted(totals.items())]
        labels = [names[i] if i < len(names) and names[i] else f"Modulfeld {i + 1}" for i in range(count)]
        sums = [sum(e["values"][i] or 0 for e in entries) for i in range(count)] if mode == "energy" else None
        # inputs hidden in the settings (e.g. an unused MPPT) are left out; their readings are kept (#38)
        hidden = {str(h) for h in runtime.config.pv.hidden_inputs}
        # an input without any yield in the whole period is not connected (#58): leave it out as well
        produced = [max((e["values"][i] or 0 for e in entries), default=0) > (1 if mode == "energy" else 5)
                    for i in range(count)]
        keep = [i for i in range(count) if str(i + 1) not in hidden and (produced[i] or not any(produced))]
        return {"mode": mode, "inputs": [i + 1 for i in keep], "labels": [labels[i] for i in keep],
                "entries": [{"ts": e["ts"], "values": [e["values"][i] for i in keep]} for e in entries],
                "totals_wh": [sums[i] for i in keep] if sums is not None else None}

    @app.get("/api/temperatures/timeline")
    def temperatures_timeline(date: str | None = None, step: int = Query(300, ge=60, le=3600)):
        start, end = bounds("day", date)
        buckets: dict[float, list[dict]] = {}
        for row in storage.samples(start, end):
            buckets.setdefault(row["ts"] // step * step, []).append(row)
        entries = []
        for ts, rows in sorted(buckets.items()):
            entry = {"ts": ts}
            for key, column in (("inverter", "t_inverter"), ("battery", "t_battery"), ("cell_max", "t_cell_max"),
                                ("cell_min", "t_cell_min")):
                values = [r[column] for r in rows if r.get(column) is not None]
                entry[key] = sum(values) / len(values) if values else None
            entries.append(entry)
        return {"entries": entries}

    # the history for other apps (#588): the same functions, so both answer alike
    external.register_history(app, summary=energy_summary, energy=energy_timeline, power=power_timeline,
                              pv_inputs=pv_inputs_timeline, temperatures=temperatures_timeline)

    # ---- compatibility with the former cloud customer API (read-only subset)

    @app.get("/api/v1/customer/installation")
    def cloud_installations():
        return [{"uuid": installation_id}]

    @app.get("/api/v1/installation/{installation}/now/all/power")
    def cloud_now(installation: str):
        if installation != installation_id:
            raise HTTPException(404, "installation not found")
        s = collector.latest
        if not s:
            raise HTTPException(503, "Noch keine Messwerte")
        def neg(v):
            return -v if v is not None else None

        return {"pvPower": s.pv_power, "housePower": neg(s.house_power), "gridPower": s.grid_power,
                "batteryPower": s.battery_power, "batterySoc": s.battery_soc}

    # ---- web app ---------------------------------------------------------

    if (WEB_DIST / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.middleware("http")
        async def cache_headers(request, call_next):
            response = await call_next(request)
            if request.url.path.startswith("/assets/"):
                # file names contain a content hash: a new version always gets new names
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif not request.url.path.startswith("/api/"):
                # index.html, manifest, icons: always revalidate so updates show up immediately
                # (browsers and iOS home-screen apps otherwise keep showing an old version)
                response.headers["Cache-Control"] = "no-cache"
            return response

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404)  # an unknown endpoint, not a page of the app (#358)
            # normalized first, then only files inside the web app's folder (no "../" out of it)
            root = os.path.realpath(WEB_DIST)
            try:
                file = os.path.realpath(os.path.join(root, path))
            except ValueError:  # e.g. a NUL byte in the address: no file has such a name (#358)
                file = ""
            if path and file.startswith(root + os.sep) and os.path.isfile(file):
                return FileResponse(file)
            return FileResponse(WEB_DIST / "index.html")

    return app


def _web_build() -> str | None:
    """Fingerprint of the installed web app; the browser shows "new version" when it changes."""
    index = WEB_DIST / "index.html"
    if not index.is_file():
        return None
    return hashlib.sha256(index.read_bytes()).hexdigest()[:12]


WEB_BUILD = _web_build()


def storage_installation_id(storage: Storage) -> str:
    """Random, stable id for the cloud-compatible API (unrelated to any cloud id)."""
    value = storage.get_meta("installation_id")
    if not value:
        value = str(uuid.uuid4())
        storage.set_meta("installation_id", value)
    return value
