"""Workday career sites through the public CXS JSON API.

feed: {type: workday, url: "https://mdlz.wd3.myworkdayjobs.com/External"}
      optional: search (searchText), locations (list of Workday location facet ids, used instead of country facets),
                countries (ISO codes, default: the configured cities' countries)

List:    POST {host}/wday/cxs/{tenant}/{site}/jobs  {"appliedFacets": {...}, "limit": 20, "offset": N, "searchText": ""}
Detail:  GET  {host}/wday/cxs/{tenant}/{site}{externalPath}

The list is NOT reliably sorted by date once facets are applied, so every page of the (country-filtered) result is
read, up to MAX_POSTINGS per company. "postedOn" is relative ("Posted Today", "Posted 3 Days Ago", "Posted 30+ Days
Ago") and only day-precise; the detail's "startDate" is the real posting date.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from sources.base import Context, Http, Job, parse_iso, relative_age

from . import _common as C

TYPE = "workday"
PAGE = 20
HEADERS = {"Accept": "application/json", "Content-Type": "application/json", "Accept-Language": "en-US"}


def split_url(url: str) -> tuple[str, str, str]:
    """'https://mdlz.wd3.myworkdayjobs.com/en-US/External/' -> (host, tenant, site)."""
    p = urlparse(url.strip())
    host = f"{p.scheme or 'https'}://{p.netloc}"
    parts = [x for x in p.path.split("/") if x]
    parts = [x for x in parts if not re.fullmatch(r"[a-z]{2}(-[A-Z]{2})?", x)]   # drop locale segment
    if parts and parts[0] == "recruiting" and len(parts) >= 3:                    # wd3.myworkdaysite.com/recruiting/{tenant}/{site}
        return host, parts[1], parts[2]
    site = parts[0] if parts else ""
    tenant = p.netloc.split(".")[0]
    return host, tenant, site


def posted_from_text(text: str, now: datetime) -> tuple[datetime | None, str]:
    dt, prec = relative_age(text or "", now)
    return dt, ("day" if dt else "none")


def _walk_facets(facets: list, out: list) -> None:
    for f in facets or []:
        vals = f.get("values") or []
        if vals and isinstance(vals[0], dict) and "facetParameter" in vals[0]:
            _walk_facets(vals, out)
        else:
            out.append(f)


def country_facets(listing: dict, countries: list[str]) -> tuple[str | None, dict[str, list[str]]]:
    """Find the country facet in a first-page response: (facetParameter, {ISO: [value ids]})."""
    flat: list = []
    _walk_facets(listing.get("facets") or [], flat)
    for f in flat:
        param = f.get("facetParameter") or ""
        desc = (f.get("descriptor") or "").lower()
        if "country" in param.lower() or desc.startswith("country"):
            found: dict[str, list[str]] = {}
            for v in f.get("values") or []:
                iso = C.country_of(v.get("descriptor") or "")
                if iso in countries and v.get("id"):
                    found.setdefault(iso, []).append(v["id"])
            return param, found
    return None, {}


def location_facets(listing: dict, countries: list[str]) -> tuple[str | None, dict[str, list[str]]]:
    """Fallback when there is no country facet: location values (cities/sites) that resolve to a target country."""
    flat: list = []
    _walk_facets(listing.get("facets") or [], flat)
    for f in flat:
        param = f.get("facetParameter") or ""
        if "location" not in param.lower() and "location" not in (f.get("descriptor") or "").lower():
            continue
        found: dict[str, list[str]] = {}
        for v in f.get("values") or []:
            iso = C.country_of(v.get("descriptor") or "")
            if iso in countries and v.get("id"):
                found.setdefault(iso, []).append(v["id"])
        if found:
            return param, found
    return None, {}


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: one CXS list response, or a list of them. Each may carry "_country" (ISO, when it came from a
    country-faceted query) and "_details" ({externalPath: detail response})."""
    pages = payload if isinstance(payload, list) else [payload]
    host, tenant, site = split_url(feed["url"])
    countries = C.feed_countries(feed)
    details: dict = {}
    for page in pages:
        details.update(page.get("_details") or {})
    jobs: dict[str, Job] = {}
    for page in pages:
        iso_hint = page.get("_country")
        filtered = bool(page.get("_filtered"))
        for p in page.get("jobPostings") or []:
            path = p.get("externalPath") or ""
            if not path:
                continue
            title = p.get("title") or ""
            loc = p.get("locationsText") or ""
            posted, prec = posted_from_text(p.get("postedOn") or "", now)
            description = ""
            hint = iso_hint
            d = (details.get(path) or {}).get("jobPostingInfo") or {}
            if d:
                locs = [x for x in [d.get("location") or ""] + list(d.get("additionalLocations") or []) if x]
                if locs:
                    # in-country locations first, so the runner's city match sees them
                    locs.sort(key=lambda x: 0 if C.country_of(x) in countries else 1)
                    loc = "; ".join(locs)
                cc = ((d.get("jobRequisitionLocation") or {}).get("country") or {}).get("alpha2Code")
                hint = hint or (cc if cc in countries else None)
                sd = parse_iso(d.get("startDate"))
                if sd:
                    posted, prec = sd, "day"
                description = C.html_text(d.get("jobDescription"))
                title = d.get("title") or title
            iso = C.country_of(loc.split(";")[0])
            if iso not in countries:
                if iso is None and hint in countries:
                    iso = hint
                elif not (iso is None and filtered):
                    continue
            location = C.with_country(loc, iso) if iso and ";" not in loc else loc
            pid = (p.get("bulletFields") or [""])[0] or path.rsplit("_", 1)[-1]
            url = f"{host}/{site}{path}"
            jobs.setdefault(pid, C.make_job(feed, posting_id=pid, title=title, location=location, url=url,
                                            posted_at=posted, precision=prec, description=description,
                                            extra={"posted_text": p.get("postedOn") or ""}))
    return list(jobs.values())


def _post(http: Http, api: str, facets: dict, offset: int, search: str) -> dict:
    body = {"appliedFacets": facets, "limit": PAGE, "offset": offset, "searchText": search}
    return http.post(api, json=body, headers=HEADERS).json()


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    host, tenant, site = split_url(feed["url"])
    api = f"{host}/wday/cxs/{tenant}/{site}/jobs"
    search = feed.get("search") or ""
    countries = C.feed_countries(feed)
    first = _post(http, api, {}, 0, search)

    queries: list[tuple[str | None, dict, bool]] = []      # (iso hint, appliedFacets, filtered)
    if feed.get("locations"):
        queries.append((None, {"locations": list(feed["locations"])}, True))
    else:
        param, by_iso = country_facets(first, countries)
        if param and by_iso:
            queries += [(iso, {param: ids}, True) for iso, ids in by_iso.items()]
        elif param:
            queries = []                                  # country facet exists, no target country has jobs
        else:
            lparam, lby = location_facets(first, countries)
            if lparam:
                queries += [(iso, {lparam: ids}, True) for iso, ids in lby.items()]
            else:
                queries.append((None, {}, False))         # no usable facet: read everything, filter locally

    pages: list[dict] = []
    seen = 0
    for iso, facets, filtered in queries:
        offset, total = 0, None
        while seen < C.MAX_POSTINGS:
            page = first if (not facets and offset == 0) else _post(http, api, facets, offset, search)
            if total is None:
                total = page.get("total") or 0       # Workday only sends the total on the first page
            posts = page.get("jobPostings") or []
            page = dict(page, _country=iso, _filtered=filtered)
            page.pop("facets", None)
            pages.append(page)
            seen += len(posts)
            offset += PAGE
            if not posts or offset >= total:
                break

    # Details (description, exact date, all locations) only for jobs posted today/yesterday.
    details: dict[str, dict] = {}
    want = []
    for page in pages:
        for p in page.get("jobPostings") or []:
            dt, _ = posted_from_text(p.get("postedOn") or "", ctx.now)
            if dt and C.is_recent(dt, ctx.now, 2) and p.get("externalPath"):
                want.append(p["externalPath"])
    for path in list(dict.fromkeys(want))[:C.MAX_DETAILS]:
        try:
            details[path] = http.get(f"{host}/wday/cxs/{tenant}/{site}{path}", headers=HEADERS).json()
        except Exception as exc:  # one bad detail must not lose the list
            ctx.log(f"workday {tenant}: detail failed {path[:60]}: {exc}")
    if pages:
        pages[0]["_details"] = details
    return parse(pages, feed, ctx.now)
