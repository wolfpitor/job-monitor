"""InfoJobs, the largest Spanish job board (Madrid).

The search page embeds its results as `window.__INITIAL_PROPS__ = JSON.parse("...")`, with full offer descriptions,
company, city and an exact `publishedAt` timestamp. The page takes `provinceIds=33` (Madrid province),
`sinceDate=_24_HOURS|_7_DAYS`, `sortBy=PUBLICATION_DATE` and `page=N` (20 offers per page). The official API needs
credentials, so we use the page.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode

from sources.base import Context, Http, Job, clean_text, parse_iso

NAME = "infojobs.net"
CITIES = ["madrid"]
SEARCHES = ["marketing", "marca", "trade marketing", "key account", "ejecutivo de cuentas", "comunicación",
            "relaciones públicas", "eventos", "patrocinio", "account manager"]
MAX_PAGES = 3
URL = "https://www.infojobs.net/jobsearch/search-results/list.xhtml?"
_PROPS = re.compile(r'window\.__INITIAL_PROPS__\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', re.S)


def _props(payload: str) -> dict:
    payload = payload.lstrip()
    if payload.startswith("{"):
        return json.loads(payload)
    m = _PROPS.search(payload)
    return json.loads(json.loads(m.group(1))) if m else {}


def parse(payload: str, now: datetime) -> list[Job]:
    jobs = []
    for o in _props(payload).get("offers") or []:
        try:
            code, title = o.get("code"), (o.get("title") or "").strip()
            if not code or not title:
                continue
            link = (o.get("link") or "").split("?")[0]
            if link.startswith("//"):
                link = "https:" + link
            elif link.startswith("/"):
                link = "https://www.infojobs.net" + link
            posted = parse_iso(o.get("publishedAt"))
            extra = {k: o[k] for k in ("contractType", "workday", "teleworking") if o.get(k)}
            sal = (o.get("salary") or {}).get("range") or {}
            if sal:
                extra["salary"] = f"{sal.get('min')}-{sal.get('max')} {o['salary'].get('currency', '')}/" \
                                  f"{o['salary'].get('period', '')}"
            jobs.append(Job(source=NAME, source_id=code, title=title, company=(o.get("companyName") or "").strip(),
                            location=(o.get("city") or "").strip(), url=link or f"https://www.infojobs.net/of-i{code}",
                            posted_at=posted, posted_precision="time" if posted else "none",
                            description=clean_text(o.get("description") or ""), extra=extra))
        except Exception:
            continue
    return jobs


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    since_param = "_24_HOURS" if ctx.now - ctx.since <= timedelta(hours=24) else "_7_DAYS"
    found: dict[str, Job] = {}
    for kw in cfg.get("searches") or SEARCHES:
        for page in range(1, MAX_PAGES + 1):
            q = {"keyword": kw, "provinceIds": 33, "sinceDate": since_param, "sortBy": "PUBLICATION_DATE"}
            if page > 1:
                q["page"] = page
            resp = http.get(URL + urlencode(q))
            batch = parse(resp.text, ctx.now)
            for job in batch:
                found.setdefault(job.source_id, job)
            nav = _props(resp.text).get("navigation") or {}
            dates = [j.posted_at for j in batch if j.posted_at]
            if not batch or not nav.get("next") or (dates and dates[-1] < ctx.since):
                break
    return list(found.values())
