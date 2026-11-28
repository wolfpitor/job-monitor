"""Ashby public job board API.

feed: {type: ashby, org: egym}                   optional: countries

GET https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation=false
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "ashby"
API = "https://api.ashbyhq.com/posting-api/job-board"


def _addr(a: dict | None) -> tuple[str, str]:
    pa = (a or {}).get("postalAddress") or {}
    parts: list[str] = []
    for x in [pa.get("addressLocality"), pa.get("addressRegion"), pa.get("addressCountry")]:
        if x and x.strip().lower() not in [p.lower() for p in parts]:
            parts.append(x.strip())
    text = ", ".join(parts)
    return text, pa.get("addressCountry") or ""


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for j in (payload or {}).get("jobs") or []:
        if j.get("isListed") is False:
            continue
        cands = []
        main_addr, main_country = _addr(j.get("address"))
        cands.append(main_addr or j.get("location") or "")
        if j.get("location"):
            cands.append(j["location"])
        for s in j.get("secondaryLocations") or []:
            a, _ = _addr(s.get("address"))
            cands.append(a or s.get("location") or "")
        cands = [c for c in dict.fromkeys(cands) if c]
        hits = [c for c in cands if C.country_of(c) in countries]
        if not hits:
            continue
        location = C.with_country(hits[0], C.country_of(hits[0]))
        posted = parse_iso(j.get("publishedAt"))
        url = j.get("jobUrl") or ""
        desc = j.get("descriptionPlain") or C.html_text(j.get("descriptionHtml"))
        out.append(C.make_job(feed, posting_id=str(j.get("id")), title=j.get("title") or "", location=location, url=url,
                              posted_at=posted, precision="time" if posted else "none",
                              description=desc, apply_url=url,
                              extra={"department": j.get("department", ""), "team": j.get("team", ""),
                                     "all_locations": cands}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    org = feed.get("org") or feed.get("company")
    data = http.get(f"{API}/{org}?includeCompensation=false", headers={"Accept": "application/json"}).json()
    return parse(data, feed, ctx.now)
