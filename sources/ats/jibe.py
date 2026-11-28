"""Jibe (Google Cloud Talent) career sites, e.g. pepsicojobs.com.

feed: {type: jibe, url: "https://www.pepsicojobs.com"}       optional: countries

GET {url}/api/jobs?country=<English country name>&sortBy=posted_date&limit=100&page=N
Each job has title, city / country, posted_date, description, responsibilities, qualifications and apply_url.
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "jibe"


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    base = (feed.get("url") or "").rstrip("/")
    out = []
    for item in (payload or {}).get("jobs") or []:
        d = item.get("data") or item
        iso = C.country_of(d.get("country") or "") or (d.get("country_code") or "").upper()[:2]
        if iso not in countries:
            continue
        city = d.get("city") or ""
        posted = parse_iso(d.get("posted_date") or d.get("create_date"))
        url = f"{base}/jobs/{d.get('slug') or d.get('req_id')}?lang={d.get('language') or 'en-us'}"
        desc = "\n".join(x for x in (C.html_text(d.get("description")), C.html_text(d.get("responsibilities")),
                                     C.html_text(d.get("qualifications"))) if x)
        out.append(C.make_job(feed, posting_id=str(d.get("req_id") or d.get("slug")), title=d.get("title") or "",
                              location=C.with_country(city, iso), url=url, posted_at=posted,
                              precision="time" if posted else "none", description=desc[:C.DESC_LIMIT],
                              apply_url=d.get("apply_url") or url))
    return out


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = (feed.get("url") or "").rstrip("/")
    jobs: list[Job] = []
    for iso in C.feed_countries(feed):
        name = C.COUNTRY_EN.get(iso, iso)
        for page in range(1, 4):
            data = http.get(f"{base}/api/jobs?country={quote(name)}&sortBy=posted_date&limit=100&page={page}",
                            headers={"Accept": "application/json"}, retries=1).json()
            got = parse(data, feed, ctx.now)
            jobs.extend(got)
            if len(data.get("jobs") or []) < 100:
                break
    return jobs[:C.MAX_POSTINGS]
