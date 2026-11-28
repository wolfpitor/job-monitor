"""profession.hu, the largest Hungarian job board (Budapest).

The search page with the "last 3 days" filter lists each job with company, place, requirements, main tasks and a
"feladva" (posted) date such as "Ma", "Tegnap 14:17" or "November 13.". No detail pages needed.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import quote

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, relative_age

NAME = "profession.hu"
CITIES = ["budapest"]
SEARCHES = ["marketing", "brand", "trade marketing", "key account", "kommunikáció", "PR", "rendezvény", "márka",
            "értékesítés", "kategória", "partnership", "account"]
# 41 comma-separated filter fields; field 3 = 23 (Budapest), field 4 = keyword, last = posted (1 today, 2 yesterday,
# 4 last 3 days, 8 last week).
URL = "https://www.profession.hu/allasok/budapest/{page},0,23,{kw}," + ",".join(["0"] * 36) + ",{age}"
# Whole categories, no keyword: every new marketing / media / PR and sales / trade job in Budapest, so a job with an
# unusual title is not missed by the keyword searches.
CATEGORY_URL = "https://www.profession.hu/allasok/{slug}/budapest/{page},{cid},23,0," + ",".join(["0"] * 36) + ",{age}"
CATEGORIES = [("marketing-media-pr", 12, 8), ("ertekesites-kereskedelem", 7, 8)]   # (slug, id, max pages)


def parse(html: str, now: datetime) -> list[Job]:
    soup = BeautifulSoup(html, "lxml")
    jobs = []
    for h2 in soup.select("h2[id^=detailed-job-card-][id$=-title-position]"):
        a = h2.find("a", href=True)
        m = re.match(r"detailed-job-card-(\d+)-", h2.get("id", ""))
        if not a or not m:
            continue
        jid = m.group(1)
        card = h2
        for _ in range(10):
            if card.parent is None:
                break
            card = card.parent
            if "dsx-job-card" in (card.get("class") or []):
                break

        def part(suffix: str) -> str:
            el = card.find(id=f"detailed-job-card-{jid}-{suffix}")
            return el.get_text(" ", strip=True) if el else ""

        company = part("details-company-name") or a.get("data-affiliation", "")
        company = re.sub(r"\s+\d[,.]\d\s*$", "", company)          # trailing review score "4,1"
        loc_el = card.find(id=f"detailed-job-card-{jid}-details-location")
        location = (loc_el.get("title") or loc_el.get_text(" ", strip=True)) if loc_el else "Budapest"
        text = card.get_text(" | ", strip=True)
        posted, prec = None, "none"
        dm = re.search(r"feladva:\s*\|?\s*([^|]+)", text)
        if dm:
            posted, prec = relative_age(dm.group(1), now)
        reqs = part("details-requirements")
        tasks_el = card.find(id=f"detailed-job-card-{jid}-details-task-list")
        tasks = [li.get_text(" ", strip=True) for li in tasks_el.find_all("li")] if tasks_el else []
        if tasks_el and not tasks:
            tasks = [tasks_el.get_text(" ", strip=True)]
        desc_parts = []
        if reqs:
            desc_parts.append("Requirements: " + reqs)
        if tasks:
            desc_parts.append("Main tasks:\n" + "\n".join("• " + t for t in tasks))
        conditions = " · ".join(x for x in (part("details-classificationType"), part("details-salaryBonus")) if x)
        if conditions:
            desc_parts.append("Conditions: " + conditions)
        url = a["href"].split("?")[0]
        job = Job(source=NAME, source_id=jid, title=a.get_text(" ", strip=True), company=company,
                  location=location, url=url, posted_at=posted, posted_precision=prec,
                  description="\n".join(desc_parts))
        jobs.append(job)
    return jobs


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = ctx.config["sources"].get("profession_hu", {})
    found: dict[str, Job] = {}
    for slug, cid, max_pages in CATEGORIES:
        for page in range(1, max_pages + 1):
            resp = http.get(CATEGORY_URL.format(slug=slug, cid=cid, page=page, age=4), ok=(200, 404),
                            headers={"Accept-Language": "hu-HU,hu;q=0.9,en;q=0.8"})
            if resp.status_code == 404:
                break
            jobs = parse(resp.text, ctx.now)
            for j in jobs:
                found.setdefault(j.source_id, j)
            if len(jobs) < 20:
                break
    for kw in cfg.get("searches") or SEARCHES:
        for page in (1, 2):
            resp = http.get(URL.format(page=page, kw=quote(kw), age=4), ok=(200, 404),
                            headers={"Accept-Language": "hu-HU,hu;q=0.9,en;q=0.8"})
            if resp.status_code == 404:          # the site answers 404 when a keyword has no results
                break
            jobs = parse(resp.text, ctx.now)
            for j in jobs:
                found.setdefault(j.source_id, j)
            if len(jobs) < 20:
                break
    return list(found.values())
