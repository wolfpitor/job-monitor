"""Radancy / TalentBrew career sites (careers.loreal.com, careers.unilever.com, ...).

feed: {type: radancy, url: "https://careers.loreal.com/en"}       optional: countries, search

List:   GET {url}/search-jobs/results?...&FacetFilters[0].ID=<GeoNames id>&FacetFilters[0].FacetType=2&RecordsPerPage=100
        (JSON {"results": "<html>"}; one query per country, so the country is known even when the location text
        is only "Rotterdam, South Holland")
Detail: the job page; its JSON-LD carries datePosted and the description.
The list has no dates: postings new since the previous run (ctx.state) get their detail page read (max 15 per run),
which gives the real datePosted. The first run only records a baseline.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, clean_text, parse_iso

from . import _common as C

TYPE = "radancy"
RPP = 100


def _params(geo: str, name: str, page: int, keywords: str) -> dict:
    return {"ActiveFacetID": "0", "CurrentPage": str(page), "RecordsPerPage": str(RPP), "Distance": "50",
            "RadiusUnitType": "0", "Keywords": keywords, "Location": "", "ShowRadius": "False",
            "IsPagination": "True" if page > 1 else "False", "CustomFacetName": "", "FacetTerm": "", "FacetType": "0",
            "FacetFilters[0].ID": geo, "FacetFilters[0].FacetType": "2", "FacetFilters[0].Count": "0",
            "FacetFilters[0].Display": name, "FacetFilters[0].IsApplied": "true", "FacetFilters[0].FieldName": "",
            "SearchResultsModuleName": "Search Results", "SearchFiltersModuleName": "Search Filters",
            "SortCriteria": "0", "SortDirection": "0", "SearchType": "6"}


def parse_list(html: str, base: str) -> list[dict]:
    soup = BeautifulSoup(html or "", "lxml")
    out, seen = [], set()
    for a in soup.select("a[data-job-id]"):
        jid = a.get("data-job-id")
        if not jid or jid in seen or not a.get("href"):
            continue
        seen.add(jid)
        t = a.select_one("h2, h3, [class*=title]")
        loc = a.select_one(".job-location, [class*=location]")
        if loc is None and a.parent is not None:
            loc = a.parent.select_one(".job-location, [class*=location]")
        dt = a.select_one(".job-date-posted, [class*=date]")
        out.append({"id": jid, "title": (t or a).get_text(" ", strip=True), "url": urljoin(base, a["href"]),
                    "location": loc.get_text(" ", strip=True) if loc else "",
                    "date": dt.get_text(" ", strip=True) if dt else ""})
    return out


def parse_detail(html: str) -> tuple[datetime | None, str]:
    posted, desc = None, ""
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html or "", re.S):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        for d in data if isinstance(data, list) else [data]:
            if isinstance(d, dict) and d.get("@type") == "JobPosting":
                posted = parse_iso(d.get("datePosted")) or posted
                desc = C.html_text(d.get("description")) or desc
    if not desc:
        soup = BeautifulSoup(html or "", "lxml")
        el = soup.select_one(".ats-description, .job-description, [class*=job-description], #anchor-description")
        desc = clean_text(str(el), C.DESC_LIMIT) if el else ""
    return posted, desc


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: {"pages": [{"html": results_html, "country": ISO}], "details": {id: html}, "first_seen": {id: iso}}"""
    base = _origin(feed["url"])
    countries = C.feed_countries(feed)
    details = payload.get("details") or {}
    first_seen = payload.get("first_seen") or {}
    out: dict[str, Job] = {}
    for page in payload.get("pages") or []:
        hint = page.get("country")
        for r in parse_list(page.get("html") or "", base):
            iso = C.country_of(r["location"])
            if iso not in countries:
                if iso is None and hint in countries:
                    iso = hint
                else:
                    continue
            posted, prec, desc = C.parse_date_text(r["date"]), "day", ""
            if r["id"] in details:
                p2, desc = parse_detail(details[r["id"]])
                posted = p2 or posted
            if posted is None and first_seen.get(r["id"]):
                posted = datetime.fromisoformat(first_seen[r["id"]])
            out.setdefault(r["id"], C.make_job(feed, posting_id=r["id"], title=r["title"],
                                               location=C.with_country(r["location"], iso), url=r["url"],
                                               posted_at=posted, precision=prec if posted else "none",
                                               description=desc))
    return list(out.values())


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}/"


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    url = feed["url"].rstrip("/")
    base = _origin(url)
    countries = C.feed_countries(feed)
    pages, ids = [], []
    for iso in countries:
        geo = C.GEONAMES.get(iso)
        if not geo:
            continue
        page = 1
        while len(ids) < C.MAX_POSTINGS:
            data = http.get(f"{url}/search-jobs/results", params=_params(geo, C.COUNTRY_EN[iso], page,
                                                                         feed.get("search") or ""),
                            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}).json()
            html = data.get("results") or ""
            rows = [r for r in parse_list(html, base) if r["id"] not in ids]
            if not rows:
                break
            pages.append({"html": html, "country": iso})
            ids += [r["id"] for r in rows]
            if len(parse_list(html, base)) < RPP:
                break
            page += 1
    store = C.seen_store(ctx, feed)
    new = C.first_seen_dates(store, ids, ctx.now)
    C.prune_seen(store, ctx.now)
    details = {}
    want = [i for i in ids if new.get(i)]
    rows = {r["id"]: r for p in pages for r in parse_list(p["html"], base)}
    for i in want[:C.MAX_DETAILS]:
        try:
            details[i] = http.get(rows[i]["url"]).text
        except Exception as exc:
            ctx.log(f"radancy {base}: detail {i} failed: {exc}")
    first_seen = {i: store[i] for i in want}
    return parse({"pages": pages, "details": details, "first_seen": first_seen}, feed, ctx.now)
