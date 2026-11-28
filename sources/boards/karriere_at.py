"""karriere.at, the largest Austrian job board (Vienna).

The search page https://www.karriere.at/jobs/{keyword}/wien is a Vue app whose server state is embedded as
`window.VUE_INITIAL_STATE = {...}`. The same URL requested with `X-Requested-With: XMLHttpRequest` and
`Accept: application/json` returns that state as `{"data": {...}}` and honours `?page=N` (the plain HTML page
ignores it). Each item has id, title, company, locations, a short summary and a date such as "Heute veröffentlicht",
"Gestern veröffentlicht", "vor 3 Tagen veröffentlicht" or "11.11.2026".

There is no sort-by-date option: results come in relevance tiers that each run newest-first, so we read the first
pages of several narrow keyword searches.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import quote

from sources.base import Context, Http, Job, clean_text, relative_age

NAME = "karriere.at"
CITIES = ["vienna"]
SEARCHES = ["marketing", "brand manager", "trade marketing", "key account", "vertrieb", "kommunikation",
            "public relations", "event", "kooperation", "account manager"]
PAGES = 2
URL = "https://www.karriere.at/jobs/{kw}/wien"
XHR_HEADERS = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}


def _state(payload: str) -> dict:
    payload = payload.lstrip()
    if payload.startswith("{"):
        d = json.loads(payload)
        return d.get("data", d)
    marker = "window.VUE_INITIAL_STATE ="
    i = payload.find(marker)
    if i < 0:
        return {}
    d, _ = json.JSONDecoder().raw_decode(payload[i + len(marker):].lstrip())
    return d


def parse(payload: str, now: datetime) -> list[Job]:
    state = _state(payload)
    items = (((state.get("jobsSearchList") or {}).get("activeItems") or {}).get("items")) or []
    jobs = []
    for it in items:
        try:
            j = (it or {}).get("jobsItem")
            if not j or not j.get("id") or not j.get("title"):
                continue   # ads, alarm disruptors
            company = j.get("company") or {}
            cname = company.get("name") or ""
            if company.get("isChiffre"):
                cname = cname or "Anonymous"
            locs = [x.get("name", "") for x in (j.get("locations") or []) if x.get("name")]
            posted, prec = relative_age(j.get("date") or "", now)
            url = j.get("link") or f"https://www.karriere.at/jobs/{j['id']}"
            extra = {k: j[k] for k in ("salary", "employmentTypes") if j.get(k)}
            if j.get("pushedJob"):
                extra["promoted"] = True
            jobs.append(Job(source=NAME, source_id=str(j["id"]), title=clean_text(j["title"]), company=cname,
                            location=", ".join(locs), url=url, posted_at=posted, posted_precision=prec,
                            description=clean_text(j.get("summary") or j.get("snippet") or ""), extra=extra))
        except Exception:
            continue
    return jobs


def _slug(kw: str) -> str:
    return quote(re.sub(r"\s+", "-", kw.strip().lower()))


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    found: dict[str, Job] = {}
    for kw in cfg.get("searches") or SEARCHES:
        for page in range(1, PAGES + 1):
            url = URL.format(kw=_slug(kw)) + (f"?page={page}" if page > 1 else "")
            resp = http.get(url, headers=XHR_HEADERS)
            batch = parse(resp.text, ctx.now)
            for job in batch:
                found.setdefault(job.source_id, job)
            more = (((_state(resp.text).get("jobsSearchList") or {}).get("loadMoreJobsButton")) or {}).get("active")
            if not batch or not more:
                break
    return list(found.values())
