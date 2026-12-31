# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""Holds configuration, storage and collector; applies settings changes at runtime."""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

from . import eeg, logs, tls
from .collector import Collector
from .config import (AUDITED, EDITABLE, LABELS, PRIVATE, SECRET_TARGETS, SECRETS, Config, ExtraInverter, build_config,
                     get_value, read_yaml, validate)
from .drivers import registry
from .inverters import ExtraCollector
from .cloud_import import CloudImport
from .secretbox import SecretBox
from .storage import Storage
from .tariffs import Tariffs

log = logging.getLogger(__name__)

# the name and the battery's capacity only describe the inverter (#619)
RECONNECT_KEYS = {k for k in EDITABLE if k.startswith("inverter.")} - {"inverter.name", "inverter.capacity_kwh"}
# which device the owner set up, not how to read it; the register map too: the FoxESS legacy map tells no serial number
DEVICE_KEYS = ("inverter.host", "inverter.port", "inverter.unit", "inverter.driver", "inverter.register_map")


def make_driver(config: Config):
    inv = config.inverter
    if not inv.host:
        return None
    options = dict(timeout=inv.timeout, register_map=inv.register_map, read_function=inv.read_function)
    if inv.driver == "auto":
        driver = registry.AutoDriver(inv.host, inv.port, inv.unit, **options)
    elif inv.driver not in registry.DRIVERS:
        raise ValueError(f"unknown inverter driver {inv.driver!r}")
    else:
        driver = registry.create(inv.driver, inv.host, inv.port, inv.unit, token=inv.token,
                                 cert_sha256=inv.cert_sha256, **options)
    if hasattr(driver, "reclaim_slot"):  # Modbus drivers only (#644)
        driver.reclaim_slot = inv.reclaim_slot
    return driver


def make_extra_driver(entry: ExtraInverter):
    """The driver of a further inverter (#619)."""
    options = dict(timeout=entry.timeout, register_map=entry.register_map, read_function=entry.read_function)
    if entry.driver == "auto":
        return registry.AutoDriver(entry.host, entry.port, entry.unit, **options)
    return registry.create(entry.driver, entry.host, entry.port, entry.unit, **options)


def check_addresses(config: Config) -> None:
    """Every inverter at an address of its own (#619): two collectors on one device would read it twice and count its
    PV and battery twice."""
    if config.inverters and not config.inverter.host.strip():
        raise ValueError("Bitte zuerst den ersten Wechselrichter einrichten. Weitere Wechselrichter zählt OpenAmpere "
                         "zu seinen Werten dazu.")
    seen = {(config.inverter.host.strip().lower(), config.inverter.port, config.inverter.unit)}
    for entry in config.inverters:
        address = (entry.host.strip().lower(), entry.port, entry.unit)
        if address in seen:
            raise ValueError(f"Unter der Adresse {entry.host} (Port {entry.port}) ist schon ein Wechselrichter "
                             "eingebunden. Jeder Wechselrichter darf nur einmal eingetragen sein.")
        seen.add(address)


class Runtime:
    def __init__(self, file_values: dict, storage: Storage) -> None:
        self.file_values = file_values
        self.storage = storage
        self.secrets = SecretBox(Path(storage.path).resolve().parent / "secret.key")
        self._tls: tls.Certificate | None = None
        self.tls_error: str | None = None  # the HTTPS port could not be opened (#76)
        # set by the server: ends it, after which the process starts again (a restored backup is put in place then)
        self.restart_hook: Callable[[], None] | None = None
        # set by the server: releases what it started at further inverters about to be replaced (grid charging, #619);
        # called with the ids of the further inverters that stay
        self.before_extras_change: Callable[[set[str]], Awaitable[None]] | None = None
        self.restart_requested = False
        self.config, self.locked = build_config(file_values, self._load_settings())
        logs.apply_level(self.config.log.level)
        self.collector = Collector(make_driver(self.config), storage, self.config.inverter.poll_interval,
                                   self.config.storage.raw_retention_days,
                                   release_connection=self.config.inverter.connection_mode == "per_poll")
        self.collector.external_pv = self.config.pv.external
        self.collector.grid_from_power = self.config.grid.energy_from_power
        self.collector.rated_power = (self.config.grid.rated_power_reported_w, self.config.grid.rated_power_w)
        self.collector.main_name, self.collector.main_capacity = self.config.inverter.name, self.config.inverter.capacity_kwh
        self.collector.extras = self._make_extras(self.config)
        self.cloud_import = CloudImport(storage, lambda: (self.config.cloud.api_key, self.config.cloud.base_url))
        self.tariffs = Tariffs(storage, lambda: (self.config.tariff.electricity_price_ct, self.config.tariff.feed_in_ct),
                               self.eeg_rate)

    def _make_extras(self, config: Config) -> list[ExtraCollector]:
        """A collector per further inverter (#619); one whose driver cannot be made is left out and logged."""
        extras = []
        for entry in config.inverters:
            try:
                driver = make_extra_driver(entry)
            except ValueError as err:
                log.warning("further inverter %s left out: %s", entry.id, err)
                continue
            extras.append(ExtraCollector(entry, driver, self.storage, config.inverter.poll_interval,
                                         external_pv=config.pv.external))
        return extras

    def extra(self, inverter_id: str) -> ExtraCollector | None:
        return next((e for e in self.collector.extras if e.entry.id == inverter_id), None)

    @classmethod
    def from_files(cls, config_path: str | None = None) -> Runtime:
        file_values = read_yaml(config_path)
        bootstrap, _ = build_config(file_values)  # storage path may come from file or env only
        return cls(file_values, Storage(bootstrap.storage.path))

    def _load_settings(self) -> dict:
        """The saved settings with the secrets decrypted; secrets of older versions get encrypted now. Only settings
        the app may change: others (e.g. from a crafted backup restored by an older version) are ignored."""
        stored = self.storage.get_settings()
        ignored = sorted(set(stored) - set(EDITABLE))
        if ignored:
            log.warning("saved settings ignored, they cannot be changed in the app: %s", ", ".join(ignored))
            stored = {k: v for k, v in stored.items() if k in EDITABLE}
        plain = {k: self.secrets.decrypt(k, v) if k in SECRETS else v for k, v in stored.items()}
        if any(k in SECRETS and v and not SecretBox.is_encrypted(v) for k, v in stored.items()):
            self._save_settings(plain)
            log.info("stored secrets are encrypted now")
        return plain

    def outside_secrets(self) -> set[str]:
        """The secrets set in config.yaml or by an environment variable: the app cannot remove them."""
        config, _ = build_config(self.file_values)
        return {key for key in SECRET_TARGETS if get_value(config, key)}

    def _save_settings(self, plain: dict) -> None:
        self.storage.save_settings({k: self.secrets.encrypt(k, v) if k in SECRETS and isinstance(v, str) else v
                                    for k, v in plain.items()})

    def eeg_view(self) -> dict:
        """Feed-in compensation under the EEG for this plant (#71): the rate, or why it cannot be determined."""
        tariff, pv = self.config.tariff, self.config.pv
        view = {"auto": tariff.feed_in_auto, "full": tariff.feed_in_full, "commissioning_date": pv.commissioning_date,
                "installed_kwp": pv.installed_kwp, "rate": None, "error": None}
        try:
            if not pv.commissioning_date:
                raise ValueError("Bitte das Datum der Inbetriebnahme angeben.")
            view["rate"] = asdict(eeg.rate(date.fromisoformat(pv.commissioning_date), pv.installed_kwp,
                                           tariff.feed_in_full))
        except ValueError as err:
            view["error"] = str(err)
        return view

    def eeg_rate(self) -> eeg.FeedInRate | None:
        """The EEG rate when the compensation is determined automatically, otherwise None (own value per tariff)."""
        tariff, pv = self.config.tariff, self.config.pv
        if not tariff.feed_in_auto or not pv.commissioning_date:
            return None
        try:
            return eeg.rate(date.fromisoformat(pv.commissioning_date), pv.installed_kwp, tariff.feed_in_full)
        except ValueError:
            return None

    def request_restart(self) -> bool:
        """Starts OpenAmpere again; False if this server cannot do it itself (tests, embedded use)."""
        self.restart_requested = True
        if self.restart_hook is None:
            return False
        self.restart_hook()
        return True

    @property
    def tls(self) -> tls.Certificate:
        """Certificate of the HTTPS port, created next to the database on first use (#76)."""
        if self._tls is None:
            self._tls = tls.ensure_certificate(Path(self.storage.path).resolve().parent)
        return self._tls

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.config.timezone)

    def settings_view(self, authenticated: bool = True) -> dict:
        """Secrets are never sent back; only whether they are set and their last characters.

        Without login the private values (config.PRIVATE) are null and listed under "hidden", and secrets show no
        hint (#164): reads are open on the home network, these values identify the owner or give access to data."""
        hidden = set() if authenticated else PRIVATE
        values = {key: None if key in hidden else get_value(self.config, key) for key in EDITABLE if key not in SECRETS}
        values["inverters"] = [asdict(e) for e in self.config.inverters]
        secrets = {}
        for key in SECRETS:
            value = get_value(self.config, key)
            # the end of a long key helps to recognise it, a password shows nothing of itself
            hint = f"…{value[-4:]}" if authenticated and len(value) >= 8 and not key.endswith("password") else None
            secrets[key] = {"set": bool(value), "hint": hint}
        return {"values": values, "secrets": secrets, "locked": sorted(self.locked & set(EDITABLE)),
                "hidden": sorted(hidden), "revision": self.settings_revision}

    @property
    def settings_revision(self) -> int:
        """Counts saved changes, so a second device editing an outdated form is noticed."""
        return int(self.storage.get_meta("settings_revision") or 0)

    async def update_settings(self, changes: dict, source: str | None = None, *, same_device: bool = False) -> dict:
        """source: who changed them if not the web app, for the control log (#305). same_device: a new address of
        the owner's inverter, found by its serial number (#351)."""
        clean = validate(changes)
        blocked = set(clean) & self.locked
        if blocked:
            raise PermissionError(f"Fest eingestellt (Umgebungsvariable), in der App nicht änderbar: {', '.join(sorted(blocked))}")
        if "timezone" in clean:
            ZoneInfo(clean["timezone"])  # raises for unknown zones

        if "inverter.cert_sha256" in clean and "inverter.token" not in clean:
            # the certificate the stored token goes to changes only with a token entered again (#539): otherwise
            # whoever has a session could point the stored token at their own server
            raise PermissionError("Das Zertifikat des Enphase-Gateways lässt sich nur zusammen mit dem Zugangs-Token "
                                  "speichern. Bitte das Token beim Einrichten noch einmal eintragen.")

        stored = self._load_settings()
        saved = {**stored, **clean}
        for secret, targets in SECRET_TARGETS.items():
            # a stored secret only goes where it went before: with another address and no new secret in the same
            # change, the owner enters it again (whoever has a session must not get it sent to their server)
            if secret not in clean and any(saved.get(t) != stored.get(t) for t in targets):
                saved.pop(secret, None)
        old = self.config
        new, locked = build_config(self.file_values, saved)
        # a secret from config.yaml or an environment variable stays when the app drops its own: its address is
        # changed where the secret is set, or together with the secret entered again (GHSA-8mjv-f2x6-2v3h)
        moved = [secret for secret, targets in SECRET_TARGETS.items()
                 if secret not in clean and get_value(new, secret) and any(get_value(new, t) for t in targets)
                 and any(get_value(old, t) != get_value(new, t) for t in targets)]
        if moved:
            names = "“ und „".join(LABELS[secret] for secret in moved)
            targets = [t for secret in moved for t in SECRET_TARGETS[secret]]
            if set(moved) & locked:
                where = " und ".join(f"„{LABELS[t]}“ (OPENAMPERE_{t.replace('.', '_').upper()})" for t in targets)
                raise PermissionError(f"Die Zugangsdaten „{names}“ sind fest als Umgebungsvariable eingestellt. "
                                      f"Damit sie nicht an eine andere Adresse gehen, bitte {where} dort ändern, wo "
                                      f"die Umgebungsvariable eingestellt ist.")
            where = " und ".join(f"„{LABELS[t]}“ ({t})" for t in targets)
            raise PermissionError(f"Die Zugangsdaten „{names}“ stehen in der Datei config.yaml. Damit sie nicht an "
                                  f"eine andere Adresse gehen, bitte {where} auch in der config.yaml ändern oder die "
                                  f"Zugangsdaten hier zusammen mit der neuen Einstellung noch einmal eingeben.")
        make_driver(new)  # validate before persisting
        check_addresses(new)
        self._save_settings(saved)
        self.storage.set_meta("settings_revision", self.settings_revision + 1)
        self.config, self.locked = new, locked
        log.info("settings changed: %s", ", ".join(sorted(clean)))

        self.collector.retention_days = new.storage.raw_retention_days
        self.collector.main_name, self.collector.main_capacity = new.inverter.name, new.inverter.capacity_kwh
        if (old.inverters != new.inverters or old.pv.external != new.pv.external
                or old.inverter.poll_interval != new.inverter.poll_interval):
            if self.before_extras_change is not None:  # while the old collectors still run
                # the same device stays charged: only a removal, another address, a parallel
                # system or "has no battery" (#807) releases it
                same = {(e.id, e.host, e.port, e.unit, e.driver) for e in old.inverters}
                keep = {e.id for e in new.inverters
                        if not e.in_first and not e.no_battery and (e.id, e.host, e.port, e.unit, e.driver) in same}
                try:
                    await self.before_extras_change(keep)
                except Exception as err:  # noqa: BLE001 - the settings change anyway; a SAJ slot ends by itself
                    log.warning("could not release the further inverters before the change: %s", err)
            await self.collector.set_extras(self._make_extras(new))
        self.collector.external_pv = new.pv.external
        self.collector.grid_from_power = new.grid.energy_from_power
        self.collector.rated_power = (new.grid.rated_power_reported_w, new.grid.rated_power_w)
        if self.collector.device:
            self.collector.device.confirm_rated_power(*self.collector.rated_power)
        if old.log.level != new.log.level:
            logs.apply_level(new.log.level)
        control_changes = {k: (get_value(old, k), get_value(new, k))
                           for k in AUDITED
                           if get_value(old, k) != get_value(new, k)}
        if control_changes:  # switching control on/off and the declared feed-in rule belong into the audit log
            self.storage.log_control("control_switches", {"from": {k: v[0] for k, v in control_changes.items()},
                                                          "to": {k: v[1] for k, v in control_changes.items()},
                                                          **({"source": source} if source else {})},
                                     False, "ok")
        if get_value(old, "cloud.api_key") != get_value(new, "cloud.api_key"):
            await self.cloud_import.stop()
            self.cloud_import.reset()
        if any(get_value(old, k) != get_value(new, k) for k in RECONNECT_KEYS):
            # the owner set up another device: the one found there is theirs; not for a timeout or the poll interval,
            # which would take over whatever answers at the address now (#567)
            new_device = not same_device and any(get_value(old, k) != get_value(new, k) for k in DEVICE_KEYS)
            await self.collector.reconfigure(make_driver(new), new.inverter.poll_interval,
                                             release_connection=new.inverter.connection_mode == "per_poll",
                                             new_device=new.inverter.host if new_device else None)
        return self.settings_view()
