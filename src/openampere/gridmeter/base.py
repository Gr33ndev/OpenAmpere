# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""What every grid-operator provider offers: its meters and their daily energy.

A provider talks to one grid operator's customer portal, or to a meter reader in the home network (#740). It is
synchronous (it runs in a worker thread) and keeps its own login session. Errors carry a German message that the app
shows as is.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import ClassVar


class ProviderError(Exception):
    """Temporary problem (portal unreachable, unexpected answer): try again later. .message is the text written for
    the owner, shown in the app."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ProviderAuthError(ProviderError):
    """The login was refused: wrong credentials or a login step OpenAmpere cannot do. Retrying does not help."""


@dataclass
class Meter:
    id: str  # stable id within the provider
    name: str  # shown in the app
    kinds: list[str] = field(default_factory=list)  # "import" (grid power) and/or "export" (feed-in)

    def to_dict(self) -> dict:
        return asdict(self)


class Provider(ABC):
    key: ClassVar[str]  # stored in the settings, e.g. "netze_bw"
    label: ClassVar[str]  # name of the grid operator
    portal: ClassVar[str]  # the customer portal whose login is used
    region: ClassVar[str] = ""  # where the operator runs the grid, helps users pick the right one
    # "account": a login to a customer portal (username and password); "host": a device in the home network (#740)
    login: ClassVar[str] = "account"
    every_s: ClassVar[float | None] = None  # how often to fetch; None: the default for customer portals

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        # kept between fetches in the database, for a provider that builds its values itself (#740)
        self.state: dict = {}
        self.tz = None  # the plant's time zone, for local days
        self.now: float | None = None  # the time of the fetch (set by GridMeter), None: the clock

    @classmethod
    def create(cls, cfg) -> Provider:
        """The client for the settings `cfg` (MeterConfig)."""
        return cls(cfg.username, cfg.password)

    @classmethod
    def ready(cls, cfg) -> bool:
        """Whether `cfg` has everything this provider needs."""
        return bool(cfg.username and cfg.password)

    @abstractmethod
    def meters(self) -> list[Meter]:
        """The active meters of the account."""

    @abstractmethod
    def daily(self, meter: Meter, kind: str, first: date, last: date) -> dict[str, float]:
        """kWh per local day (ISO date) for first <= day < last."""

    @classmethod
    def info(cls) -> dict:
        return {"key": cls.key, "label": cls.label, "portal": cls.portal, "region": cls.region, "login": cls.login}
