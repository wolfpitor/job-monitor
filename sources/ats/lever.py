"""Lever Postings API.

feed: {type: lever, company: websummit}          optional: eu: true (api.eu.lever.co), countries

GET https://api.lever.co/v0/postings/{company}?mode=json      (all postings, description included)
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, SourceError, from_epoch

from . import _common as C

TYPE = "lever"
HOSTS = {False: "https://api.lever.co", True: "https://api.eu.lever.co"}


def _description(p: dict) -> str:
    parts = [p.get("descriptionPlain") or C.html_text(p.get("description"))]
    for l in p.get("lists") or []:
        parts.append((l.get("text") or "") + "\n" + C.html_text(l.get("content")))
    parts.append(p.get("additionalPlain") or C.html_text(p.get("additional")))
    return C.html_text("\n".join(x for x in parts if x).replace("\n", "<br>"))


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for p in payload or []:
        cat = p.get("categories") or {}
        locs = [cat.get("location") or ""] + list(cat.get("allLocations") or [])
        locs = [l for l in dict.fromkeys(locs) if l]
        iso = (p.get("country") or "").upper()
        hits = [l for l in locs if C.country_of(l) in countries]
        if iso not in countries and not hits:
            continue
        main = hits[0] if hits else (locs[0] if locs else "")
        location = C.with_country(main, iso if iso in countries and C.country_of(main) in (None, iso) else C.country_of(main))
        posted = from_epoch(p.get("createdAt"))
        url = p.get("hostedUrl") or ""
        out.append(C.make_job(feed, posting_id=str(p.get("id")), title=p.get("text") or "", location=location, url=url,
                              posted_at=posted, precision="time" if posted else "none",
                              description=_description(p), apply_url=url,
                              extra={"team": cat.get("team", ""), "commitment": cat.get("commitment", ""),
                                     "all_locations": locs}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    company = feed.get("company") or feed.get("id")
    eu = bool(feed.get("eu"))
    last = None
    for host in (HOSTS[eu], HOSTS[not eu]):
        try:
            data = http.get(f"{host}/v0/postings/{company}?mode=json", retries=1).json()
            return parse(data, feed, ctx.now)
        except SourceError as exc:
            last = exc
            if "HTTP 404" not in str(exc):
                raise
    raise last or SourceError(f"lever company {company} not found")
