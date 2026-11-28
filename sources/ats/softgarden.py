"""softgarden career sites (*.softgarden.io and custom domains on softgarden).

feed: {type: softgarden, url: "https://paulaner.softgarden.io"}
      or {type: softgarden, url: "https://jobs.bergzeit.de/jobs.feed.json"}       (JSON feed, where the site serves one)
      optional: language (widget language, default "de"), country (ISO used for locations that name an unknown
      town only, default "DE": softgarden locations are bare city names), countries

1. JSON feed ({url} ending in .json): schema.org DataFeed {dataFeedElement: [{item: JobPosting}]} with title, url,
   datePosted, description, jobLocation.address{addressLocality, addressCountry}.
2. Otherwise the job widget GET {url}/{language}/widgets/jobs: all jobs in one HTML page (paging is client-side),
   div.matchElement#job_id_N with .date ("27.11.26"), .title a[href="../../job/N/slug?..."], .location-view-item
   (one per location, "München,") and .sg_company_id (legal entity). Detail pages {url}/job/N carry a JSON-LD
   JobPosting (datePosted with time, description); they are read for jobs dated today/yesterday only.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, clean_text, day_start, parse_iso

from . import _common as C

TYPE = "softgarden"


def _date(s: str) -> datetime | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2})(?!\d)", s or "")
    if m:
        try:
            return day_start(date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1))))
        except ValueError:
            return None
    return C.parse_date_text(s)


# Places outside the six countries that DACH career sites list as bare names; guess_country() never gives
# those the default country.
FOREIGN = ["schweiz", "switzerland", "suisse", "svizzera", "zürich", "zurich", "basel", "bern", "genf", "geneva",
           "genève", "lausanne", "luzern", "lucerne", "zug", "st. gallen", "lugano", "liechtenstein", "vaduz",
           "belgium", "belgien", "belgië", "belgique", "brüssel", "brussels", "bruxelles", "antwerpen", "antwerp",
           "oostende", "gent", "luxembourg", "luxemburg", "france", "frankreich", "paris", "lyon", "italy", "italien",
           "italia", "mailand", "milano", "milan", "rom", "roma", "rome", "united kingdom", "uk", "england",
           "großbritannien", "london", "manchester", "ireland", "irland", "dublin", "usa", "united states",
           "new york", "poland", "polen", "warschau", "warsaw", "krakau", "kraków", "czech", "tschechien", "prag",
           "prague", "slovakia", "slowakei", "bratislava", "slovenia", "slowenien", "ljubljana", "croatia",
           "kroatien", "zagreb", "denmark", "dänemark", "kopenhagen", "copenhagen", "sweden", "schweden",
           "stockholm", "norway", "norwegen", "oslo", "finland", "finnland", "helsinki", "china", "hong kong",
           "hongkong", "shanghai", "japan", "tokyo", "singapore", "singapur", "dubai", "india", "indien", "moskau",
           "russland", "turkey", "türkei", "istanbul", "romania", "rumänien", "bukarest", "bulgaria", "sofia",
           "greece", "griechenland", "athen", "serbia", "serbien", "belgrad", "canada", "kanada", "australia",
           "australien", "brazil", "brasilien", "mexico", "mexiko", "südtirol", "bozen", "bolzano", "meran"]


def guess_country(loc: str, default: str | None) -> str | None:
    """country_of(), else `default` for a non-empty location that names no known foreign place."""
    iso = C.country_of(loc)
    if iso is None and loc and default:
        t = C._norm(loc)
        if not any(C._word_in(f, t) for f in FOREIGN):
            iso = default.upper()
    return iso


def _country(loc: str, feed: dict) -> str | None:
    return guess_country(loc, str(feed.get("country") or "DE"))


def _ld_postings(html: str) -> list[dict]:
    out = []
    for m in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html or "", re.S):
        try:
            d = json.loads(m)
        except ValueError:
            continue
        for x in d if isinstance(d, list) else d.get("@graph") or [d]:
            if isinstance(x, dict) and x.get("@type") == "JobPosting":
                out.append(x)
    return out


def _address_text(p: dict) -> list[str]:
    locs = p.get("jobLocation") or []
    out = []
    for l in locs if isinstance(locs, list) else [locs]:
        a = (l or {}).get("address") or {}
        if isinstance(a, dict):
            out.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry"))
                                 if x and str(x).strip() not in ("-", "null")))
    return [x for x in out if x]


def _widget_rows(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for el in soup.select("div.matchElement[id^=job_id_]"):
        a = el.select_one(".title a[href]") or el.select_one("a[href]")
        if not a:
            continue
        locs = [x.get_text(" ", strip=True).rstrip(", ").strip() for x in el.select(".location-view-item")]
        date_el = el.select_one(".date")
        comp = el.select_one(".sg_company_id")
        cat = el.select_one(".jobcategory")
        rows.append({"id": el["id"].replace("job_id_", ""), "title": a.get_text(" ", strip=True), "href": a["href"],
                     "locations": [l for l in dict.fromkeys(locs) if l],
                     "date": date_el.get_text(" ", strip=True) if date_el else "",
                     "entity": comp.get_text(" ", strip=True) if comp else "",
                     "category": cat.get_text(" ", strip=True) if cat else ""})
    return rows


def _base(feed: dict) -> str:
    u = feed["url"].rstrip("/")
    return re.sub(r"/[^/]*\.json$", "", u)


def parse_feed_json(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    items = data.get("dataFeedElement") if isinstance(data, dict) else data
    out = []
    for el in items or []:
        p = el.get("item", el) if isinstance(el, dict) else {}
        if p.get("@type") not in (None, "JobPosting"):
            continue
        locs = _address_text(p)
        hits = [(l, _country(l, feed)) for l in locs]
        hits = [h for h in hits if h[1] in countries]
        if not hits:
            continue
        ident = p.get("identifier") or {}
        url = p.get("url") or ""
        pid = str(ident.get("value") if isinstance(ident, dict) and ident.get("value") else
                  (re.search(r"/jobs?/(\d+)", url) or [None, url])[1])
        posted = parse_iso(p.get("datePosted"))
        out.append(C.make_job(feed, posting_id=pid, title=p.get("title") or "",
                              location=C.with_country(hits[0][0], hits[0][1]), url=url, posted_at=posted,
                              precision="time" if posted else "none", description=C.html_text(p.get("description")),
                              extra={"employment": p.get("employmentType") or "", "all_locations": locs}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: widget HTML, or {"html": widget HTML, "details": {job id: detail HTML}}, or the JSON feed (dict)."""
    if isinstance(payload, dict) and "html" not in payload:
        return parse_feed_json(payload, feed, now)
    if isinstance(payload, list):
        return parse_feed_json(payload, feed, now)
    html = payload.get("html") if isinstance(payload, dict) else payload
    details = (payload.get("details") or {}) if isinstance(payload, dict) else {}
    if isinstance(html, bytes):
        html = html.decode("utf-8", "replace")
    if (html or "").lstrip()[:1] in ("{", "["):
        return parse_feed_json(html, feed, now)
    countries = C.feed_countries(feed)
    base = _base(feed) + "/"
    lang = feed.get("language") or "de"
    out: dict[str, Job] = {}
    for r in _widget_rows(html or ""):
        hits = [(l, _country(l, feed)) for l in r["locations"]]
        hits = [h for h in hits if h[1] in countries]
        if not hits:
            continue
        url = urljoin(base + f"{lang}/widgets/jobs", r["href"]).split("?")[0] + f"?l={lang}"
        posted, precision, desc = _date(r["date"]), "day", ""
        for p in _ld_postings(details.get(r["id"], "")):
            t = parse_iso(p.get("datePosted"))
            if t:
                posted, precision = t, "time"
            desc = C.html_text(p.get("description"))
            break
        out.setdefault(r["id"], C.make_job(
            feed, posting_id=r["id"], title=r["title"], location=C.with_country(hits[0][0], hits[0][1]), url=url,
            posted_at=posted, precision=precision if posted else "none", description=desc,
            extra={"all_locations": r["locations"], "entity": clean_text(r["entity"]), "category": r["category"]}))
    jobs = sorted(out.values(), key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return jobs[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    url = feed["url"].rstrip("/")
    if url.endswith(".json"):
        return parse_feed_json(http.get(url).json(), feed, ctx.now)
    base = _base(feed)
    lang = feed.get("language") or "de"
    html = http.get(f"{base}/{lang}/widgets/jobs").text
    jobs = parse(html, feed, ctx.now)
    want = [j for j in jobs if C.is_recent(j.posted_at, ctx.now, 2)][:C.MAX_DETAILS]
    if not want:
        return jobs
    details = {}
    for j in want:
        pid = j.source_id.split(":", 1)[1]
        try:
            details[pid] = http.get(f"{base}/job/{pid}?l={lang}").text
        except Exception as exc:
            ctx.log(f"softgarden {base}: detail failed: {exc}")
    return parse({"html": html, "details": details}, feed, ctx.now)
