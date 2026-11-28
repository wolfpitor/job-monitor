"""Douglas Group careers (Douglas, Parfumdreams, Niche Beauty...): all group jobs in one JSON.

feed: {type: douglas}        optional: countries
GET https://careers.douglas.group/api/jobs -> {"jobs": [{id, title, url, apply, company, location: {city, country},
                                                         postedAt, careerLevel, department, ...}]}
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "douglas"
API = "https://careers.douglas.group/api/jobs"


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for r in (payload or {}).get("jobs") or []:
        loc = r.get("location") or {}
        iso = (loc.get("country") or "").upper()
        if iso not in countries:
            continue
        posted = parse_iso(r.get("postedAt"))
        url = r.get("url") or ""
        out.append(C.make_job(feed, posting_id=str(r.get("id")), title=r.get("title") or "",
                              location=C.with_country(loc.get("city") or "", iso), url=url,
                              posted_at=posted, precision="day" if posted else "none", apply_url=url,
                              extra={"brand": r.get("brand", ""), "level": r.get("careerLevel", ""),
                                     "department": r.get("department", "")}))
    return out


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    return parse(http.get(API, headers={"Accept": "application/json"}, retries=1).json(), feed, ctx.now)
