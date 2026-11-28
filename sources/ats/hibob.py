"""HiBob (Bob) career pages.

feed: {type: hibob, company: otrium}          optional: url (default https://{company}.careers.hibob.com), countries

GET {url}/api/job-ad   with header  companyidentifier: {company}
-> {"jobAdDetails": [{id, title, department, employmentType, site, country, description, requirements,
   responsibilities, benefits (HTML), publishedAt (ISO), workspaceType,
   postingLocations: [{name, country, region, city}]}], ...}
Postings without postingLocations take the city that other postings of the same site (siteId) name.
Public posting: {url}/jobs/{id}.
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "hibob"


def _base(feed: dict) -> str:
    return (feed.get("url") or f"https://{feed['company']}.careers.hibob.com").rstrip("/")


def _join(*parts) -> str:
    return ", ".join(x for x in dict.fromkeys(str(p or "").strip() for p in parts) if x)


def _site_cities(items: list) -> dict:
    """siteId -> city, from the postings that carry postingLocations (others list only the site, "Netherlands")."""
    out = {}
    for p in items:
        for l in p.get("postingLocations") or []:
            if isinstance(l, dict) and l.get("city") and p.get("siteId") is not None:
                out.setdefault(p["siteId"], l["city"])
    return out


def _locations(p: dict, site_cities: dict | None = None) -> list[str]:
    out = [_join(l.get("city"), l.get("country") or l.get("name"))
           for l in p.get("postingLocations") or [] if isinstance(l, dict)]
    if not any(out):
        out = [_join((site_cities or {}).get(p.get("siteId")), p.get("site"), p.get("country"))]
    return [x for x in dict.fromkeys(out) if x]


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    base = _base(feed)
    items = payload.get("jobAdDetails") if isinstance(payload, dict) else payload
    items = items or []
    cities = _site_cities(items)
    out = []
    for p in items:
        locs = _locations(p, cities)
        hits = [l for l in locs if C.country_of(l) in countries]
        if not hits:
            continue
        parts = [p.get(k) for k in ("description", "responsibilities", "requirements", "benefits") if p.get(k)]
        posted = parse_iso(p.get("publishedAt"))
        url = f"{base}/jobs/{p.get('id')}"
        out.append(C.make_job(feed, posting_id=str(p.get("id")), title=p.get("title") or "",
                              location=C.with_country(hits[0], C.country_of(hits[0])), url=url, posted_at=posted,
                              precision="time" if posted else "none", description=C.html_text("<br>".join(parts)),
                              extra={"department": p.get("department") or "", "employment": p.get("employmentType") or "",
                                     "workplace": p.get("workspaceType") or "", "all_locations": locs}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = _base(feed)
    company = feed.get("company") or base.split("//", 1)[-1].split(".", 1)[0]
    data = http.get(f"{base}/api/job-ad", headers={"companyidentifier": company, "accept": "application/json"}).json()
    return parse(data, feed, ctx.now)
