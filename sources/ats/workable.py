"""Workable public widget API.

feed: {type: workable, account: xyz}             optional: countries

GET https://apply.workable.com/api/v1/widget/accounts/{account}?details=true
-> {"name": ..., "jobs": [{title, shortcode, url, application_url, published_on, created_at, country, city, state,
                           locations: [{country, countryCode, city, region}], description (HTML with details=true)}]}
apply.workable.com rate-limits hard (Cloudflare 429 with Retry-After of hours for an IP that called it too often;
the build sandbox got that, so this adapter is UNTESTED LIVE and written from the documented format).
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "workable"
API = "https://apply.workable.com/api/v1/widget/accounts"


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    account = feed.get("account") or feed.get("company")
    out = []
    for j in (payload or {}).get("jobs") or []:
        cands = []
        for l in j.get("locations") or []:
            iso = (l.get("countryCode") or "").upper()
            text = ", ".join(x for x in (l.get("city"), l.get("region"), l.get("country")) if x)
            cands.append((iso or C.country_of(text), text))
        main = ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)
        cands.append((C.country_of(main), main))
        hits = [c for c in cands if c[0] in countries and c[1]]
        if not hits:
            continue
        sc = j.get("shortcode") or j.get("code") or ""
        url = j.get("url") or j.get("shortlink") or f"https://apply.workable.com/{account}/j/{sc}/"
        posted = parse_iso(j.get("published_on")) or parse_iso(j.get("created_at"))
        out.append(C.make_job(feed, posting_id=sc, title=j.get("title") or "",
                              location=C.with_country(hits[0][1], hits[0][0]), url=url,
                              posted_at=posted, precision="day" if posted else "none",
                              description=C.html_text(j.get("description")),
                              apply_url=j.get("application_url") or url,
                              extra={"department": j.get("department") or "", "remote": j.get("telecommuting")}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    account = feed.get("account") or feed.get("company")
    data = http.get(f"{API}/{account}?details=true", headers={"Accept": "application/json"}, retries=1).json()
    return parse(data, feed, ctx.now)
