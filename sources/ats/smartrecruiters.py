"""SmartRecruiters public Posting API.

feed: {type: smartrecruiters, id: RedBull}       optional: search (q=), countries

List:   GET https://api.smartrecruiters.com/v1/companies/{id}/postings?country=hu&limit=100&offset=N
Detail: GET https://api.smartrecruiters.com/v1/companies/{id}/postings/{postingId}   (jobAd sections, postingUrl)
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from sources.base import Context, Http, Job, parse_iso

from . import _common as C

TYPE = "smartrecruiters"
API = "https://api.smartrecruiters.com/v1/companies"
LIMIT = 100


def _location(loc: dict) -> str:
    if loc.get("fullLocation"):
        parts = [p.strip() for p in loc["fullLocation"].split(",") if p.strip()]
        return ", ".join(parts)
    parts = [loc.get("city"), loc.get("region"), C.COUNTRY_EN.get((loc.get("country") or "").upper(), loc.get("country"))]
    return ", ".join(p for p in parts if p)


def _detail_text(detail: dict) -> str:
    sections = ((detail or {}).get("jobAd") or {}).get("sections") or {}
    parts = []
    for key in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"):
        sec = sections.get(key) or {}
        if sec.get("text"):
            parts.append(((sec.get("title") or "") + "\n" + sec["text"]).strip())
    return C.html_text("\n".join(parts))


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: a postings list response (or a list of them); optional "_details": {postingId: detail}."""
    pages = payload if isinstance(payload, list) else [payload]
    countries = C.feed_countries(feed)
    details: dict = {}
    for p in pages:
        details.update(p.get("_details") or {})
    company = feed.get("id") or feed.get("company") or ""
    out: dict[str, Job] = {}
    for page in pages:
        for p in page.get("content") or []:
            loc = p.get("location") or {}
            iso = (loc.get("country") or "").upper()
            location = _location(loc)
            if iso not in countries and C.country_of(location) not in countries:
                continue
            pid = str(p.get("id"))
            ident = (p.get("company") or {}).get("identifier") or company
            d = details.get(pid) or {}
            url = d.get("postingUrl") or f"https://jobs.smartrecruiters.com/{ident}/{pid}"
            posted = parse_iso(p.get("releasedDate"))
            out[pid] = C.make_job(feed, posting_id=pid, title=p.get("name") or "", location=location, url=url,
                                  posted_at=posted, precision="time" if posted else "none",
                                  description=_detail_text(d), apply_url=d.get("applyUrl") or url,
                                  extra={"department": (p.get("department") or {}).get("label", ""),
                                         "experience": (p.get("experienceLevel") or {}).get("label", "")})
    return list(out.values())


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    company = feed.get("id") or feed.get("company")
    countries = C.feed_countries(feed)
    pages, total_seen = [], 0
    for iso in countries:
        offset = 0
        while total_seen < C.MAX_POSTINGS:
            url = f"{API}/{quote(company)}/postings?country={iso.lower()}&limit={LIMIT}&offset={offset}"
            if feed.get("search"):
                url += "&q=" + quote(feed["search"])
            data = http.get(url, headers={"Accept": "application/json"}).json()
            content = data.get("content") or []
            pages.append({"content": content})
            total_seen += len(content)
            offset += LIMIT
            if not content or offset >= (data.get("totalFound") or 0):
                break
    details = {}
    recent = [p for pg in pages for p in pg["content"] if C.is_recent(parse_iso(p.get("releasedDate")), ctx.now, 2)]
    recent.sort(key=lambda p: p.get("releasedDate") or "", reverse=True)
    for p in recent[:C.MAX_DETAILS]:
        try:
            details[str(p["id"])] = http.get(f"{API}/{quote(company)}/postings/{p['id']}").json()
        except Exception as exc:
            ctx.log(f"smartrecruiters {company}: detail {p.get('id')} failed: {exc}")
    if pages:
        pages[0]["_details"] = details
    return parse(pages, feed, ctx.now)
