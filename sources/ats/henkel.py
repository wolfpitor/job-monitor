"""Henkel's own careers search (Schwarzkopf, Syoss, Persil, Loctite...), one JSON list for all countries.

feed: {type: henkel}        optional: countries

GET https://www.henkel.com/ajax/collection/en/2083458-2083458/queryresults/asJson?search_filter=&startIndex=N
    &loadCount=200&ignoreDefaultFilterTags=true
-> {"resultsTotal": 985, "results": [{"id", "title", "link", "location": "Hungary, Budapest, Consumer Brands"}]}
No posting date: a job counts as new when it was not listed the day before.
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job

from . import _common as C

TYPE = "henkel"
BASE = "https://www.henkel.com"
PAGE = 20                      # the site returns at most 20 per request
API = BASE + "/ajax/collection/en/2083458-2083458/queryresults/asJson?search_filter=&startIndex={start}&loadCount=20" \
             "&ignoreDefaultFilterTags=true"


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for r in (payload or {}).get("results") or []:
        parts = [p.strip() for p in (r.get("location") or "").split(",")]
        iso = C.country_of(parts[0]) if parts else None
        if iso not in countries:
            continue
        city = parts[1] if len(parts) > 1 else ""
        unit = ", ".join(parts[2:])
        url = BASE + r.get("link", "") if (r.get("link") or "").startswith("/") else (r.get("link") or "")
        out.append(C.make_job(feed, posting_id=str(r.get("id")), title=r.get("title") or "",
                              location=C.with_country(city, iso), url=url, apply_url=url,
                              extra={"business_unit": unit}))
    return out


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    jobs: list[Job] = []
    for start in range(0, 1600, PAGE):
        data = http.get(API.format(start=start), headers={"Accept": "application/json"}, retries=1).json()
        jobs.extend(parse(data, feed, ctx.now))
        if not data.get("resultsRemaining") or len(data.get("results") or []) < PAGE:
            break
    return jobs
