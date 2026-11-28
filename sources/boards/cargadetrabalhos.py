"""Carga de Trabalhos (cargadetrabalhos.pt, formerly .net), Portuguese jobs in communication, marketing, design,
advertising and events (Lisbon).

The WordPress site publishes ALL active offers (~150, newest first) in one custom RSS feed:
https://cargadetrabalhos.pt/?feed=job_feed. Each <job-list-item> has title, link, an exact pubDate, company,
address (city), categories, contract type and a ~400-character excerpt. The feed ignores search/location
parameters and its CDATA is malformed (`<![CDATA[Lisboa]>`), so items are read with regular expressions rather
than an XML parser. One request per run; the city gate keeps the Lisbon-area offers.
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from email.utils import parsedate_to_datetime

from sources.base import Context, Http, Job, clean_text

NAME = "cargadetrabalhos.pt"
CITIES = ["lisbon"]
# Extra query strings for the feed URL. The feed already returns every active offer and ignores filters, so a
# single unfiltered request is enough.
SEARCHES = [""]
URL = "https://cargadetrabalhos.pt/?feed=job_feed"


def _field(item: str, *tags: str) -> str:
    for tag in tags:
        m = re.search(rf"<{re.escape(tag)}>(.*?)</{re.escape(tag)}>", item, re.S)
        if m:
            v = m.group(1).strip()
            cd = re.fullmatch(r"<!\[CDATA\[(.*?)\]?\]>", v, re.S)   # tolerate the site's "]>" endings
            v = cd.group(1) if cd else v
            v = html.unescape(v).strip()
            if v:
                return v
    return ""


def parse(payload: str, now: datetime) -> list[Job]:
    jobs = []
    for item in re.findall(r"<job-list-item>(.*?)</job-list-item>", payload, re.S):
        try:
            title, link = _field(item, "title"), _field(item, "link")
            if not title or not link:
                continue
            slug = link.rstrip("/").rsplit("/", 1)[-1]
            posted = None
            try:
                posted = parsedate_to_datetime(_field(item, "pubDate"))
            except (TypeError, ValueError):
                pass
            extra = {k: v for k, v in (("job_type", _field(item, "job:type", "job_type")),
                                        ("category", _field(item, "job:category", "job_category")),
                                        ("closing", _field(item, "job:closing", "job_closing")))
                     if v}
            jobs.append(Job(source=NAME, source_id=slug, title=clean_text(title),
                            company=_field(item, "job:company", "company"),
                            location=_field(item, "job:address", "job_address"), url=link, posted_at=posted,
                            posted_precision="time" if posted else "none",
                            description=clean_text(_field(item, "description")), extra=extra))
        except Exception:
            continue
    return jobs


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    found: dict[str, Job] = {}
    for query in cfg.get("searches") or SEARCHES:
        resp = http.get(URL + (("&" + query.lstrip("&?")) if query else ""))
        for job in parse(resp.text, ctx.now):
            found.setdefault(job.source_id, job)
    return list(found.values())
