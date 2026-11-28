"""Pinpoint ATS career sites (public JSON).

feed: {type: pinpoint, url: "https://careers.dazn.com"}       optional: countries
      (also works for https://<company>.pinpointhq.com)

GET {url}/postings.json  ->  {"data": [{id, title, url, path, description, key_responsibilities,
  skills_knowledge_expertise, benefits (HTML), employment_type_text, workplace_type_text, deadline_at,
  location: {city, name: "Germany - Munich", province, postal_code}, job: {department: {name}, division: {name}}}]}
The list has no publication date: jobs are undated (the runner's first-seen snapshot decides what is new).
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job

from . import _common as C

TYPE = "pinpoint"


def _location(loc: dict) -> str:
    """"Spain - Madrid" (the location name is cleaner than `city`, which sometimes holds a street address)."""
    name = (loc.get("name") or "").strip()
    city = (loc.get("city") or "").strip()
    if name and (C.country_of(name) or not city):
        return name
    return ", ".join(x for x in (city, name) if x)


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    base = feed["url"].rstrip("/")
    items = payload.get("data") if isinstance(payload, dict) else payload
    out = []
    for p in items or []:
        loc = p.get("location") or {}
        text = _location(loc)
        iso = C.country_of(text)
        if iso not in countries:
            continue
        url = p.get("url") or (base + (p.get("path") or ""))
        parts = []
        for key in ("description", "key_responsibilities", "skills_knowledge_expertise", "benefits"):
            if p.get(key):
                head = p.get(f"{key}_header") or ""
                parts.append((f"<b>{head}</b><br>" if head and key != "description" else "") + p[key])
        job = p.get("job") or {}
        out.append(C.make_job(feed, posting_id=str(p.get("id")), title=p.get("title") or "",
                              location=C.with_country(text, iso), url=url,
                              description=C.html_text("<br>".join(parts)),
                              extra={"department": (job.get("department") or {}).get("name", ""),
                                     "employment": p.get("employment_type_text") or "",
                                     "workplace": p.get("workplace_type_text") or ""}))
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = feed["url"].rstrip("/")
    return parse(http.get(f"{base}/postings.json").json(), feed, ctx.now)
