"""Shared pieces for every source: the Job record, a polite HTTP client and the run context.

A source is a function `fetch(ctx: Context) -> list[Job]`. It may raise; the runner records the error for that
source and carries on with the others.
"""
from __future__ import annotations

import html
import random
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Budapest")
UTC = timezone.utc


@dataclass
class Job:
    source: str                      # "linkedin", "indeed", "profession.hu", "workday", ...
    source_id: str                   # unique within the source
    title: str
    company: str
    location: str                    # as the source writes it
    url: str                         # the posting on the source
    posted_at: datetime | None = None   # timezone-aware; None if the source does not say
    posted_precision: str = "none"      # "time", "day" or "none"
    description: str = ""
    apply_url: str = ""              # the employer's own posting, when known
    seniority_hint: str = ""         # e.g. LinkedIn's "Entry level"
    company_key: str = ""            # set when the company is in companies.yaml
    city: str = ""                   # set by the city gate (cities[].key)
    extra: dict = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.source_id}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["posted_at"] = self.posted_at.isoformat() if self.posted_at else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        d = dict(d)
        if d.get("posted_at"):
            d["posted_at"] = datetime.fromisoformat(d["posted_at"])
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


class SourceError(Exception):
    pass


class BudgetExceeded(SourceError):
    pass


class Http:
    """requests-like client that looks like a current Chrome (TLS fingerprint included), with retries,
    a pause between requests to the same host and an overall time budget per source."""

    def __init__(self, budget_seconds: float = 600, delay: tuple[float, float] = (1.0, 2.5),
                 impersonate: str = "chrome", timeout: float = 30):
        from curl_cffi import requests as cffi
        self._cffi = cffi
        self.session = cffi.Session(impersonate=impersonate)
        self.deadline = time.monotonic() + budget_seconds
        self.delay = delay
        self.timeout = timeout
        self._last: dict[str, float] = {}
        self.requests = 0

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def _pause(self, url: str) -> None:
        host = re.sub(r"^https?://([^/]+).*", r"\1", url)
        last = self._last.get(host)
        if last is not None:
            wait = random.uniform(*self.delay) - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last[host] = time.monotonic()

    def request(self, method: str, url: str, *, retries: int = 2, ok=(200,), **kw):
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            if self.remaining() <= 0:
                raise BudgetExceeded(f"time budget used up before {url[:80]}")
            self._pause(url)
            try:
                kw.setdefault("timeout", min(self.timeout, max(5, self.remaining())))
                resp = self.session.request(method, url, **kw)
                self.requests += 1
            except Exception as exc:  # network error, timeout
                last_exc = exc
                time.sleep(2 * (attempt + 1))
                continue
            if resp.status_code in ok:
                return resp
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(min(30, 5 * (attempt + 1) ** 2))
                last_exc = SourceError(f"HTTP {resp.status_code} for {url[:100]}")
                continue
            raise SourceError(f"HTTP {resp.status_code} for {url[:100]}")
        raise SourceError(str(last_exc))

    def get(self, url: str, **kw):
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw):
        return self.request("POST", url, **kw)


@dataclass
class Context:
    config: dict
    companies: list[dict]
    now: datetime                      # aware
    since: datetime                    # jobs posted before this are not fresh
    log: Callable[[str], None] = print
    state: dict = field(default_factory=dict)   # per-source persistent scratch (snapshots), saved by the runner

    def city(self, key: str) -> dict:
        return next(c for c in self.config["cities"] if c["key"] == key)

    def http(self, source_cfg: dict, **kw) -> Http:
        delay = tuple(source_cfg.get("delay_seconds") or kw.pop("delay", (1.0, 2.5)))
        return Http(budget_seconds=source_cfg.get("budget_seconds", 600), delay=delay, **kw)


# ---------------------------------------------------------------------------------------------------------------
# Small helpers shared by the adapters.

def clean_text(s: str | None, limit: int | None = None) -> str:
    """HTML or messy text -> single-spaced plain text."""
    if not s:
        return ""
    s = re.sub(r"(?i)<\s*(br|/p|/li|/div|/h\d)\s*/?>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n• ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v ]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s).strip()
    return s[:limit] if limit else s


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        s = s.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.strptime(s[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt


def day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=TZ)


def from_epoch(v: Any) -> datetime | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v > 1e12:
        v /= 1000
    return datetime.fromtimestamp(v, tz=UTC)


HU_MONTHS = {"január": 1, "február": 2, "március": 3, "április": 4, "május": 5, "június": 6, "július": 7,
             "augusztus": 8, "szeptember": 9, "október": 10, "november": 11, "december": 12}


def relative_age(text: str, now: datetime) -> tuple[datetime | None, str]:
    """Parse "3 hours ago", "vor 2 Tagen", "22 órája", "Tegnap 14:17", "hace 5 horas", "há 2 dias", "Ma"...
    Returns (datetime, precision)."""
    t = (text or "").strip().lower()
    if not t:
        return None, "none"
    local = now.astimezone(TZ)
    m = re.search(r"(ma|today|heute|hoy|hoje|vandaag)\b(?:\s*(\d{1,2}):(\d{2}))?", t)
    if m and not re.search(r"\d+\s*(nap|day|tag|día|dia|dag)", t):
        if m.group(2):
            return local.replace(hour=int(m.group(2)), minute=int(m.group(3)), second=0, microsecond=0), "time"
        return day_start(local.date()), "day"
    m = re.search(r"(tegnap|yesterday|gestern|ayer|ontem|gisteren)\b(?:\s*(\d{1,2}):(\d{2}))?", t)
    if m:
        d = local - timedelta(days=1)
        if m.group(2):
            return d.replace(hour=int(m.group(2)), minute=int(m.group(3)), second=0, microsecond=0), "time"
        return day_start(d.date()), "day"
    m = re.search(r"(\d+)\s*(?:\+\s*)?(perc|minute|min\b|minuten|minutos|minuto|minuut|minuten|m\b)", t)
    if m:
        return now - timedelta(minutes=int(m.group(1))), "time"
    m = re.search(r"(\d+)\s*(?:\+\s*)?(órá|óra|hour|hr|stunde|std|hora|uur|h\b)", t)
    if m:
        return now - timedelta(hours=int(m.group(1))), "time"
    m = re.search(r"(\d+)\s*(?:\+\s*)?(nap|day|tag|día|dia|dag)", t)
    if m:
        return day_start((local - timedelta(days=int(m.group(1)))).date()), "day"
    m = re.search(r"(\d+)\s*(?:\+\s*)?(hét|week|woche|semana|weken|wochen)", t)
    if m:
        return day_start((local - timedelta(weeks=int(m.group(1)))).date()), "day"
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return day_start(date(int(m.group(1)), int(m.group(2)), int(m.group(3)))), "day"
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", t)
    if m:
        try:
            return day_start(date(int(m.group(3)), int(m.group(2)), int(m.group(1)))), "day"
        except ValueError:
            return None, "none"
    for name, num in HU_MONTHS.items():
        m = re.search(name + r"\s*(\d{1,2})", t)
        if m:
            year = local.year if num <= local.month else local.year - 1
            try:
                return day_start(date(year, num, int(m.group(1)))), "day"
            except ValueError:
                return None, "none"
    return None, "none"


def absolute(url: str, base: str) -> str:
    from urllib.parse import urljoin
    return urljoin(base, url)
