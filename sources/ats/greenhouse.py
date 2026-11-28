"""Greenhouse Job Board API.

feed: {type: greenhouse, token: dept}            optional: eu: true (boards-api.eu.greenhouse.io), countries

GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
(one request, descriptions included; boards with many jobs return several MB). If the board is not found on the
chosen host the other one (US/EU) is tried.
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job, SourceError, parse_iso

from . import _common as C

TYPE = "greenhouse"
HOSTS = {False: "https://boards-api.greenhouse.io", True: "https://boards-api.eu.greenhouse.io"}


def _locations(j: dict) -> list[str]:
    locs = []
    if (j.get("location") or {}).get("name"):
        locs += [x.strip() for x in j["location"]["name"].replace(";", "|").split("|") if x.strip()]
    for o in j.get("offices") or []:
        for v in (o.get("location"), o.get("name")):
            if v:
                locs.append(v)
    return list(dict.fromkeys(locs))


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for j in (payload or {}).get("jobs") or []:
        locs = _locations(j)
        hits = [l for l in locs if C.country_of(l) in countries]
        if not hits:
            continue
        main = (j.get("location") or {}).get("name") or hits[0]
        if C.country_of(main) not in countries:
            main = hits[0]
        location = C.with_country(main, C.country_of(main))
        posted = parse_iso(j.get("first_published")) or parse_iso(j.get("updated_at"))
        url = j.get("absolute_url") or ""
        out.append(C.make_job(feed, posting_id=str(j.get("id")), title=j.get("title") or "", location=location,
                              url=url, posted_at=posted, precision="time" if posted else "none",
                              description=C.html_text(j.get("content")),
                              extra={"departments": [d.get("name") for d in j.get("departments") or []],
                                     "all_locations": locs}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    token = feed.get("token") or feed.get("board")
    eu = bool(feed.get("eu"))
    last = None
    for host in (HOSTS[eu], HOSTS[not eu]):
        try:
            data = http.get(f"{host}/v1/boards/{token}/jobs?content=true", retries=1).json()
            return parse(data, feed, ctx.now)
        except SourceError as exc:
            last = exc
            if "HTTP 404" not in str(exc):
                raise
    raise last or SourceError(f"greenhouse board {token} not found")
