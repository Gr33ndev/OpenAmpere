# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Cars of the Volkswagen group (Volkswagen, Audi, Skoda, Seat, CUPRA) through the EU Data Act portal (#401).

Since June 2026 the apps' own interfaces refuse every client but the manufacturer's apps. Under the EU Data Act the
group offers owners their car's data on eu-data-act.vwgroup-datahub.com. It is not a live interface: once the
owner has given consent in a browser, linked the car and started a continuous data request, the portal stores a
dataset about every 15 minutes, a zip archive with one JSON document of data points. Reading the car means
downloading the datasets that are new and taking the values out.

The login is the web login of the brand's account (a form, then the portal's session cookies), there is no token
that lasts, so the password is kept (encrypted). The portal starts the login itself and names the address at the
identity service: since version 2.0.0 (December 2026) it refuses a login it did not start (#768). The flow and the
names of the data points follow evcc's vehicle/vw/eudataact (MIT, itself based on ioBroker.vw-connect, MIT; see NOTICE), no code taken over.

What is known about the portal (evcc, #401):
  - while the car sleeps the portal stores "…_no_content_found.zip" placeholders
  - the list answers 404 until the first dataset was delivered, the data request 404 until the owner started one
  - the time stamps of single data points are not reliable; the time of the dataset counts
  - VW interjects a marketing consent page after the login now and then; the one of the older login can be skipped
    without consenting, the newer one the owner answers in a browser
"""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request

from ..gridmeter.netze_bw import USER_AGENT
from ..outbound import fetch_within
from .base import CarData, Delivery, Source, SourceAuthError, SourceError, SourceSetupError

log = logging.getLogger(__name__)

PORTAL_URL = "https://eu-data-act.vwgroup-datahub.com"
# the identity service: which of its hosts and which login form a brand gets is up to the portal
IDENTITY_URLS = ("https://identity.vwgroup.io", "https://group.identity.vwgroup.io")
BRANDS = {  # the name of the brand in the app and at the portal
    "volkswagen": ("Volkswagen", "VOLKSWAGEN_PASSENGER_CARS"),
    "audi": ("Audi", "AUDI"),
    "skoda": ("Škoda", "SKODA"),
    "seat": ("SEAT", "SEAT"),
    "cupra": ("CUPRA", "CUPRA"),
}
BACKFILL = 8  # datasets read when OpenAmpere looks for the first time: the last two hours
MAX_PER_LOOK = 96  # after a long pause only the last day is caught up, to go easy on the portal
MAX_PAGE_BYTES = 2 * 1024 ** 2
MAX_DATASET_BYTES = 10 * 1024 ** 2  # a dataset is a few kB packed
MAX_DOCUMENT_BYTES = 20 * 1024 ** 2  # unpacked: a zip bomb is cut here
DEADLINE_S = 60

# data points: the first one present wins (evcc's order)
SOC = ("battery_level_HV.value", "state_of_charge", "hv_soc",
       "506cb83e-f99f-3af3-bbeb-0429b69a78d9",  # ID.3: battery state report
       "0a18a053-b4b0-3db1-be44-a6c5dba629b1")  # Enyaq
RANGE = ("cruising_range_secondary_engine", "cruising_range_primary_engine", "cruising_range_combined",
         "0ca40e18-0564-3eda-bcc0-7aee9ef44f04")  # ID.3
ODOMETER = ("mileage", "mileage.value")
PLUG = ("plug_state", "charging_plug1_connectionstate")
CHARGE_STATE = ("charging_state", "charging_state_report.current_charge_state")
SCENARIO = "charging_state_report.charging_scenario"
TARGET_SOC = "settings.target_soc"
CARE_MODE, CARE_MODE_ON, CARE_TARGET = ("setting.bcam_activation", "BCAM_ACTIVATION_ACTIVATED",
                                        "battery_care_mode.charge_bcam_threshold")
CHARGING_STATES = ("charging", "conservationcharging", "charge_state_conservation_charging")



class _Form(HTMLParser):
    """A form of the identity page: its action and fields. Without an id: the fields of the whole page."""

    def __init__(self, html: str, form_id: str | None = None) -> None:
        super().__init__()
        self.form_id = form_id
        self.action: str | None = None
        self.fields: dict[str, str] = {}
        self._inside = form_id is None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and self.form_id and attrs.get("id") == self.form_id and self.action is None:
            self._inside, self.action = True, attrs.get("action") or ""
        elif tag == "input" and self._inside and attrs.get("name"):
            self.fields.setdefault(attrs["name"], attrs.get("value") or "")

    def handle_endtag(self, tag):
        if tag == "form" and self.form_id:
            self._inside = False


def credentials_page(html: str) -> dict:
    """The script object window._IDK of the password page, written like JavaScript (single quotes, keys without
    quotes, a comma before the closing brace)."""
    match = re.search(r"window\._IDK\s*=\s*(.*?)[;<]", html, re.S)
    if not match:
        raise SourceError("Die Anmeldeseite hat sich geändert. Bitte ein Issue öffnen.")
    text = match.group(1).replace("'", '"')
    text = re.sub(r"(?<=[{,\s])(\w+)\s*:", r'"\1":', text)
    text = re.sub(r",\s*}", "}", text)
    try:
        page = json.loads(text)
    except ValueError:
        raise SourceError("Die Anmeldeseite hat sich geändert. Bitte ein Issue öffnen.") from None
    return page if isinstance(page, dict) else {}


def _origin(url: str) -> str:
    """Scheme and host of an address, with port and user info if it has them: only an exact match counts."""
    target = urlparse(url)
    return f"{target.scheme}://{target.netloc.lower()}"


class _Redirects(HTTPRedirectHandler):
    """Follows the redirects of the login only between the identity service and the portal. With `landing` (after the
    password) it stops before the portal's page and the marketing consent page: they are not needed, the session
    cookie is already set, and consent is never given."""

    max_redirections = 20  # the login alone takes about eight

    def __init__(self, client: VwEuDataAct, landing: bool) -> None:
        self.client, self.landing = client, landing
        self.stopped: str | None = None

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001 - urllib's signature
        target = urlparse(newurl)
        if self.landing and (_origin(newurl) == self.client.portal_url and target.path.endswith(".html")
                             or self.client.marketing_page(newurl)):
            self.stopped = newurl
            return None  # urllib raises an HTTPError with the redirect, the address is kept here
        if _origin(newurl) not in (self.client.portal_url, *self.client.identity_urls):
            log.info("EU Data Act login: redirect to an unexpected host refused (%s)", target.hostname)
            raise SourceError("Die Anmeldung leitet an eine unerwartete Adresse weiter. Bitte ein Issue öffnen.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _number(value) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _time(value) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


def _name_time(name: str) -> float | None:
    """The delivery time at the start of a dataset's name, e.g. 20260531100000_…zip (UTC)."""
    match = re.match(r"(\d{14})", name)
    if not match:
        return None
    return datetime.strptime(match.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp()


def points(document: dict) -> dict[str, str]:
    """The values of a dataset by GUID and by name; of several points with the same one the newest wins."""
    newest: dict[str, tuple[float, str]] = {}
    for point in document.get("Data") or [] if isinstance(document, dict) else []:
        if not isinstance(point, dict) or point.get("value") in (None, ""):
            continue
        ts = _time(point.get("timestampUtc")) or 0.0
        for name in (point.get("key"), point.get("dataFieldName")):
            if isinstance(name, str) and name and (name not in newest or newest[name][0] <= ts):
                newest[name] = (ts, str(point["value"]))
    return {name: value for name, (_, value) in newest.items()}


def interpret(values: dict[str, str], ts: float) -> CarData:
    """The values OpenAmpere uses from the data points of one dataset."""
    first = lambda names: next((values[n] for n in names if n in values), None)  # noqa: E731
    data = CarData(ts=ts, soc=_number(first(SOC)), range_km=_number(first(RANGE)), odometer_km=_number(first(ODOMETER)))
    if data.soc is not None and not 0 <= data.soc <= 100:
        data.soc = None
    plug = first(PLUG)
    if plug is not None:
        data.plugged = plug.strip().lower() == "connected"
    state = first(CHARGE_STATE)
    if state is not None:
        upper = state.strip().upper()
        data.charging = "CHARGING_HV" in upper or upper.lower() in CHARGING_STATES
    scenario = values.get(SCENARIO, "").strip().upper()
    if scenario.endswith("_ACTIVE"):
        data.charging = data.plugged = True
    elif scenario.endswith("_FINISHED"):
        data.plugged = True
        data.charging = False if data.charging is None else data.charging
    if data.charging:
        data.plugged = True
    target = values.get(TARGET_SOC)
    if target is None and values.get(CARE_MODE) == CARE_MODE_ON:
        target = values.get(CARE_TARGET)  # only the target while the battery care mode is on (evcc #32520)
    data.target_soc = _number(target)
    return data


def read_dataset(archive: bytes) -> dict[str, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as packed:
            inner = next((i for i in packed.infolist() if i.filename.lower().endswith(".json")), None)
            if inner is None:
                raise SourceError("Ein Datensatz des Portals enthält keine Daten.")
            with packed.open(inner) as file:
                raw = file.read(MAX_DOCUMENT_BYTES + 1)
    except (zipfile.BadZipFile, OSError, RuntimeError):  # RuntimeError: an encrypted entry
        raise SourceError("Ein Datensatz des Portals ließ sich nicht lesen.") from None
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise SourceError("Ein Datensatz des Portals ist unerwartet groß.")
    try:
        return points(json.loads(raw))
    except ValueError:
        raise SourceError("Ein Datensatz des Portals ließ sich nicht lesen.") from None


class VwEuDataAct(Source):
    key = "vw_euda"
    label = "EU-Data-Act-Portal (Volkswagen-Konzern)"

    def __init__(self, brand: str, username: str, password: str, portal_url: str = PORTAL_URL,
                 identity_urls: tuple[str, ...] = IDENTITY_URLS, timeout: float = 30) -> None:
        super().__init__(brand, username, password)
        if brand not in BRANDS:
            raise SourceAuthError("Diese Marke kennt OpenAmpere noch nicht.")
        self.portal_url, self.identity_urls, self.timeout = portal_url, identity_urls, timeout
        self.cookies = CookieJar()
        self.logged_in = False
        self._requests: dict[str, str] = {}  # VIN -> identifier of its data request

    @classmethod
    def info(cls) -> dict:
        return {"key": cls.key, "label": cls.label, "login": cls.login_kind,
                "brands": [{"key": key, "label": label} for key, (label, _) in BRANDS.items()]}

    # ---- addresses -------------------------------------------------------------

    def marketing_page(self, url: str) -> bool:
        return _origin(url) in self.identity_urls and "/consent/marketing/" in urlparse(url).path

    def identity_address(self, url: str) -> str:
        """An address built from values of the login or the portal: only on the identity service, so e-mail and
        password go nowhere else (an action like "@other.example/x" would otherwise name another host)."""
        if _origin(url) not in self.identity_urls:
            log.info("EU Data Act login: the login names an unexpected address")
            raise SourceError("Die Anmeldung leitet an eine unerwartete Adresse weiter. Bitte ein Issue öffnen.")
        return url

    # ---- HTTP ----------------------------------------------------------------

    def _open(self, url: str, data: dict | None = None, headers: dict | None = None, *, follow: bool = False,
              landing: bool = False, limit: int = MAX_PAGE_BYTES) -> tuple[int, str, bytes]:
        """status, the address of the answer (after redirects; a stopped redirect: its target) and the body."""
        body = urlencode(data).encode() if data is not None else None
        request = Request(url, data=body, headers={"User-Agent": USER_AGENT, **(headers or {}),
                                                   **({"Content-Type": "application/x-www-form-urlencoded"}
                                                      if body is not None else {})})
        redirects = _Redirects(self, landing)
        try:
            status, final, _, answer = fetch_within(request, timeout=self.timeout, deadline=DEADLINE_S,
                                                    limit=limit + 1, redirect=follow,
                                                    handlers=(HTTPCookieProcessor(self.cookies),
                                                              *((redirects,) if follow else ())))
        except HTTPError as err:
            err.close()  # the text of an error answer is not needed
            if redirects.stopped:
                return err.code, redirects.stopped, b""
            location = err.headers.get("Location") if err.headers else None
            return err.code, location or err.geturl(), b""
        except (URLError, TimeoutError, OSError) as err:
            raise SourceError("Das EU-Data-Act-Portal ist gerade nicht erreichbar.") from err
        if len(answer) > limit:
            raise SourceError("Das EU-Data-Act-Portal hat eine unerwartet große Antwort geschickt.")
        return status, final, answer

    # ---- login ---------------------------------------------------------------

    def login(self) -> None:
        if not self.username or not self.password:
            raise SourceAuthError("Bitte E-Mail und Passwort des Kontos der Marke eintragen.")
        self.cookies = CookieJar()
        self.logged_in = False
        url, html = self._login_page()
        if _Form(html, "emailPasswordForm").action:
            status, final = self._password_in_two_steps(url, html)
        else:
            status, final = self._password_in_one_step(url, html)
        if self.marketing_page(final):  # skipped without consenting: straight to its callback
            callback = self.identity_address((parse_qs(urlparse(final).query).get("callback") or [""])[0])
            target = urlparse(callback)
            if target.path not in ("/oidc/v1/oauth/client/callback", "/oidc/v1/oauth/client/callback/success"):
                raise SourceError("Die Anmeldung leitet an eine unerwartete Adresse weiter. Bitte ein Issue öffnen.")
            status, final, _ = self._open(target._replace(query=urlencode(parse_qs(target.query), doseq=True)).geturl(),
                                          follow=True, landing=True)
        self._check_landing(status, final)
        self.logged_in = True
        log.info("logged in to the EU Data Act portal")

    def _login_page(self) -> tuple[str, str]:
        """The page of the identity service that asks for the login, with its address. The portal starts the login and
        ties it to its session; it hands the address over to a script on its page redirect.html."""
        query = urlencode({"brand": BRANDS[self.brand][1], "method": "login"})
        status, url, page = self._open(f"{self.portal_url}/services/redirect/authentication?{query}",
                                       headers={"Referer": f"{self.portal_url}/de/en/login.html"}, follow=True)
        authorize = parse_qs(urlparse(url).query).get("redirect") if _origin(url) == self.portal_url else None
        if status < 400 and authorize:
            status, url, page = self._open(self.identity_address(authorize[0]), follow=True)
        if status >= 400 or _origin(url) not in self.identity_urls:
            log.info("EU Data Act login: HTTP %s without the login page", status)
            if status == 429 or status >= 500:
                raise SourceError(f"Die Anmeldung ist gerade gestört (Fehler {status}).")
            raise SourceError("Die Anmeldeseite hat sich geändert. Bitte ein Issue öffnen.")
        return url, page.decode("utf-8", "replace")

    def _password_in_one_step(self, url: str, html: str) -> tuple[int, str]:
        """The newer login (Auth0): e-mail and password on one page. These three fields are enough: evcc sends the
        same ones and tested them with an Audi account (evcc-io/evcc#37280)."""
        state = _Form(html).fields.get("state")
        if not state:
            log.info("EU Data Act login: a login page without a known form")
            raise SourceError("Die Anmeldeseite hat sich geändert. Bitte ein Issue öffnen.")
        status, final, _ = self._open(self.identity_address(f"{_origin(url)}/u/login?{urlencode({'state': state})}"), {
            "state": state, "username": self.username, "password": self.password}, follow=True, landing=True)
        return status, final

    def _password_in_two_steps(self, url: str, html: str) -> tuple[int, str]:
        """The older login: the e-mail first, then a page with the values for the password step."""
        form = _Form(html, "emailPasswordForm")
        if not form.action.startswith("/") or form.action.startswith("//"):
            raise SourceError("Die Anmeldung leitet an eine unerwartete Adresse weiter. Bitte ein Issue öffnen.")
        identifier = self.identity_address(_origin(url) + form.action)
        status, _, page = self._open(identifier, {
            "_csrf": form.fields.get("_csrf", ""), "relayState": form.fields.get("relayState", ""),
            "hmac": form.fields.get("hmac", ""), "email": self.username}, follow=True)
        if status >= 400:
            log.info("EU Data Act login: e-mail step HTTP %s", status)
            raise SourceAuthError("Die Anmeldung wurde abgelehnt. Bitte die E-Mail-Adresse prüfen.")
        idk = credentials_page(page.decode("utf-8", "replace"))
        model = idk.get("templateModel") if isinstance(idk.get("templateModel"), dict) else {}
        if model.get("error"):
            log.info("EU Data Act login: the e-mail step reports an error")
            raise SourceAuthError("Die Anmeldung wurde abgelehnt. Bitte die E-Mail-Adresse prüfen.")
        if not model.get("identifierUrl") or not model.get("postAction"):
            raise SourceError("Die Anmeldeseite hat sich geändert. Bitte ein Issue öffnen.")
        address = identifier.replace(str(model["identifierUrl"]), str(model["postAction"]))
        status, final, _ = self._open(self.identity_address(address), {
            "_csrf": idk.get("csrf_token", ""), "relayState": model.get("relayState", ""),
            "hmac": model.get("hmac", ""), "email": self.username, "password": self.password},
            follow=True, landing=True)
        return status, final

    def _check_landing(self, status: int, final: str) -> None:
        """Whether the login ended on a page of the portal; otherwise the error says what is missing."""
        path, at_identity = urlparse(final).path, _origin(final) in self.identity_urls
        if status >= 400:
            log.info("EU Data Act login: password step HTTP %s", status)
            if at_identity and status in (400, 401, 403):
                raise SourceAuthError("Die Anmeldung wurde abgelehnt. Bitte E-Mail und Passwort prüfen.")
            raise SourceError(f"Die Anmeldung ist gerade gestört (Fehler {status}).")
        if at_identity and (path == "/u/login" or "signin-service" in path and "/consent" not in path):
            raise SourceAuthError("Die Anmeldung wurde abgelehnt. Bitte E-Mail und Passwort prüfen.")
        if at_identity and path.startswith("/v2/login/ui/"):  # country, terms, consent, marketing: the owner decides
            log.info("EU Data Act login: the identity service asks something first")
            raise SourceSetupError("Der Volkswagen-Konzern fragt nach der Anmeldung erst etwas ab, zum Beispiel "
                                   "Nutzungsbedingungen oder Werbung. Bitte einmal im Browser auf "
                                   "eu-data-act.vwgroup-datahub.com anmelden und die Fragen beantworten. Werbung kannst du "
                                   "dabei ablehnen.")
        if any(part in path for part in ("signin-service", "/consent", "/error", "/terms")):
            # the portal or the identity service asks for consent first
            raise SourceSetupError("Bitte einmal im Browser auf eu-data-act.vwgroup-datahub.com anmelden, "
                                   "zustimmen, das Auto verknüpfen und eine fortlaufende Datenanfrage (alle 15 Minuten) "
                                   "starten.")
        # the portal sends a login it refuses back to its login page
        if _origin(final) != self.portal_url or path.rsplit("/", 1)[-1] in ("login", "callbacklogin", "login.html"):
            log.info("EU Data Act login: ended on an unexpected page (%s%s)", urlparse(final).hostname,
                     path if _origin(final) == self.portal_url else "")
            raise SourceError("Die Anmeldung endete auf einer unerwarteten Seite. Bitte ein Issue öffnen.")

    # ---- data ----------------------------------------------------------------

    def _get(self, path: str, headers: dict | None = None, *, limit: int = MAX_PAGE_BYTES,
             retry: bool = True) -> tuple[int, bytes]:
        if not self.logged_in:
            self.login()
        status, _, body = self._open(self.portal_url + path, headers={"Accept": "application/json", **(headers or {})},
                                     limit=limit)
        if status in (301, 302, 303, 307, 308, 401, 403):  # the session ended: log in once more
            self.logged_in = False
            if retry:
                return self._get(path, headers, limit=limit, retry=False)
            log.info("EU Data Act portal: HTTP %s after a new login", status)
            raise SourceError(f"Das Portal gibt die Daten trotz Anmeldung nicht frei (Fehler {status}).")
        return status, body

    def _json(self, path: str, headers: dict | None = None):
        status, body = self._get(path, headers)
        if status == 404:
            return None
        if status >= 400:
            log.info("EU Data Act portal: HTTP %s", status)
            raise SourceError(f"Das EU-Data-Act-Portal meldet einen Fehler ({status}).")
        try:
            return json.loads(body)
        except ValueError:
            raise SourceError("Unerwartete Antwort vom EU-Data-Act-Portal.") from None

    def vehicles(self) -> list[dict]:
        answer = self._json("/proxy_api/consent/me/vehicles?viewPosition=FRONT_LEFT")
        if isinstance(answer, dict):
            answer = answer.get("vehicles")
        cars = []
        for item in answer if isinstance(answer, list) else []:
            if not isinstance(item, dict):
                continue
            vin = str(item.get("vin") or item.get("vehicleIdentificationNumber") or "").strip().upper()
            name = next((str(item[k]) for k in ("nickName", "vehicleNickname", "nickname", "modelName") if item.get(k)), "")
            if re.fullmatch(r"[A-Z0-9]{11,17}", vin):
                cars.append({"vin": vin, "name": name[:40]})
        if not cars:
            raise SourceSetupError("Im EU-Data-Act-Portal ist noch kein Auto verknüpft. Bitte dort im Browser das "
                                   "Auto verknüpfen und eine fortlaufende Datenanfrage (alle 15 Minuten) starten.")
        return cars

    def _request_id(self, vin: str) -> str:
        if vin not in self._requests:
            answer = self._json(f"/proxy_api/euda-apim/datarequest/vehicles/{quote(vin)}/metadata/partial")
            identifier = answer.get("Identifier") if isinstance(answer, dict) else None
            if not isinstance(identifier, str) or not re.fullmatch(r"[\w.-]{1,128}", identifier):
                raise SourceSetupError("Für dieses Auto läuft im EU-Data-Act-Portal keine Datenanfrage. Bitte dort im "
                                       "Browser eine fortlaufende Datenanfrage (alle 15 Minuten) starten.")
            self._requests[vin] = identifier
        return self._requests[vin]

    def fetch(self, vin: str, after: float) -> Delivery:
        identifier = self._request_id(vin)
        base = f"/proxy_api/euda-apim/datadelivery/vehicles/{quote(vin)}/{quote(identifier)}"
        listed = self._json(f"{base}/list", {"type": "partial"})  # 404 until the car delivered its first dataset
        if isinstance(listed, dict):
            listed = listed.get("files")
        files = []
        for item in listed if isinstance(listed, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            ts = _time(item.get("createdOn")) or _name_time(item["name"])
            if ts is not None:
                files.append((ts, item["name"]))
        files.sort()
        newest = files[-1][0] if files else None
        content = [(ts, name) for ts, name in files if not name.lower().endswith("_no_content_found.zip")]
        pending = [f for f in content if f[0] > after][-MAX_PER_LOOK:] if after else content[-BACKFILL:]
        data = []
        for ts, name in pending:
            status, archive = self._get(f"{base}/download", {"filename": name, "type": "partial", "Accept": "*/*"},
                                        limit=MAX_DATASET_BYTES)
            if status == 404:
                continue  # gone in the meantime
            if status >= 400:
                raise SourceError(f"Das EU-Data-Act-Portal meldet einen Fehler ({status}).")
            try:
                if len(archive) > MAX_DATASET_BYTES:
                    raise SourceError("Ein Datensatz des Portals ist unerwartet groß.")
                data.append(interpret(read_dataset(archive), ts))
            except SourceError as err:
                # one broken dataset must not hold up the ones after it: skipped, and passed as empty so the next
                # look starts after it
                log.info("EU Data Act portal: a dataset was skipped: %s", err.message)
                data.append(CarData(ts=ts))
        return Delivery(data=data, newest=newest)
