"""Company career-site adapters, one module per applicant tracking system (ATS).

Each module exposes
    TYPE = "workday"
    parse(payload, feed, now) -> list[Job]     # pure, unit-tested on tests/fixtures/ats/
    fetch(http, feed, ctx) -> list[Job]        # network

`feed` is a company's `feed:` dict from companies.yaml (e.g. {type: workday, url: ...}); fetch_company() adds
`_company_name`, `_company_id` and `_countries` (the configured cities' countries) before calling the adapter.
Adapters return only jobs in those countries, with Job.location holding the full location text; the runner does the
exact city match.
"""
from __future__ import annotations

from sources.base import Context, Http, Job

from . import (_common, ashby, avature, beiersdorf, greenhouse, hibob, homerun, jibe, join, lever, oracle, personio,
               phenom, pinpoint, radancy, recruitee, rss, smartrecruiters, softgarden, successfactors, teamtailor,
               umantis, workable, workday)

ADAPTERS = {m.TYPE: m for m in (workday, smartrecruiters, greenhouse, lever, ashby, personio, recruitee, workable,
                                join, teamtailor, successfactors, avature, radancy, phenom, oracle, jibe, beiersdorf,
                                softgarden, homerun, pinpoint, rss, hibob, umantis)}


def company_feeds(company: dict) -> list[dict]:
    feeds = []
    if isinstance(company.get("feed"), dict):
        feeds.append(company["feed"])
    for f in company.get("feeds") or []:
        if isinstance(f, dict):
            feeds.append(f)
    return feeds


def fetch_company(http: Http, company: dict, ctx: Context) -> list[Job]:
    """All jobs from a company's feed(s). Raises if every feed failed; a failing feed among several is logged."""
    _common.configure(ctx.config)
    countries = _common.countries_from_config(ctx.config)
    jobs: list[Job] = []
    errors: list[str] = []
    feeds = company_feeds(company)
    for feed in feeds:
        mod = ADAPTERS.get(str(feed.get("type", "")).lower())
        if mod is None:
            errors.append(f"unknown feed type {feed.get('type')!r}")
            continue
        f = dict(feed)
        f["type"] = mod.TYPE
        f["_company_name"] = company.get("name", "")
        f["_company_id"] = company.get("id", "")
        f.setdefault("_countries", countries)
        try:
            got = mod.fetch(http, f, ctx)
        except Exception as exc:
            if len(feeds) == 1:
                raise
            errors.append(f"{mod.TYPE}: {exc}")
            ctx.log(f"ats {company.get('id')}: {mod.TYPE} feed failed: {exc}")
            continue
        for j in got:
            j.company_key = company.get("id", "")
            j.company = j.company or company.get("name", "")
        jobs += got
    if errors and not jobs and len(errors) == len(feeds):
        raise RuntimeError(f"{company.get('id')}: " + "; ".join(errors))
    seen, out = set(), []
    for j in jobs:
        if j.uid not in seen:
            seen.add(j.uid)
            out.append(j)
    return out

# Adapters for single employers' own career sites (added separately to keep the list above easy to merge).
from . import dm, douglas, henkel  # noqa: E402

ADAPTERS.update({m.TYPE: m for m in (henkel, douglas, dm)})
