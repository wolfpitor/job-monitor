"""dm drogerie markt job portals (dm-jobs.hu and the same software in other countries).

feed: {type: dm, url: "https://www.dm-jobs.hu", country: hu}
GET {url}/api/job/search?q=*&perPage=100&country=<cc>&page=N -> {"count", "jobs": [{jobId, title, category,
     addresses: [{city}], jobInviteUrl, workHours, jobType}]}
No posting date: a job counts as new when it was not listed the day before.
"""
from __future__ import annotations

from datetime import datetime

from sources.base import Context, Http, Job

from . import _common as C

TYPE = "dm"


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    iso = (feed.get("country") or "hu").upper()
    if iso not in C.feed_countries(feed):
        return []
    out = []
    for r in (payload or {}).get("jobs") or []:
        city = ((r.get("addresses") or [{}])[0] or {}).get("city") or ""
        url = r.get("jobInviteUrl") or ""
        out.append(C.make_job(feed, posting_id=str(r.get("jobId")), title=r.get("title") or "",
                              location=C.with_country(city, iso), url=url, apply_url=url,
                              extra={"category": r.get("category", ""), "hours": r.get("workHours", "")}))
    return out


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = (feed.get("url") or "https://www.dm-jobs.hu").rstrip("/")
    cc = (feed.get("country") or "hu").lower()
    jobs: list[Job] = []
    for page in range(1, 6):
        data = http.get(f"{base}/api/job/search?q=*&perPage=100&country={cc}&page={page}",
                        headers={"Accept": "application/json"}, retries=1).json()
        jobs.extend(parse(data, feed, ctx.now))
        if len(data.get("jobs") or []) < 100:
            break
    return jobs
