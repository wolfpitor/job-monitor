"""JOIN (join.com) company pages; the job list is embedded in the Next.js __NEXT_DATA__ JSON.

feed: {type: join, slug: yfood}                  optional: countries

List:   GET https://join.com/companies/{slug}?page=N    (pageProps.pageData.jobs.items[] + .pagination.pageCount)
Detail: GET https://join.com/companies/{slug}/{idParam} (pageProps.pageData.job.description, HTML) - fresh jobs only
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "join"
BASE = "https://join.com/companies"


def next_data(html: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    return json.loads(m.group(1)) if m else {}


def _jobs_block(html: str) -> dict:
    return (((next_data(html).get("props") or {}).get("pageProps") or {}).get("pageData") or {}).get("jobs") or {}


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: company page HTML, or {"pages": [html...], "details": {idParam: html}}."""
    if isinstance(payload, str):
        payload = {"pages": [payload]}
    slug = feed.get("slug") or feed.get("company")
    countries = C.feed_countries(feed)
    out: dict[str, Job] = {}
    for html in payload.get("pages") or []:
        for j in _jobs_block(html).get("items") or []:
            city = (j.get("city") or {}).get("cityName") or ""
            cname = (j.get("city") or {}).get("countryName") or ""
            iso = ((j.get("country") or {}).get("iso3166") or "").upper()
            location = ", ".join(x for x in (city, cname) if x) or ("Remote" if j.get("workplaceType") == "REMOTE" else "")
            if iso not in countries and C.country_of(location) not in countries:
                continue
            idp = j.get("idParam") or str(j.get("id"))
            desc = ""
            dhtml = (payload.get("details") or {}).get(idp)
            if dhtml:
                job = ((((next_data(dhtml).get("props") or {}).get("pageProps") or {}).get("pageData") or {})
                       .get("job") or {})
                desc = C.html_text(job.get("description"))
            posted = parse_iso(j.get("createdAt"))
            url = f"{BASE}/{slug}/{idp}"
            out.setdefault(idp, C.make_job(feed, posting_id=str(j.get("id") or idp), title=j.get("title") or "",
                                           location=location, url=url, posted_at=posted,
                                           precision="time" if posted else "none", description=desc,
                                           extra={"category": (j.get("category") or {}).get("name", ""),
                                                  "workplace": j.get("workplaceType") or ""}))
    return list(out.values())


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    slug = feed.get("slug") or feed.get("company")
    pages, page, count = [], 1, 0
    while count < C.MAX_POSTINGS:
        html = http.get(f"{BASE}/{slug}" + (f"?page={page}" if page > 1 else "")).text
        block = _jobs_block(html)
        items = block.get("items") or []
        pages.append(html)
        count += len(items)
        pc = ((block.get("pagination") or {}).get("pageCount")) or 1
        if not items or page >= pc:
            break
        page += 1
    details = {}
    fresh = [j for h in pages for j in _jobs_block(h).get("items") or []
             if C.is_recent(parse_iso(j.get("createdAt")), ctx.now, 2)]
    for j in fresh[:C.MAX_DETAILS]:
        try:
            details[j["idParam"]] = http.get(f"{BASE}/{slug}/{j['idParam']}").text
        except Exception as exc:
            ctx.log(f"join {slug}: detail failed: {exc}")
    return parse({"pages": pages, "details": details}, feed, ctx.now)
