"""Avature career portals (server-rendered).

feed: {type: avature, url: "https://careers.mccann.com/en_US/careersmccann"}     optional: countries, search

List:  GET {url}/SearchJobs/?jobOffset=N   (cards: <article class="article--result"> with a link to .../JobDetail/<slug>/<id>
       and a subtitle "McCann  •  Stockholm,  Sweden")
Dates: GET {url}/SearchJobs/feed/          (RSS: link -> pubDate; not every portal has it, and it may hold only the
       latest items). Postings without an RSS date get the date they were first seen (ctx.state), precision "day".
Detail pages (description) are read only for postings new since the last run / dated today or yesterday.
"""
from __future__ import annotations

import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from sources.base import TZ, Context, Http, Job, clean_text

from . import _common as C

TYPE = "avature"
ID_RE = re.compile(r"/(?:JobDetail|ProjectDetail)/(?:[^/?#]*/)?(\d+)")


def _card_of(a):
    node = a
    for _ in range(8):
        node = node.parent
        if node is None:
            return a.parent
        cls = " ".join(node.get("class") or [])
        if node.name in ("article", "li", "tr") or re.search(r"result|job-?item|list__item", cls, re.I):
            return node
    return a.parent


def parse_list(html: str, base: str) -> tuple[list[dict], int | None]:
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.select('a[href*="JobDetail"], a[href*="ProjectDetail"]'):
        m = ID_RE.search(a["href"])
        if not m or m.group(1) in seen:
            continue
        title = a.get_text(" ", strip=True)
        if not title or title.lower() in ("apply", "apply now", "more", "read more", "view job"):
            continue
        seen.add(m.group(1))
        card = _card_of(a)
        loc_el = card.select_one('[class*="location" i]') if card else None
        if loc_el is None and card:
            loc_el = card.select_one('[class*="subtitle"] h6, [class*="subtitle"]:not([class*="ID"])')
        location = loc_el.get_text(" ", strip=True) if loc_el else ""
        location = re.sub(r"\s+", " ", location.split("•")[-1]).strip()
        teaser = card.select_one('[class*="description"]') if card else None
        posted = None                                   # some portals print "Date posted: 27-Nov-2026" on the card
        date_el = card.select_one('[class*="postedDate" i], [class*="posted-date" i]') if card else None
        if date_el is not None:
            text = re.sub(r"(?i)^.*?posted:?\s*", "", date_el.get_text(" ", strip=True))
            posted = C.parse_date_text(text)
            if posted is None:
                try:
                    posted = datetime.strptime(text.strip(), "%d-%b-%Y").replace(tzinfo=TZ)
                except ValueError:
                    posted = None
        out.append({"id": m.group(1), "title": title, "url": urljoin(base + "/", a["href"]), "location": location,
                    "teaser": teaser.get_text(" ", strip=True) if teaser else "", "posted": posted})
    total = None
    m = re.search(r"(\d+)\s+(?:results|jobs|offers|vacantes|ofertas)", soup.get_text(" ", strip=True), re.I)
    if m:
        total = int(m.group(1))
    return out, total


def parse_feed(xml: str) -> dict[str, datetime]:
    out = {}
    for item in re.findall(r"<item>(.*?)</item>", xml or "", re.S):
        link = re.search(r"<link>(.*?)</link>", item, re.S)
        pub = re.search(r"<pubDate>(.*?)</pubDate>", item, re.S)
        m = ID_RE.search(link.group(1)) if link else None
        if m and pub:
            try:
                out[m.group(1)] = parsedate_to_datetime(pub.group(1).strip())
            except (TypeError, ValueError):
                pass
    return out


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: {"pages": [html, ...], "feed": rss_xml, "details": {id: html}, "first_seen": {id: iso}}
    (a plain HTML string is accepted as one page)."""
    if isinstance(payload, str):
        payload = {"pages": [payload]}
    base = feed["url"].rstrip("/")
    countries = C.feed_countries(feed)
    dates = parse_feed(payload.get("feed") or "")
    first_seen = payload.get("first_seen") or {}
    details = payload.get("details") or {}
    out: dict[str, Job] = {}
    for html in payload.get("pages") or []:
        cards, _ = parse_list(html, base)
        for c in cards:
            iso = C.country_of(c["location"])
            if iso not in countries:
                continue
            posted, prec = dates.get(c["id"]) or c.get("posted"), "day"
            if posted is None and first_seen.get(c["id"]):
                posted = datetime.fromisoformat(first_seen[c["id"]])
            if posted is None:
                prec = "none"
            desc = c["teaser"]
            if c["id"] in details:
                soup = BeautifulSoup(details[c["id"]], "lxml")
                for bad in soup.select("script, style, nav, header, footer, form"):
                    bad.decompose()
                el = (soup.select_one('[class*="job-description" i]') or soup.select_one("article")
                      or soup.select_one("main") or soup.body)
                if el:
                    desc = clean_text(str(el), C.DESC_LIMIT)
            out.setdefault(c["id"], C.make_job(feed, posting_id=c["id"], title=c["title"],
                                               location=C.with_country(c["location"], iso), url=c["url"],
                                               posted_at=posted, precision=prec, description=desc,
                                               extra={"date_source": "rss" if c["id"] in dates else
                                                      ("first_seen" if posted else "")}))
    return list(out.values())


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = feed["url"].rstrip("/")
    countries = C.feed_countries(feed)
    pages, ids, offset = [], [], 0
    extra = "&search=" + quote(feed["search"]) if feed.get("search") else ""
    while len(ids) < C.MAX_POSTINGS:
        # "job" portals page with jobOffset, "project" portals (e.g. Coca-Cola HBC) with projectOffset; Avature
        # ignores the parameters it does not use, so both are sent.
        html = http.get(f"{base}/SearchJobs/?jobRecordsPerPage=50&jobOffset={offset}"
                        f"&projectRecordsPerPage=50&projectOffset={offset}{extra}").text
        cards, _ = parse_list(html, base)
        new = [c for c in cards if c["id"] not in ids]
        if not new:
            break
        pages.append(html)
        ids += [c["id"] for c in new]
        offset += len(cards)
    rss = ""
    try:
        rss = http.get(f"{base}/SearchJobs/feed/", retries=0).text
    except Exception as exc:
        ctx.log(f"avature {base}: no RSS feed ({exc})")
    dates = parse_feed(rss)
    store = C.seen_store(ctx, feed)
    new_ids = C.first_seen_dates(store, ids, ctx.now)
    C.prune_seen(store, ctx.now)
    first_seen = {i: store[i] for i in ids if i in store and new_ids.get(i)}
    # details for in-country postings that are new or dated today/yesterday
    want = []
    for html in pages:
        for c in parse_list(html, base)[0]:
            if C.country_of(c["location"]) in countries and (new_ids.get(c["id"]) or
                                                              C.is_recent(dates.get(c["id"]), ctx.now, 2)):
                want.append(c)
    details = {}
    for c in want[:C.MAX_DETAILS]:
        try:
            details[c["id"]] = http.get(c["url"]).text
        except Exception as exc:
            ctx.log(f"avature {base}: detail {c['id']} failed: {exc}")
    return parse({"pages": pages, "feed": rss, "details": details, "first_seen": first_seen}, feed, ctx.now)
