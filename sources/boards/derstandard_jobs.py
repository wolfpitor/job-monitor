"""DER STANDARD Jobs (jobs.derstandard.at), Austrian job board (Vienna).

The search page https://jobs.derstandard.at/suche/wien/{keyword} is a Next.js app that ships its GraphQL answer in
`(window[Symbol.for("ApolloSSRDataTransport")] ??= []).push({"rehydrate": {...}})` (JSON, apart from `undefined`).
`jobListings.edges[].node` has id, title, hiringOrganization, jobLocationsRaw and an exact `displayDate`.

Only the first 20 results (relevance order) are server-rendered; there is no sort or paging parameter (both are
client-side GraphQL calls), so we run many narrow keyword searches. The list has no text (jobSummary is usually
null); job pages have a JSON-LD JobPosting, so we open at most MAX_DETAILS fresh jobs per run for the description.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import quote

from sources.base import BudgetExceeded, Context, Http, Job, SourceError, clean_text, parse_iso

NAME = "jobs.derstandard.at"
CITIES = ["vienna"]
SEARCHES = ["marketing", "brand", "trade marketing", "key account", "vertrieb", "kommunikation", "public relations",
            "event", "kooperation", "account manager"]
BASE = "https://jobs.derstandard.at"
URL = BASE + "/suche/wien/{kw}"
MAX_DETAILS = 20
_PUSH = re.compile(r'ApolloSSRDataTransport"\)\]\s*\?\?=\s*\[\]\)\.push\(')


def _listings(payload: str) -> list[dict]:
    out = []
    dec = json.JSONDecoder()
    for m in _PUSH.finditer(payload):
        end = payload.find("</script>", m.end())
        txt = re.sub(r"([:\[,]\s*)undefined(?=\s*[,}\]])", r"\1null", payload[m.end():end if end > 0 else None])
        try:
            d, _ = dec.raw_decode(txt)
        except ValueError:
            continue
        for v in (d.get("rehydrate") or {}).values():
            jl = ((v or {}).get("data") or {}).get("jobListings")
            if jl:
                out.extend(e.get("node") or {} for e in jl.get("edges") or [])
    return out


def parse(payload: str, now: datetime) -> list[Job]:
    jobs = []
    for n in _listings(payload):
        try:
            jid, title = n.get("id"), (n.get("title") or "").strip()
            if not jid or not title:
                continue
            org = n.get("hiringOrganization") or n.get("brandOrganization") or {}
            locs = [x for x in (n.get("jobLocationsRaw") or []) if x]
            if not locs:
                locs = [((p.get("address") or {}).get("addressLocality") or "") for p in n.get("jobLocations") or []]
            posted = parse_iso(n.get("displayDate"))
            extra = {}
            if n.get("baseSalary"):
                extra["salary"] = f"ab {n['baseSalary']} € ({(n.get('salaryInterval') or '').lower()})"
            if n.get("employmentTypes"):
                extra["employment_types"] = n["employmentTypes"]
            if n.get("tags"):
                extra["tags"] = n["tags"]
            jobs.append(Job(source=NAME, source_id=jid, title=clean_text(title), company=(org.get("name") or "").strip(),
                            location=", ".join(x for x in locs if x), url=f"{BASE}/detail/{jid}", posted_at=posted,
                            posted_precision="time" if posted else "none",
                            description=clean_text(n.get("jobSummary") or ""), extra=extra))
        except Exception:
            continue
    return jobs


def parse_detail(html: str) -> str:
    """Job page -> description text from its JSON-LD JobPosting ("" if none)."""
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        for item in d if isinstance(d, list) else [d]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return clean_text(item.get("description") or "")
    return ""


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    found: dict[str, Job] = {}
    for kw in cfg.get("searches") or SEARCHES:
        resp = http.get(URL.format(kw=quote(kw.strip().lower())))
        for job in parse(resp.text, ctx.now):
            found.setdefault(job.source_id, job)
    fresh = [j for j in found.values() if not j.description and j.posted_at and j.posted_at >= ctx.since]
    for job in sorted(fresh, key=lambda j: j.posted_at, reverse=True)[:MAX_DETAILS]:
        try:
            job.description = parse_detail(http.get(job.url).text)
        except BudgetExceeded:
            break
        except SourceError as exc:   # one dead job page is not worth failing the source for
            ctx.log(f"{NAME}: detail {job.url}: {exc}")
    return list(found.values())
