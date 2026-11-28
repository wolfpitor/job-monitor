"""Indeed in all six countries, through the open-source JobSpy library (python-jobspy).

Indeed returns the full description with each job, so these jobs get proper summaries.
"""
from __future__ import annotations

import time
from datetime import datetime

from sources.base import TZ, Context, Job, SourceError, clean_text

NAME = "Indeed"


def strip_markdown(text: str) -> str:
    """JobSpy returns Indeed descriptions as Markdown: drop the markup, keep the text."""
    import re
    text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>])", r"\1", text)      # \* -> *
    text = re.sub(r"\*\*|__|(?<!\w)\*(?!\s)|(?<!\s)\*(?!\w)", "", text)
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[*\-]\s+", "• ", text, flags=re.M)
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)


def _row_to_job(row: dict, city_key: str) -> Job | None:
    url = row.get("job_url") or ""
    jid = str(row.get("id") or url.rsplit("jk=", 1)[-1] or "")
    title = str(row.get("title") or "").strip()
    if not jid or not title:
        return None
    posted, prec = None, "none"
    dp = row.get("date_posted")
    if dp is not None and str(dp) not in ("", "NaT", "nan", "None"):
        try:
            d = dp if hasattr(dp, "year") else datetime.fromisoformat(str(dp)[:10]).date()
            posted, prec = datetime(d.year, d.month, d.day, tzinfo=TZ), "day"
        except (TypeError, ValueError):
            pass
    desc = row.get("description")
    desc = "" if desc is None or str(desc) == "nan" else clean_text(strip_markdown(str(desc)), 8000)
    direct = row.get("job_url_direct")
    direct = "" if direct is None or str(direct) == "nan" else str(direct)
    company = row.get("company")
    company = "" if company is None or str(company) == "nan" else str(company)
    job = Job(source=NAME, source_id=jid.replace("in-", ""), title=title, company=company,
              location=str(row.get("location") or ""), url=url, posted_at=posted, posted_precision=prec,
              description=desc, apply_url=direct)
    job.extra["search_city"] = city_key
    level = row.get("job_level")
    if level is not None and str(level) != "nan":
        job.seniority_hint = str(level)
    return job


def fetch(ctx: Context, http=None) -> list[Job]:
    try:
        from jobspy import scrape_jobs
    except ImportError as exc:
        raise SourceError(f"python-jobspy not installed: {exc}")
    cfg = ctx.config["sources"]["indeed"]
    hours = max(24, int((ctx.now - ctx.since).total_seconds() // 3600) + 1)
    deadline = time.monotonic() + cfg.get("budget_seconds", 600)
    found: dict[str, Job] = {}
    failures = []
    for city in ctx.config["cities"]:
        searches = list(cfg.get("searches", [])) + list((cfg.get("city_searches") or {}).get(city["key"], []))
        for kw in searches:
            if time.monotonic() > deadline:
                ctx.log("[indeed] time budget reached")
                return list(found.values())
            try:
                df = scrape_jobs(site_name=["indeed"], search_term=kw, location=city["indeed_location"],
                                 country_indeed=city["indeed_country"], hours_old=hours,
                                 results_wanted=int(cfg.get("results_per_search", 60)), verbose=0)
            except Exception as exc:   # JobSpy raises various things on blocks / API changes
                failures.append(f"{city['key']}/{kw}: {type(exc).__name__}: {str(exc)[:120]}")
                if len(failures) >= 6 and not found:
                    raise SourceError("Indeed failed repeatedly: " + failures[-1])
                continue
            for row in df.to_dict("records"):
                job = _row_to_job(row, city["key"])
                if job:
                    found.setdefault(job.source_id, job)
            time.sleep(1.0)
    if failures:
        ctx.log(f"[indeed] {len(failures)} searches failed, e.g. {failures[0]}")
    return list(found.values())
