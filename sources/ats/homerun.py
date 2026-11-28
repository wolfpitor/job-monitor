"""Homerun job feed (Atom).

feed: {type: homerun, slug: ask-phill}        optional: url (feed URL instead of https://feed.homerun.co/{slug}),
      location (used when a posting names no location, e.g. "Amsterdam, Netherlands"), countries

GET https://feed.homerun.co/{slug}
<feed><entry><title/><link href="public posting"/><id>job_x</id><description type=html/><department/>
  <location><name>Amsterdam</name></location><type/><salary_indication/><updated>2026-05-11 06:21:38</updated><summary/><content/></entry>...</feed>
An empty <location> falls back to `location` from the feed config. <updated> is the last edit,
not the publication date, so jobs carry no posted_at (the runner treats them as undated: first seen = new);
<updated> is kept in extra.
"""
from __future__ import annotations

from datetime import datetime

from lxml import etree

from sources.base import Context, Http, Job

from . import _common as C

TYPE = "homerun"
ATOM = "{http://www.w3.org/2005/Atom}"


def _t(el, name: str) -> str:
    x = el.find(ATOM + name)
    if x is None:
        x = el.find(name)
    if x is None:
        return ""
    if len(x):                                   # <location><name>Amsterdam</name></location>
        return ", ".join(t.strip() for t in x.itertext() if t.strip())
    return (x.text or "").strip()


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    data = payload.encode() if isinstance(payload, str) else payload
    root = etree.fromstring(data, parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    out = []
    if root is None:
        return out
    for e in root.iter(ATOM + "entry"):
        loc = _t(e, "location") or str(feed.get("location") or "")
        iso = C.country_of(loc)
        if iso not in countries:
            continue
        link = e.find(ATOM + "link")
        url = link.get("href", "") if link is not None else ""
        pid = _t(e, "id") or url.rstrip("/").rsplit("/", 1)[-1]
        desc = _t(e, "description") or _t(e, "content") or _t(e, "summary")
        out.append(C.make_job(feed, posting_id=pid, title=_t(e, "title"), location=C.with_country(loc, iso), url=url,
                              description=C.html_text(desc),
                              extra={"department": _t(e, "department"), "employment": _t(e, "type"),
                                     "updated": _t(e, "updated")}))
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    url = feed.get("url") or f"https://feed.homerun.co/{feed['slug']}"
    return parse(http.get(url).content, feed, ctx.now)
