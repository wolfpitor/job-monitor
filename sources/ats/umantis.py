"""Haufe umantis recruiting job lists (*.umantis.com, server-rendered).

feed: {type: umantis, url: "https://recruitingapp-5384.de.umantis.com/Jobs/1?lang=ger"}
      optional: country (ISO for locations naming an unknown town only, default "DE": umantis lists show bare
      branch names such as "Filiale Wildau"; known foreign places such as "Zürich" never get it), countries

GET {url}: table.tableaslist with one td.tableaslist_cell per job; the cell holds the location/branch text
("Zentrale München"), a.HSTableLinkSubTitle[href="/Vacancies/{id}/Description/1"] (title) and "| Label: value"
fields (Stellennummer, Art, Befristung). Which spans hold what is configured per customer, so the location is the
first text that is neither the title nor a "|" field. No dates: jobs are undated (first-seen snapshot). Only the
first list page is read (25 jobs per page by default).
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, clean_text

from . import _common as C
from .softgarden import guess_country

TYPE = "umantis"


def _rows(html: str) -> list[dict]:
    soup = BeautifulSoup(html or "", "lxml")
    rows, seen = [], set()
    for a in soup.select("a[href*='/Vacancies/'][href*='/Description/']"):
        m = re.search(r"/Vacancies/(\d+)/Description", a["href"])
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        cell = a.find_parent(class_="tableaslist_cell") or a.find_parent("td") or a.parent
        title = a.get_text(" ", strip=True)
        texts, fields = [], {}
        for sp in cell.select("span"):
            if sp.find("span"):
                continue
            t = clean_text(sp.get_text(" ", strip=True))
            if not t or t == title or sp.find("a"):
                continue
            if t.startswith("|"):
                k, _, v = t.strip("| ").partition(":")
                fields[k.strip()] = v.strip()
            else:
                texts.append(t)
        rows.append({"id": m.group(1), "title": title, "href": a["href"], "location": texts[0] if texts else "",
                     "fields": fields})
    return rows


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    html = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
    out = []
    for r in _rows(html):
        loc = r["location"]
        iso = guess_country(loc, str(feed.get("country") or "DE"))
        if iso not in countries:
            continue
        url = urljoin(feed["url"], r["href"])
        out.append(C.make_job(feed, posting_id=r["id"], title=r["title"], location=C.with_country(loc, iso), url=url,
                              apply_url=url, extra={"fields": r["fields"]}))
    return out[:C.MAX_POSTINGS]


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    return parse(http.get(feed["url"]).text, feed, ctx.now)
