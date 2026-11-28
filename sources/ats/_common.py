"""Helpers shared by the ATS adapters: country detection, date parsing, Job construction, seen-id state."""
from __future__ import annotations

import html as _html
import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from sources.base import TZ, Job, clean_text, day_start

DESC_LIMIT = 6000          # max characters of description kept per job
MAX_POSTINGS = 300         # max postings looked at per company
MAX_DETAILS = 15           # max detail requests per company and run
OLD_DAYS = 7               # stop paging date-sorted lists once results are older than this

DEFAULT_COUNTRIES = ["HU", "DE", "ES", "PT", "NL", "AT"]

COUNTRY_EN = {"HU": "Hungary", "DE": "Germany", "ES": "Spain", "PT": "Portugal", "NL": "Netherlands", "AT": "Austria",
              "GB": "United Kingdom", "FR": "France", "IT": "Italy", "PL": "Poland", "CZ": "Czechia", "BE": "Belgium",
              "CH": "Switzerland", "US": "United States"}

# GeoNames ids (used by Radancy/TalentBrew country facets).
GEONAMES = {"HU": "719819", "DE": "2921044", "ES": "2510769", "PT": "2264397", "NL": "2750405", "AT": "2782113"}

COUNTRY_NAMES = {
    "HU": ["hungary", "magyarország", "magyarorszag", "ungarn", "hungría", "hungria", "hongrie", "hongarije"],
    "DE": ["germany", "deutschland", "alemania", "alemanha", "allemagne", "duitsland", "germania"],
    "ES": ["spain", "españa", "espana", "spanien", "espanha", "espagne", "spanje", "spagna"],
    "PT": ["portugal", "portogallo"],
    "NL": ["netherlands", "the netherlands", "nederland", "niederlande", "países bajos", "paises bajos",
           "países baixos", "paises baixos", "pays-bas", "paesi bassi"],
    "AT": ["austria", "österreich", "osterreich", "oesterreich", "autriche", "oostenrijk"],
}
ISO3 = {"HU": "hun", "DE": "deu", "ES": "esp", "PT": "prt", "NL": "nld", "AT": "aut"}

# Bigger cities of the six countries (besides the configured city aliases), so a location like "Berlin" or
# "Rotterdam" without a country is still recognised as in-country (the runner drops non-target cities later).
MAJOR_CITIES = {
    "HU": ["debrecen", "szeged", "miskolc", "pécs", "pecs", "győr", "gyor", "nyíregyháza", "kecskemét", "kecskemet",
           "székesfehérvár", "szekesfehervar", "sopron", "szombathely", "veszprém", "veszprem", "eger", "tatabánya"],
    "DE": ["berlin", "hamburg", "frankfurt", "köln", "koln", "cologne", "düsseldorf", "dusseldorf", "duesseldorf",
           "stuttgart", "leipzig", "dresden", "hannover", "hanover", "nürnberg", "nurnberg", "nuremberg", "bremen",
           "essen", "dortmund", "bonn", "mannheim", "karlsruhe", "augsburg", "wiesbaden", "mainz", "heidelberg",
           "regensburg", "ingolstadt", "würzburg", "wurzburg", "freiburg", "münster", "munster", "kiel", "rostock",
           "herzogenaurach", "wolfsburg", "erlangen", "darmstadt", "potsdam", "bielefeld", "aachen"],
    "ES": ["barcelona", "valencia", "sevilla", "seville", "málaga", "malaga", "bilbao", "zaragoza", "palma",
           "las palmas", "alicante", "murcia", "valladolid", "vigo", "a coruña", "la coruña", "coruña", "granada",
           "san sebastián", "san sebastian", "donostia", "santander", "pamplona", "córdoba", "cordoba",
           "l'hospitalet", "hospitalet", "sant cugat", "badalona", "tarragona", "girona", "burgos", "oviedo"],
    "PT": ["porto", "oporto", "braga", "coimbra", "faro", "aveiro", "setúbal", "setubal", "funchal", "guimarães",
           "guimaraes", "leiria", "matosinhos", "vila nova de gaia", "maia", "viseu", "évora", "evora"],
    "NL": ["rotterdam", "utrecht", "den haag", "the hague", "'s-gravenhage", "eindhoven", "groningen", "tilburg",
           "almere", "breda", "nijmegen", "arnhem", "haarlem", "leiden", "delft", "zwolle", "maastricht",
           "amersfoort", "zoeterwoude", "zeist", "south holland", "zuid-holland", "north holland", "noord-holland",
           "north brabant", "noord-brabant", "gelderland", "overijssel", "flevoland", "venlo", "den bosch", "'s-hertogenbosch", "enschede", "apeldoorn"],
    "AT": ["graz", "linz", "salzburg", "innsbruck", "klagenfurt", "villach", "wels", "st. pölten", "sankt pölten",
           "st. polten", "dornbirn", "bregenz", "wiener neustadt", "leonding", "steyr", "feldkirch"],
}

_alias_map: dict[str, str] | None = None      # place name -> ISO country, from config + MAJOR_CITIES


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", (s or "").lower())
    return re.sub(r"\s+", " ", s)


def configure(config: dict | None) -> None:
    """Build the place -> country table from config['cities'] (aliases + names)."""
    global _alias_map
    m: dict[str, str] = {}
    for iso, cities in MAJOR_CITIES.items():
        for c in cities:
            m[c] = iso
    for city in (config or {}).get("cities", []) or []:
        iso = (city.get("country") or "").upper()
        if not iso:
            continue
        for a in [city.get("name", ""), city.get("key", ""), city.get("indeed_location", "")] + list(city.get("aliases") or []):
            a = _norm(str(a)).strip()
            if len(a) >= 3:
                m[a] = iso
    _alias_map = m


def _aliases() -> dict[str, str]:
    if _alias_map is None:
        cfg = None
        try:
            import yaml
            p = Path(__file__).resolve().parents[2] / "config.yaml"
            cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
        except Exception:
            cfg = None
        configure(cfg)
    return _alias_map or {}


def countries_from_config(config: dict | None) -> list[str]:
    out = []
    for c in (config or {}).get("cities", []) or []:
        iso = (c.get("country") or "").upper()
        if iso and iso not in out:
            out.append(iso)
    return out or list(DEFAULT_COUNTRIES)


def feed_countries(feed: dict) -> list[str]:
    cs = feed.get("countries") or feed.get("_countries") or DEFAULT_COUNTRIES
    return [str(c).upper() for c in cs]


def _word_in(needle: str, hay: str) -> bool:
    return re.search(r"(?<![\w])" + re.escape(needle) + r"(?![\w])", hay) is not None


def country_of(text: str | None) -> str | None:
    """Best guess ISO country of a free-text location, or None. Only knows the six target countries well."""
    if not text:
        return None
    t = _norm(text)
    # ISO codes as separate tokens: "Budapest, HU", "Sopron, GS, HU, 9400", "DE-Munich", "Madrid (ES)"
    for tok in re.split(r"[,;/()|\-–]+", text):
        tok = tok.strip()
        if tok in COUNTRY_NAMES:          # upper-case exact token
            return tok
    for iso, names in COUNTRY_NAMES.items():
        for n in names:
            if _word_in(n, t):
                return iso
    for iso, i3 in ISO3.items():
        if re.search(r"(?<![a-z])" + i3 + r"(?![a-z])", t) and re.search(r"\b" + i3.upper() + r"\b", text):
            return iso
    best = None
    for place, iso in _aliases().items():
        if _word_in(place, t):
            if best is None or len(place) > len(best[0]):
                best = (place, iso)
    return best[1] if best else None


def in_countries(text: str | None, countries: list[str]) -> bool:
    return country_of(text) in countries


def with_country(location: str, iso: str | None) -> str:
    """Append the country name if the location text does not say it ("Aschheim" -> "Aschheim, Germany")."""
    location = (location or "").strip()
    if not iso or iso not in COUNTRY_EN:
        return location
    t = _norm(location)
    if any(_word_in(n, t) for n in COUNTRY_NAMES.get(iso, [])):
        return location
    if iso in [x.strip() for x in re.split(r"[,;/()|]+", location)]:      # "Budapest, HU" already says it
        return location
    return f"{location}, {COUNTRY_EN[iso]}" if location else COUNTRY_EN[iso]


def html_text(s: str | None, limit: int = DESC_LIMIT) -> str:
    """HTML (possibly entity-escaped HTML, as Greenhouse sends it) -> plain text."""
    if not s:
        return ""
    if "&lt;" in s and "<" not in s[:200]:
        s = _html.unescape(s)
    return clean_text(s, limit)


MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
MONTHS.update({"mär": 3, "mrz": 3, "mai": 5, "okt": 10, "dez": 12, "ene": 1, "abr": 4, "ago": 8, "dic": 12, "set": 9,
               "out": 10, "fev": 2, "mei": 5, "maa": 3, "márc": 3, "febr": 2, "ápr": 4, "máj": 5, "jún": 6, "júl": 7,
               "szept": 9, "dec.": 12})


def parse_date_text(s: str | None) -> datetime | None:
    """'13 Nov 2026', 'Nov 19, 2026', '19.11.2026', '2026-11-19', '19/11/2026' -> day start (Europe/Budapest)."""
    if not s:
        return None
    t = s.strip().lower()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    try:
        if m:
            return day_start(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        m = re.search(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", t)
        if m:
            return day_start(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
        m = re.search(r"(\d{1,2})\.?\s+([a-záéíóöőúüű]{3,6})\.?,?\s+(\d{4})", t)
        if m and m.group(2)[:3] in MONTHS:
            return day_start(date(int(m.group(3)), MONTHS[m.group(2)[:3]], int(m.group(1))))
        m = re.search(r"([a-záéíóöőúüű]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", t)
        if m and m.group(1)[:3] in MONTHS:
            return day_start(date(int(m.group(3)), MONTHS[m.group(1)[:3]], int(m.group(2))))
        m = re.search(r"(\d{4})\.\s*([a-záéíóöőúüű]{3,6})\.?\s*(\d{1,2})", t)     # Hungarian "2026. nov. 19."
        if m and m.group(2)[:3] in MONTHS:
            return day_start(date(int(m.group(1)), MONTHS[m.group(2)[:3]], int(m.group(3))))
    except ValueError:
        return None
    return None


def is_recent(dt: datetime | None, now: datetime, days: float) -> bool:
    return dt is not None and dt >= now - timedelta(days=days)


def make_job(feed: dict, *, posting_id: str, title: str, location: str, url: str, posted_at: datetime | None = None,
             precision: str | None = None, description: str = "", apply_url: str | None = None,
             extra: dict | None = None) -> Job:
    company_id = feed.get("_company_id") or feed.get("company") or feed.get("token") or feed.get("id") or ""
    return Job(
        source=feed.get("type", ""),
        source_id=f"{company_id}:{posting_id}",
        title=clean_text(title),
        company=feed.get("_company_name") or "",
        location=clean_text(location),
        url=url,
        posted_at=posted_at,
        posted_precision=precision or ("time" if posted_at else "none"),
        description=description[:DESC_LIMIT] if description else "",
        apply_url=apply_url if apply_url is not None else url,
        company_key=feed.get("_company_id") or "",
        extra=extra or {},
    )


def seen_store(ctx, feed: dict) -> dict:
    """Per-company dict {posting_id: first_seen_iso} kept in ctx.state (persisted by the runner). Used by adapters
    whose list pages carry no dates: a posting first seen today is new. The first run only records a baseline."""
    st = ctx.state.setdefault("ats_seen", {}) if ctx is not None and isinstance(getattr(ctx, "state", None), dict) else {}
    key = f"{feed.get('type')}:{feed.get('_company_id') or feed.get('url') or ''}"
    return st.setdefault(key, {})


def prune_seen(store: dict, now: datetime, keep_days: int = 120) -> None:
    cutoff = (now - timedelta(days=keep_days)).isoformat()
    for k in [k for k, v in store.items() if isinstance(v, str) and v < cutoff]:
        store.pop(k, None)


def first_seen_dates(store: dict, ids: list[str], now: datetime) -> dict[str, datetime | None]:
    """Record ids; return {id: first_seen datetime} for ids that are new since a previous run (None on baseline)."""
    baseline = not store
    out: dict[str, datetime | None] = {}
    for i in ids:
        if i in store:
            out[i] = None
            continue
        store[i] = now.isoformat()
        out[i] = None if baseline else now
    if baseline:
        store.setdefault("__baseline__", now.isoformat())
    return out


def local_today(now: datetime) -> date:
    return now.astimezone(TZ).date()
