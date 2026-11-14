from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from ...config import Settings

log = logging.getLogger("jobmate.ingest")


@dataclass
class RawJob:
    """What every connector emits, before normalisation."""

    source: str
    external_id: str
    url: str
    title: str
    company: str = ""
    description_html: str = ""
    location: str = ""
    country: str | None = None
    remote: bool | None = None
    workplace: str | None = None
    employment_types: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    company_logo: str | None = None
    posted_at: datetime | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_text: str | None = None
    level: str | None = None


class Connector:
    """A job source backed by an official, public API or feed.

    v1 drove headless Chrome against LinkedIn/Indeed/Glassdoor. That broke weekly and sat
    on the wrong side of those sites' terms. Every connector here uses an endpoint the
    publisher offers for exactly this purpose, and keeps the original apply URL.
    """

    name: str = ""
    attribution: str = ""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def fetch(self, limit: int) -> Iterator[RawJob]:  # pragma: no cover - interface
        raise NotImplementedError

    def client(self) -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": self.settings.http_user_agent, "Accept": "application/json"},
            follow_redirects=True,
        )


def parse_dt(value) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, int | float):
            seconds = value / 1000 if value > 1e11 else value
            return datetime.fromtimestamp(seconds, UTC)
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OSError, OverflowError):
        return None
