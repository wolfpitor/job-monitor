"""HORIZONT Jobs (horizont.jobs, formerly horizontjobs.de), German marketing / advertising / media jobs (Munich).

The site's job search runs on a separate Meilisearch host (search.zeitraum.com) and the list pages only render a
handful of top jobs, so we use the WordPress REST API instead:

* /wp-json/wp/v2/restjobs?after=<iso>&_fields=... - every job published since a date (id, exact date_gmt, title,
  url in guid, lang). Each job exists in German and English; we keep lang == "de".
* /wp-json/zrm/jobswithgeo - ~170 jobs with city and employer name (keyed by the same WordPress id).
* job pages - JSON-LD JobPosting (employer, locality) and the text in div.job__content.

About 10% of jobs (a Serviceplan / Mediaplus group feed, i.e. Munich agencies) have no slug: their page is broken on
the site itself (guid URL answers 404). They are kept, with extra["page_broken"] = True and no detail fetch.

There is no server-side city filter. Fresh jobs whose city is unknown or in the Munich area get their page opened
(at most MAX_DETAILS per run) for employer, city and description; the city gate drops the rest.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from bs4 import BeautifulSoup

from sources.base import BudgetExceeded, Context, Http, Job, SourceError, clean_text, parse_iso

NAME = "horizont.jobs"
CITIES = ["munich"]
# Extra query strings for the REST call. The board has no usable server-side keyword search here (it is a separate
# Meilisearch service), and it is small (~5 new German-language jobs a day), so one call fetches everything new.
SEARCHES = [""]
BASE = "https://horizont.jobs"
REST = BASE + "/wp-json/wp/v2/restjobs?_fields=id,date_gmt,guid,link,title,lang,class_list&per_page=100&after={after}"
GEO = BASE + "/wp-json/zrm/jobswithgeo"
MAX_DETAILS = 20


def _strip_ref(title: str) -> str:
    """'(Senior) Paid Social Consultant (all genders) – 68850150' -> drop the trailing reference number."""
    return re.sub(r"\s+[–-]\s+\d{5,}\s*$", "", title).strip()


def parse(payload: str, now: datetime) -> list[Job]:
    """restjobs JSON or jobswithgeo JSON -> jobs (geo records carry city and employer, REST ones exact times)."""
    try:
        data = json.loads(payload)
    except ValueError:
        return []
    jobs = []
    for r in data if isinstance(data, list) else []:
        try:
            if not isinstance(r, dict):
                continue
            if "guid" in r:                                   # restjobs record
                if r.get("lang") and r["lang"] != "de":
                    continue
                url = (r.get("guid") or {}).get("rendered") or ""
                title = _strip_ref(clean_text((r.get("title") or {}).get("rendered") or ""))
                posted = None
                if r.get("date_gmt"):
                    posted = parse_iso(r["date_gmt"])
                    posted = posted.replace(tzinfo=timezone.utc) if posted else None
                industries = [c.split("taxonomy_industry_group-", 1)[1] for c in r.get("class_list") or []
                              if c.startswith("taxonomy_industry_group-")]
                extra = {"industries": industries} if industries else {}
                if (r.get("link") or "").rstrip("/").endswith("/--"):
                    # imported without a slug: the site itself links to /jobs/--/ and the guid URL answers 404
                    extra["page_broken"] = True
                company, location = "", ""
            elif "ID" in r and "link" in r:                   # jobswithgeo record
                url, title = r.get("link") or "", _strip_ref(clean_text(r.get("title") or ""))
                posted = None
                ts = r.get("created_at") or ""
                m = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", ts)
                if m:
                    posted = parse_iso(f"{m.group(3)}-{m.group(2)}-{m.group(1)}")
                company, location = (r.get("employer_name") or "").strip(), (r.get("city") or "").strip()
                extra = {k: r[k] for k in ("industry_group", "working_hours", "contract_type") if r.get(k)}
                r = dict(r, id=r["ID"])
            else:
                continue
            if not r.get("id") or not title or not url.startswith("http"):
                continue
            jobs.append(Job(source=NAME, source_id=str(r["id"]), title=htmllib.unescape(title), company=company,
                            location=location, url=url, posted_at=posted,
                            posted_precision=("time" if "guid" in r else "day") if posted else "none", extra=extra))
        except Exception:
            continue
    return jobs


def parse_detail(page: str) -> dict:
    """Job page -> {"company", "location", "description"} (missing keys when not found)."""
    out: dict = {}
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "JobPosting":
            org = (d.get("hiringOrganization") or {}).get("name")
            if org:
                out["company"] = org.strip()
            locs = d.get("jobLocation") or []
            locs = locs if isinstance(locs, list) else [locs]
            cities = [((x.get("address") or {}).get("addressLocality") or "").strip() for x in locs
                      if isinstance(x, dict)]
            if any(cities):
                out["location"] = ", ".join(c for c in cities if c)
    soup = BeautifulSoup(page, "lxml")
    city = soup.select_one(".job__info--city")
    if city and city.get_text(strip=True):
        out["location"] = city.get_text(" ", strip=True)
    parts = [c.get_text("\n", strip=True) for c in soup.select(".job__content")]
    if parts:
        out["description"] = clean_text("\n".join(parts))
    return out


def _munich(location: str, aliases: list[str]) -> bool:
    loc = location.lower()
    return any(a in loc for a in aliases)


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    after = (ctx.since - timedelta(days=1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    found: dict[str, Job] = {}
    for query in cfg.get("searches") or SEARCHES:
        url = REST.format(after=quote(after)) + (("&" + query.lstrip("&?")) if query else "")
        for job in parse(http.get(url).text, ctx.now):
            found.setdefault(job.source_id, job)
    # city and employer for the jobs that have them
    for g in parse(http.get(GEO).text, ctx.now):
        job = found.get(g.source_id)
        if job:
            job.company = job.company or g.company
            job.location = job.location or g.location
            job.url = g.url or job.url            # canonical URL (the guid one redirects or is stale)
    try:
        aliases = [a.lower() for a in ctx.city("munich").get("aliases", [])] or ["münchen", "munich"]
    except StopIteration:
        aliases = ["münchen", "munich"]
    todo = [j for j in found.values() if j.posted_at and j.posted_at >= ctx.since and not j.extra.get("page_broken")
            and (not j.location or _munich(j.location, aliases))]
    for job in sorted(todo, key=lambda j: j.posted_at, reverse=True)[:MAX_DETAILS]:
        try:
            info = parse_detail(http.get(job.url).text)
        except BudgetExceeded:
            break
        except SourceError as exc:   # one dead job page is not worth failing the source for
            ctx.log(f"{NAME}: detail {job.url}: {exc}")
            continue
        job.company = info.get("company") or job.company
        job.location = info.get("location") or job.location
        job.description = info.get("description") or job.description
    return list(found.values())
