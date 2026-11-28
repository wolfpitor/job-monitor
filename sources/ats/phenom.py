"""Phenom People career sites (pgcareers.com, ...) through their "widgets" JSON endpoint.

feed: {type: phenom, url: "https://www.pgcareers.com/global/en"}    optional: countries, search

POST {origin}/widgets {"ddoKey": "refineSearch", "lang": "en_global", "country": "global",
                       "selected_fields": {"country": ["Hungary", ...]}, "from": N, "size": 50, ...}
     -> refineSearch.data.jobs[] with title, location, multi_location, postedDate (ISO), jobId, jobSeqNo, descriptionTeaser
POST {origin}/widgets {"ddoKey": "jobDetail", "jobSeqNo": ...}  -> jobDetail.data.job.description (fresh jobs only)
lang/country come from the site page ("locale": "en_global"); the site path decides which jobs are visible
(pgcareers.com/us/en shows only US jobs, /global/en all of them).
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "phenom"
SIZE = 50


def _site(feed: dict, page_html: str = "") -> tuple[str, str, str, str]:
    url = feed["url"].rstrip("/")
    p = urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    locale = feed.get("locale") or ""
    if not locale and page_html:
        m = re.search(r'"locale"\s*:\s*"([a-z]{2}_[a-z]+)"', page_html, re.I)
        locale = m.group(1) if m else ""
    if not locale:
        parts = [x for x in p.path.split("/") if x]
        locale = f"{parts[1]}_{parts[0]}" if len(parts) >= 2 else "en_global"
    country = locale.split("_", 1)[1] if "_" in locale else "global"
    return origin, url, locale, country


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: refineSearch response(s) (dict or list); optional "_details": {jobSeqNo: jobDetail response}."""
    pages = payload if isinstance(payload, list) else [payload]
    countries = C.feed_countries(feed)
    url = feed["url"].rstrip("/")
    details: dict = {}
    for p in pages:
        details.update(p.get("_details") or {})
    out: dict[str, Job] = {}
    for page in pages:
        for j in ((page.get("refineSearch") or {}).get("data") or {}).get("jobs") or []:
            locs = [j.get("location") or ""] + list(j.get("multi_location") or [])
            locs = [l for l in dict.fromkeys(locs) if l]
            hits = [l for l in locs if C.country_of(l) in countries]
            if not hits and C.country_of(j.get("country") or "") in countries:
                hits = [j.get("location") or j.get("country")]
            if not hits:
                continue
            jid = str(j.get("jobId") or j.get("reqId"))
            d = ((details.get(j.get("jobSeqNo")) or {}).get("jobDetail") or {}).get("data", {}).get("job") or {}
            desc = C.html_text(d.get("description")) if d else (j.get("descriptionTeaser") or "")
            posted = parse_iso(j.get("postedDate")) or parse_iso(j.get("dateCreated"))
            job_url = f"{url}/job/{jid}"
            out.setdefault(jid, C.make_job(feed, posting_id=jid, title=j.get("title") or "",
                                           location=C.with_country(hits[0], C.country_of(hits[0])), url=job_url,
                                           posted_at=posted, precision="day" if posted else "none",
                                           description=desc,
                                           extra={"ats_apply_url": j.get("applyUrl", ""), "all_locations": locs,
                                                  "category": j.get("category", "")}))
    return list(out.values())


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    page_html = http.get(feed["url"]).text if not feed.get("locale") else ""
    origin, url, locale, country = _site(feed, page_html)
    names = [C.COUNTRY_EN[c] for c in C.feed_countries(feed) if c in C.COUNTRY_EN]
    pages, start, total = [], 0, None
    while start < C.MAX_POSTINGS:
        body = {"lang": locale, "deviceType": "desktop", "country": country, "pageName": "search-results",
                "ddoKey": "refineSearch", "sortBy": "Most recent", "subsearch": "", "from": start, "jobs": True,
                "counts": True, "all_fields": ["country"], "size": SIZE, "clearAll": False, "jdsource": "facets",
                "isSliderEnable": False, "siteType": "external", "keywords": feed.get("search") or "",
                "global": True, "selected_fields": {"country": names}, "locationData": {}}
        data = http.post(f"{origin}/widgets", json=body, headers={"Accept": "application/json"}).json()
        rs = data.get("refineSearch") or {}
        jobs = (rs.get("data") or {}).get("jobs") or []
        total = rs.get("totalHits") if total is None else total
        pages.append({"refineSearch": {"data": {"jobs": jobs}}})
        start += SIZE
        if not jobs or start >= (total or 0):
            break
    details = {}
    fresh = [j for p in pages for j in p["refineSearch"]["data"]["jobs"]
             if C.is_recent(parse_iso(j.get("postedDate")), ctx.now, 2) and j.get("jobSeqNo")]
    for j in fresh[:C.MAX_DETAILS]:
        try:
            details[j["jobSeqNo"]] = http.post(f"{origin}/widgets", json={
                "lang": locale, "deviceType": "desktop", "country": country, "pageName": "job",
                "ddoKey": "jobDetail", "jobSeqNo": j["jobSeqNo"]}, headers={"Accept": "application/json"}).json()
        except Exception as exc:
            ctx.log(f"phenom {origin}: detail failed: {exc}")
    if pages:
        pages[0]["_details"] = details
    return parse(pages, feed, ctx.now)
