"""Oracle Recruiting Cloud (Oracle HCM "Candidate Experience" career sites).

feed: {type: oracle, url: "https://fa-xxxx-saasfaprod1.fa.ocs.oraclecloud.com", site: CX_1001}
      (the url and site number are in the career site address: .../hcmUI/CandidateExperience/<lang>/sites/<site>/)
      optional: countries, search

GET {url}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations
    &finder=findReqs;siteNumber=<site>,limit=25,offset=N,sortBy=POSTING_DATES_DESC[,keyword=<search>]
Newest first, with posting date, location and a short description; paging stops once postings are older than a week.
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from sources.base import TZ, Context, Http, Job, SourceError, parse_iso

from . import _common as C

TYPE = "oracle"
PAGE = 25


def _site(feed: dict) -> tuple[str, str]:
    url = (feed.get("url") or "").rstrip("/")
    site = feed.get("site") or ""
    if "/hcmUI/" in url:                                    # a full career-site address was given
        import re
        m = re.search(r"/sites/([^/]+)", url)
        site = site or (m.group(1) if m else "")
        url = url.split("/hcmUI/")[0]
    if not url or not site:
        raise SourceError("oracle feed needs url and site (e.g. CX_1)")
    return url, site


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    url, site = _site(feed)
    out = []
    items = (payload or {}).get("items") or []
    reqs = items[0].get("requisitionList", []) if items else []
    for r in reqs:
        iso = (r.get("PrimaryLocationCountry") or "").upper()
        locs = [r.get("PrimaryLocation") or ""] + [s.get("Name", "") for s in r.get("secondaryLocations") or []]
        hits = [l for l in locs if l and C.country_of(l) in countries]
        if iso not in countries and not hits:
            continue
        location = hits[0] if hits else C.with_country(locs[0], iso)
        posted = parse_iso(r.get("PostedDate"))
        job_url = f"{url}/hcmUI/CandidateExperience/en/sites/{site}/job/{r.get('Id')}"
        out.append(C.make_job(feed, posting_id=str(r.get("Id")), title=r.get("Title") or "", location=location,
                              url=job_url, posted_at=posted, precision="day" if posted else "none",
                              description=C.html_text(r.get("ShortDescriptionStr") or ""), apply_url=job_url))
    return out


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    url, site = _site(feed)
    keyword = f",keyword={quote(feed['search'])}" if feed.get("search") else ""
    jobs: list[Job] = []
    for offset in range(0, C.MAX_POSTINGS, PAGE):
        api = (f"{url}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
               f"&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit={PAGE},"
               f"offset={offset},sortBy=POSTING_DATES_DESC{keyword}")
        data = http.get(api, headers={"Accept": "application/json"}, retries=1).json()
        items = data.get("items") or []
        reqs = items[0].get("requisitionList", []) if items else []
        jobs.extend(parse(data, feed, ctx.now))
        dates = [parse_iso(r.get("PostedDate")) for r in reqs if r.get("PostedDate")]
        if len(reqs) < PAGE or (dates and not C.is_recent(min(dates), ctx.now, C.OLD_DAYS)):
            break
    return jobs
