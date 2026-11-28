"""Recruitee public careers-site API (UNTESTED LIVE: *.recruitee.com is blocked in the build sandbox).

feed: {type: recruitee, company: xyz}            optional: countries, url (custom careers domain serving /api/offers/)

GET https://{company}.recruitee.com/api/offers/
-> {"offers": [{id, slug, title, location, city, country, country_code, careers_url, careers_apply_url,
                published_at "2024-05-01 09:30:00 UTC", created_at, description (HTML), requirements (HTML),
                locations: [{city, country, country_code, ...}], remote, status}]}
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "recruitee"


def _dt(s: str | None):
    if not s:
        return None
    return parse_iso(s.replace(" UTC", "+00:00").replace(" ", "T", 1))


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for o in (payload or {}).get("offers") or []:
        if o.get("status") and o["status"] != "published":
            continue
        cands = [((o.get("country_code") or "").upper(),
                  o.get("location") or ", ".join(x for x in (o.get("city"), o.get("country")) if x))]
        for l in o.get("locations") or []:
            cands.append(((l.get("country_code") or "").upper(),
                          ", ".join(x for x in (l.get("city"), l.get("country")) if x)))
        cands = [(iso or C.country_of(t), t) for iso, t in cands]
        hits = [c for c in cands if c[0] in countries and c[1]]
        if not hits:
            continue
        url = o.get("careers_url") or ""
        posted = _dt(o.get("published_at")) or _dt(o.get("created_at"))
        desc = C.html_text((o.get("description") or "") + "<br>" + (o.get("requirements") or ""))
        out.append(C.make_job(feed, posting_id=str(o.get("id") or o.get("slug")), title=o.get("title") or "",
                              location=C.with_country(hits[0][1], hits[0][0]), url=url, posted_at=posted,
                              precision="time" if posted else "none", description=desc,
                              apply_url=o.get("careers_apply_url") or url,
                              extra={"department": o.get("department") or "", "remote": o.get("remote")}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = (feed.get("url") or f"https://{feed['company']}.recruitee.com").rstrip("/")
    data = http.get(f"{base}/api/offers/", headers={"Accept": "application/json"}).json()
    return parse(data, feed, ctx.now)
