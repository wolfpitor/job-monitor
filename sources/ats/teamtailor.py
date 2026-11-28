"""Teamtailor career sites, RSS feed (UNTESTED LIVE: *.teamtailor.com is blocked in the build sandbox).

feed: {type: teamtailor, url: "https://xyz.teamtailor.com"}     optional: countries

GET {url}/jobs.rss
<rss xmlns:tt="https://teamtailor.com/locations"><channel><item>
  <title/><description>HTML</description><pubDate>RFC 822</pubDate><link/><guid/>
  <tt:locations><tt:location><tt:name/><tt:address/><tt:zip/><tt:city/><tt:country/></tt:location></tt:locations>
  <tt:department/><remoteStatus/>
</item></channel></rss>
"""
from __future__ import annotations

from datetime import datetime
from email.utils import parsedate_to_datetime

from lxml import etree

from sources.base import Context, Http, Job, clean_text

from . import _common as C

TYPE = "teamtailor"


def _local(tag) -> str:
    return tag.split("}", 1)[-1] if isinstance(tag, str) else ""


def _child(el, name: str):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _text(el, name: str) -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None and c.text else ""


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    data = payload.encode() if isinstance(payload, str) else payload
    root = etree.fromstring(data, parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    out = []
    if root is None:
        return out
    for item in root.iter("item"):
        locs = []
        lw = _child(item, "locations")
        for l in (lw if lw is not None else []):
            city, country = _text(l, "city"), _text(l, "country")
            locs.append(", ".join(x for x in (city, country) if x) or _text(l, "name"))
        locs = [l for l in locs if l]
        hits = [l for l in locs if C.country_of(l) in countries]
        if not hits:
            continue
        link = _text(item, "link")
        guid = _text(item, "guid") or link
        pid = guid.rstrip("/").rsplit("/", 1)[-1]
        try:
            posted = parsedate_to_datetime(_text(item, "pubDate"))
        except (TypeError, ValueError):
            posted = None
        out.append(C.make_job(feed, posting_id=pid, title=_text(item, "title"),
                              location=C.with_country(hits[0], C.country_of(hits[0])), url=link,
                              posted_at=posted, precision="time" if posted else "none",
                              description=C.html_text(_text(item, "description")),
                              extra={"department": clean_text(_text(item, "department")),
                                     "remote": _text(item, "remoteStatus"), "all_locations": locs}))
    out.sort(key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = feed["url"].rstrip("/")
    return parse(http.get(f"{base}/jobs.rss").content, feed, ctx.now)
