"""Personio public XML feed (UNTESTED LIVE: *.jobs.personio.de/.com is blocked in the build sandbox).

feed: {type: personio, url: "https://xyz.jobs.personio.de"}      optional: countries, language (default "en")

GET {url}/xml?language=en
<workzag-jobs><position><id/><subcompany/><office/><additionalOffices><office/></additionalOffices><department/>
  <recruitingCategory/><name/><jobDescriptions><jobDescription><name/><value>HTML</value></jobDescription>...
  <employmentType/><seniority/><schedule/><yearsOfExperience/><occupation/><occupationCategory/><createdAt/>
</position>...</workzag-jobs>
Public posting: {url}/job/{id}. Offices are city names only ("Munich"), so the country is guessed from the
configured city aliases and a list of bigger cities.
"""
from __future__ import annotations

from datetime import datetime

from lxml import etree

from sources.base import Context, Http, Job, clean_text, parse_iso

from . import _common as C

TYPE = "personio"


def _t(el, path: str) -> str:
    x = el.find(path)
    return (x.text or "").strip() if x is not None and x.text else ""


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    base = feed["url"].rstrip("/")
    data = payload.encode() if isinstance(payload, str) else payload
    root = etree.fromstring(data, parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    out = []
    if root is None:
        return out
    for pos in root.iter("position"):
        offices = [_t(pos, "office")] + [(o.text or "").strip() for o in pos.findall("additionalOffices/office")]
        offices = [o for o in dict.fromkeys(offices) if o]
        hits = [o for o in offices if C.country_of(o) in countries]
        if not hits:
            continue
        pid = _t(pos, "id")
        parts = []
        for jd in pos.findall("jobDescriptions/jobDescription"):
            name, value = _t(jd, "name"), _t(jd, "value")
            if value:
                parts.append(f"{name}\n{value}")
        posted = parse_iso(_t(pos, "createdAt"))
        url = f"{base}/job/{pid}"
        out.append(C.make_job(feed, posting_id=pid, title=_t(pos, "name"),
                              location=C.with_country(hits[0], C.country_of(hits[0])), url=url,
                              posted_at=posted, precision="time" if posted else "none",
                              description=C.html_text("<br>".join(parts)),
                              extra={"department": _t(pos, "department"), "seniority": _t(pos, "seniority"),
                                     "employment": _t(pos, "employmentType"), "offices": offices,
                                     "subcompany": clean_text(_t(pos, "subcompany"))}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = feed["url"].rstrip("/")
    lang = feed.get("language") or "en"
    resp = http.get(f"{base}/xml?language={lang}")
    return parse(resp.content, feed, ctx.now)
