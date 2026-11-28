"""LinkedIn public job search (no login).

The public search page (linkedin.com/jobs/search) returns up to ~60 job cards with company, location and a posting
date; each job's public page has the description and LinkedIn's seniority label. The page ignores `start=`, so
coverage comes from many narrow keyword searches per city with the 24-hour filter.

LinkedIn limits bursts; after a few refusals in a row the source stops for this run (the email footer shows it).
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, SourceError, BudgetExceeded, parse_iso, relative_age

NAME = "LinkedIn"
SEARCH = "https://www.linkedin.com/jobs/search?keywords={kw}&location={loc}&f_TPR={tpr}&sortBy=DD"
DETAIL = "https://www.linkedin.com/jobs/view/{id}"
# LinkedIn's second public address for the same data (used by its own "see more jobs" button), limited separately:
# tried when the normal page is refused, before pausing.
GUEST_SEARCH = ("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={kw}&location={loc}"
                "&f_TPR={tpr}&sortBy=DD&start=0")
GUEST_DETAIL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}"
HEADERS = {"Accept-Language": "en-US,en;q=0.9"}


def parse_search(html: str, now) -> list[Job]:
    soup = BeautifulSoup(html, "lxml")
    jobs = []
    for card in soup.select("div.base-search-card"):
        urn = card.get("data-entity-urn") or ""
        m = re.search(r"(\d{6,})", urn)
        link = card.select_one("a.base-card__full-link")
        if not m and link:
            m = re.search(r"-(\d{6,})(?:\?|$)", link.get("href", ""))
        title = card.select_one(".base-search-card__title")
        if not m or not title:
            continue
        company = card.select_one(".base-search-card__subtitle")
        loc = card.select_one(".job-search-card__location")
        t = card.select_one("time")
        posted, prec = None, "none"
        if t is not None:
            posted = parse_iso(t.get("datetime"))
            prec = "day"
            rel, rprec = relative_age(t.get_text(" ", strip=True), now)
            if rel is not None and rprec == "time":       # "3 hours ago" is more precise than the date
                posted, prec = rel, "time"
        jid = m.group(1)
        jobs.append(Job(source=NAME, source_id=jid, title=title.get_text(" ", strip=True),
                        company=company.get_text(" ", strip=True) if company else "",
                        location=loc.get_text(" ", strip=True) if loc else "",
                        url=f"https://www.linkedin.com/jobs/view/{jid}",
                        posted_at=posted, posted_precision=prec))
    return jobs


def parse_detail(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    out = {}
    d = soup.select_one("div.show-more-less-html__markup") or soup.select_one("div.description__text")
    if d:
        out["description"] = d.get_text("\n", strip=True)[:8000]
    for li in soup.select("li.description__job-criteria-item"):
        h, v = li.select_one("h3"), li.select_one("span")
        if h and v:
            out[h.get_text(strip=True).lower()] = v.get_text(" ", strip=True)
    a = soup.select_one("a.apply-button--link, a[data-tracking-control-name*='apply-link-offsite']")
    if a and a.get("href", "").startswith("http"):
        m = re.search(r"[?&]url=([^&]+)", a["href"])
        from urllib.parse import unquote
        out["apply_url"] = unquote(m.group(1)) if m else a["href"]
    code = soup.select_one("code#applyUrl")
    if code and "apply_url" not in out:
        m = re.search(r"url=([^&\"]+)", code.decode_contents())
        if m:
            from urllib.parse import unquote
            out["apply_url"] = unquote(m.group(1))
    return out


def search_plan(ctx: Context) -> list[tuple[dict, str]]:
    """(city, keyword) pairs in turns: every city's first search, then every city's second, ... so a refusal late
    in the run costs each city its least important searches, not whole cities."""
    cfg = ctx.config["sources"]["linkedin"]
    per_city = {c["key"]: list(cfg.get("searches", [])) + list((cfg.get("city_searches") or {}).get(c["key"], []))
                for c in ctx.config["cities"]}
    plan = []
    for i in range(max(len(v) for v in per_city.values())):
        for city in ctx.config["cities"]:
            kws = per_city[city["key"]]
            if i < len(kws):
                plan.append((city, kws[i]))
    return plan


def fetch(ctx: Context, http: Http, keep=lambda job: True) -> list[Job]:
    """keep(job) -> 0/1/2: which cards are worth opening for the description (2 first)."""
    import time
    cfg = ctx.config["sources"]["linkedin"]
    hours = max(24, int((ctx.now - ctx.since).total_seconds() // 3600) + 1)
    tpr = f"r{hours * 3600}"
    found: dict[str, Job] = {}
    backoffs = list(cfg.get("backoff_seconds", [60, 120, 180, 240]))
    warnings = ctx.state.setdefault("warnings", {})
    done = failed = 0
    plan = search_plan(ctx)
    for idx, (city, kw) in enumerate(plan):
        url = SEARCH.format(kw=quote_plus(kw), loc=quote_plus(city["linkedin_location"]), tpr=tpr)
        resp = None
        while resp is None:
            try:
                resp = http.get(url, headers=HEADERS, retries=0)
            except BudgetExceeded:
                warnings[NAME] = f"time budget reached after {done} of {len(plan)} searches"
                break
            except SourceError as exc:
                try:
                    resp = http.get(GUEST_SEARCH.format(kw=quote_plus(kw), loc=quote_plus(city["linkedin_location"]),
                                                        tpr=tpr), headers=HEADERS, retries=0)
                    break
                except BudgetExceeded:
                    break
                except SourceError:
                    pass
                if not backoffs or http.remaining() < 120:
                    break
                wait = backoffs.pop(0)
                ctx.log(f"[linkedin] refused ({exc}); pausing {wait} s")
                time.sleep(wait)
        if resp is None:
            failed += 1
            if not backoffs or NAME in warnings:
                warnings.setdefault(NAME, f"LinkedIn refused requests; {done} of {len(plan)} searches done")
                break
            continue
        done += 1
        for job in parse_search(resp.text, ctx.now):
            job.extra["search_city"] = city["key"]
            found.setdefault(job.source_id, job)
    if not found and done == 0:
        raise SourceError(warnings.get(NAME, "LinkedIn returned nothing"))
    ctx.log(f"[linkedin] {len(found)} cards from {done} of {len(plan)} searches")
    if cfg.get("fetch_details", True):
        ranked = [(keep(j), j) for j in found.values()]
        ranked = sorted([r for r in ranked if r[0]], key=lambda r: -r[0])
        todo = [j for _, j in ranked][: int(cfg.get("max_details", 150))]
        refusals = 0
        opened = 0
        for job in todo:
            try:
                try:
                    resp = http.get(DETAIL.format(id=job.source_id), headers=HEADERS, retries=0)
                except BudgetExceeded:
                    raise
                except SourceError:
                    resp = http.get(GUEST_DETAIL.format(id=job.source_id), headers=HEADERS, retries=0)
                refusals = 0
                opened += 1
            except BudgetExceeded:
                ctx.log("[linkedin] time budget reached while opening job pages")
                break
            except SourceError:
                refusals += 1
                if refusals == 3 and backoffs and http.remaining() > 180:
                    time.sleep(backoffs.pop(0))
                elif refusals >= 5:
                    ctx.log("[linkedin] job pages refused, descriptions missing for the rest")
                    break
                continue
            d = parse_detail(resp.text)
            job.description = d.get("description", "")
            job.seniority_hint = d.get("seniority level", "")
            if d.get("apply_url") and "linkedin.com" not in d["apply_url"]:
                job.apply_url = d["apply_url"]
            if d.get("industries"):
                job.extra["industry"] = d["industries"]
        if todo and opened < len(todo):
            ctx.log(f"[linkedin] opened {opened} of {len(todo)} job pages")
    return list(found.values())
