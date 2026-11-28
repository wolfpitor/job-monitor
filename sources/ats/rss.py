"""Generic job RSS / Atom feed (WordPress vacancy feeds, WP Job Manager, small career sites).

feed: {type: rss, url: "https://careers.g-star.com/jobs/feed/"}
      optional: location (used when nothing better is found, e.g. "Amsterdam, Netherlands"), pages (WordPress
      ?paged=N pages to read, default 3), details (false: never read posting pages), countries

<rss><channel><item><title/><link/><pubDate/><guid/><description/><content:encoded/><category/>
  (WP Job Manager adds <job_listing:location/>, <job_listing:job_type/>, <job_listing:company/>)</item>...
The location comes from a location element of the item, else from the posting page's JSON-LD JobPosting
(jobLocation, also a more exact datePosted; read only for items of the last OLD_DAYS days, at most MAX_DETAILS
per run), else from the title ("... – G-STAR STORE ALMERE"), else from `location`. Items still without a
location in the feed's countries are dropped. WordPress feeds are newest first: paging stops at old items.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from lxml import etree

from sources.base import Context, Http, Job, clean_text, parse_iso

from . import _common as C

TYPE = "rss"
LOC_TAGS = ("location", "job_location", "joblocation", "city", "region", "country")


def _local(tag) -> str:
    return etree.QName(tag).localname.lower() if isinstance(tag, str) else ""


def _date(s: str) -> datetime | None:
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
        if dt and dt.tzinfo:
            return dt
    except (TypeError, ValueError, IndexError):
        pass
    return parse_iso(s) or C.parse_date_text(s)


def _items(data: bytes) -> list[dict]:
    root = etree.fromstring(data, parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    out = []
    if root is None:
        return out
    for it in root.iter():
        if _local(it.tag) not in ("item", "entry"):
            continue
        d: dict = {"categories": [], "locations": []}
        for c in it:
            name, text = _local(c.tag), (c.text or "").strip()
            if name == "link":
                d.setdefault("link", text or c.get("href", ""))
            elif name in ("title", "guid", "id", "pubdate", "published", "date", "updated", "description",
                          "summary", "encoded", "content"):
                d.setdefault(name, text)
            elif name == "category":
                d["categories"].append(text or c.get("term", ""))
            elif name in LOC_TAGS and text:
                d["locations"].append(text)
        out.append(d)
    return out


def _ld_posting(html: str) -> dict | None:
    for m in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html or "", re.S | re.I):
        try:
            d = json.loads(m.strip(), strict=False)
        except ValueError:
            continue
        for x in d if isinstance(d, list) else d.get("@graph") or [d]:
            if isinstance(x, dict) and x.get("@type") == "JobPosting":
                return x
    return None


def _ld_locations(p: dict) -> list[str]:
    locs = p.get("jobLocation") or []
    out = []
    for l in locs if isinstance(locs, list) else [locs]:
        a = (l or {}).get("address") or {} if isinstance(l, dict) else {}
        if isinstance(a, dict):
            c = a.get("addressCountry")
            c = c.get("name", "") if isinstance(c, dict) else c
            out.append(", ".join(str(x) for x in (a.get("addressLocality"), a.get("addressRegion"), c) if x))
    return [x for x in out if x]


def _place_in(text: str) -> str:
    """The longest known place name (configured city alias or bigger city) in a text, title-cased; or ""."""
    t = C._norm(text)
    best = ""
    for place in C._aliases():
        if len(place) > len(best) and C._word_in(place, t):
            best = place
    return best.title()


def _posted(d: dict) -> datetime | None:
    return _date(d.get("pubdate") or d.get("published") or d.get("date") or d.get("updated") or "")


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: feed XML, or a list of {"xml": feed page} with optional "details": {link: posting page HTML}."""
    pages = payload if isinstance(payload, list) else [{"xml": payload}]
    countries = C.feed_countries(feed)
    details: dict = {}
    for p in pages:
        details.update(p.get("details") or {})
    out: dict[str, Job] = {}
    for page in pages:
        data = page.get("xml") or b""
        for d in _items(data.encode() if isinstance(data, str) else data):
            url = d.get("link") or d.get("guid") or ""
            if not url or not d.get("title"):
                continue
            posted = _posted(d)
            precision = "time" if posted and (posted.hour or posted.minute) else "day"
            locs = list(d["locations"])
            ld = _ld_posting(details.get(url, ""))
            if ld:
                locs = locs or _ld_locations(ld)
                lp = parse_iso(ld.get("datePosted")) if "T" in str(ld.get("datePosted") or "") else None
                if lp:
                    posted, precision = lp, "time"
            hits = [l for l in locs if C.country_of(l) in countries]
            location = hits[0] if hits else ""
            if not location and not locs:
                title_iso = C.country_of(d["title"])
                if title_iso in countries:
                    location = C.with_country(_place_in(d["title"]), title_iso)
                elif title_iso is None and feed.get("location") and C.country_of(feed["location"]) in countries:
                    location = feed["location"]
            if not location:
                continue
            iso = C.country_of(location)
            desc = d.get("encoded") or d.get("content") or d.get("description") or d.get("summary") or ""
            if ld and ld.get("description") and len(C.html_text(ld["description"])) > len(C.html_text(desc)):
                desc = ld["description"]
            pid = re.sub(r"^https?://[^/]+", "", d.get("guid") or url).strip("/") or url
            out.setdefault(pid, C.make_job(feed, posting_id=pid, title=clean_text(d["title"]),
                                           location=C.with_country(location, iso), url=url, posted_at=posted,
                                           precision=precision if posted else "none",
                                           description=C.html_text(desc),
                                           extra={"categories": [c for c in d["categories"] if c]}))
    jobs = sorted(out.values(), key=lambda x: x.posted_at.timestamp() if x.posted_at else 0, reverse=True)
    return jobs[:C.MAX_POSTINGS]


def _page_url(url: str, n: int) -> str:
    return url if n == 1 else url + ("&" if "?" in url else "?") + f"paged={n}"


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    url = feed["url"]
    cutoff = ctx.now - timedelta(days=C.OLD_DAYS)
    pages, links = [], []
    for n in range(1, int(feed.get("pages") or 3) + 1):
        try:
            resp = http.get(_page_url(url, n), retries=1 if n > 1 else 2)
        except Exception:
            if n == 1:
                raise
            break                                           # past the last page (WordPress answers 404)
        items = _items(resp.content)
        pages.append({"xml": resp.content})
        if not items:
            break
        dates = [_posted(d) for d in items]
        links += [d.get("link") or "" for d, dt in zip(items, dates) if not d["locations"] and (dt is None or dt >= cutoff)]
        if any(dt is None for dt in dates) or all(dt < cutoff for dt in dates[-3:]):
            break
    details = {}
    if feed.get("details", True):
        for link in list(dict.fromkeys(l for l in links if l))[:C.MAX_DETAILS]:
            try:
                details[link] = http.get(link, retries=1).text
            except Exception as exc:
                ctx.log(f"rss {url}: detail failed: {exc}")
    pages[0]["details"] = details
    return parse(pages, feed, ctx.now)
