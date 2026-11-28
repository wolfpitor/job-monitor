"""Undutchables (undutchables.nl), multilingual recruitment agency in the Netherlands (Amsterdam).

The server-rendered list https://undutchables.nl/vacancies (24 per page, newest first; page 2 is /vacancies/p2;
`?discipline=` filters: 239 Commercial, 245 Marketing, 246 Managerial) has cards
<a class="vacancy-item" href="/vacancies/<slug>"><h4>title</h4><div class="location">city</div></a> without dates or
text. The vacancy pages carry a JSON-LD JobPosting (description, datePosted) plus a WebSite graph with an exact
datePublished, so we open at most MAX_DETAILS vacancies per run, only those whose card location is in the Amsterdam
area. Employers are not named: the hiring organisation is always Undutchables itself.

Undutchables vacancies are also republished on iamexpat.nl (with dates), so expect cross-source duplicates.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from bs4 import BeautifulSoup

from sources.base import (BudgetExceeded, Context, Http, Job, SourceError, absolute, clean_text, day_start,
                          parse_iso)

NAME = "undutchables.nl"
CITIES = ["amsterdam"]
# Suffixes of https://undutchables.nl/vacancies. The unfiltered list is the whole board (~65 vacancies, newest
# first) in 3 pages, so paging through it beats keyword/discipline searches (e.g. "?discipline=245" = Marketing).
SEARCHES = ["", "/p2", "/p3"]
BASE = "https://undutchables.nl"
URL = BASE + "/vacancies{suffix}"
MAX_DETAILS = 20
COMPANY = "Undutchables (recruitment agency)"


def parse(payload: str, now: datetime) -> list[Job]:
    soup = BeautifulSoup(payload, "lxml")
    jobs = []
    for a in soup.select("a.vacancy-item[href]"):
        try:
            url = absolute(a["href"].split("?")[0], BASE + "/vacancies")
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            h = a.find(["h4", "h3", "h2"])
            title = h.get_text(" ", strip=True) if h else ""
            if not title or "/vacancies/" not in url:
                continue
            loc = a.select_one(".location")
            jobs.append(Job(source=NAME, source_id=slug, title=title, company=COMPANY,
                            location=loc.get_text(" ", strip=True) if loc else "", url=url,
                            extra={"recruiter": "Undutchables"}))
        except Exception:
            continue
    return jobs


def parse_detail(html: str) -> tuple[datetime | None, str, str]:
    """Vacancy page -> (posted_at, precision, description)."""
    posted, prec, desc = None, "none", ""
    found_posting = False
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        items = d.get("@graph", [d]) if isinstance(d, dict) else d
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            if item.get("@type") == "JobPosting":
                found_posting = True
                desc = clean_text(item.get("description") or "") or desc
                dm = re.fullmatch(r"\s*(\d{1,2})-(\d{1,2})-(\d{4})\s*", item.get("datePosted") or "")
                if dm and not posted:
                    try:
                        posted, prec = day_start(datetime(int(dm.group(3)), int(dm.group(2)), int(dm.group(1)))), "day"
                    except ValueError:
                        pass
            elif item.get("@type") == "WebSite" and item.get("datePublished"):
                dt = parse_iso(item["datePublished"])
                if dt:
                    posted, prec = dt, "time"
    if not found_posting:          # not a vacancy page (removed vacancies fall back to a generic page)
        return None, "none", ""
    return posted, prec, desc


def _in_city(location: str, aliases: list[str]) -> bool:
    loc = location.lower()
    return any(a in loc for a in aliases)


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    found: dict[str, Job] = {}
    for suffix in cfg.get("searches") or SEARCHES:
        resp = http.get(URL.format(suffix=suffix))
        for job in parse(resp.text, ctx.now):
            found.setdefault(job.source_id, job)
    try:
        aliases = [a.lower() for a in ctx.city("amsterdam").get("aliases", [])] or ["amsterdam"]
    except StopIteration:
        aliases = ["amsterdam"]
    local = [j for j in found.values() if _in_city(j.location, aliases)]
    for job in local[:MAX_DETAILS]:          # list order is newest first
        try:
            job.posted_at, job.posted_precision, job.description = parse_detail(http.get(job.url).text)
        except BudgetExceeded:
            break
        except SourceError as exc:   # one dead vacancy page is not worth failing the source for
            ctx.log(f"{NAME}: detail {job.url}: {exc}")
    return list(found.values())
