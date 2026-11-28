"""SAP SuccessFactors Recruiting Marketing (RMK) career sites (server-rendered search pages).

feed: {type: successfactors, url: "https://theheinekencompany-rmk.jobs.hr.cloud.sap"}
      optional: search (q=), countries, locationsearch (list of strings used instead of the country names)

GET {url}/search/?q=&locationsearch=Hungary&sortColumn=referencedate&sortDirection=desc&startrow=N
Rows: tr.data-row with a.jobTitle-link, span.jobLocation ("Budapest, HU" / "Sopron, GS, HU, 9400"), span.jobDate.
The list is sorted by date, so paging stops at results older than ~7 days. "locationsearch" is a text match, so
results are re-checked locally against the country. Detail pages (span.jobdescription) are read for jobs dated
today/yesterday only.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, clean_text

from . import _common as C

TYPE = "successfactors"


def _rows(html: str):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for tr in soup.select("tr.data-row"):
        a = tr.select_one("a.jobTitle-link")
        if not a or not a.get("href"):
            continue
        loc = tr.select_one("td.colLocation .jobLocation") or tr.select_one(".jobLocation")
        dt = tr.select_one("td.colDate .jobDate") or tr.select_one(".jobDate")
        out.append({"title": a.get_text(" ", strip=True), "href": a["href"],
                    "location": loc.get_text(" ", strip=True) if loc else "",
                    "date": dt.get_text(" ", strip=True) if dt else ""})
    total = None
    lab = soup.select_one(".paginationLabel")
    if lab:
        import re
        m = re.search(r"of\s+([\d.,]+)", lab.get_text(" ", strip=True))
        if m:
            total = int(re.sub(r"\D", "", m.group(1)))
    return out, total


def _pid(href: str) -> str:
    parts = [p for p in href.split("?")[0].split("/") if p]
    return parts[-1] if parts else href


def parse(payload, feed: dict, now: datetime) -> list[Job]:
    """payload: search-page HTML, or a list of {"html": ..., "country": ISO} pages; optional "details": {href: html}."""
    pages = payload if isinstance(payload, list) else [{"html": payload}]
    countries = C.feed_countries(feed)
    base = feed["url"].rstrip("/") + "/"
    details: dict = {}
    for p in pages:
        details.update(p.get("details") or {})
    out: dict[str, Job] = {}
    for page in pages:
        rows, _ = _rows(page.get("html") or "")
        for r in rows:
            iso = C.country_of(r["location"])
            if iso not in countries:
                hint = page.get("country")
                if iso is None and hint in countries and "more" in r["location"]:   # "Warszawa, PL+3 more…"
                    iso = hint
                else:
                    continue
            pid = _pid(r["href"])
            url = urljoin(base, r["href"])
            posted = C.parse_date_text(r["date"])
            desc = ""
            if r["href"] in details:
                soup = BeautifulSoup(details[r["href"]], "lxml")
                el = soup.select_one("span.jobdescription") or soup.select_one("[itemprop=description]") \
                    or soup.select_one(".job .jobDisplay") or soup.select_one(".jobDisplay")
                desc = clean_text(str(el), C.DESC_LIMIT) if el else ""
            out.setdefault(pid, C.make_job(feed, posting_id=pid, title=r["title"],
                                           location=C.with_country(r["location"], iso), url=url, posted_at=posted,
                                           precision="day" if posted else "none", description=desc))
    return list(out.values())


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    base = feed["url"].rstrip("/")
    countries = C.feed_countries(feed)
    searches = [(s, None) for s in feed.get("locationsearch") or []] or [(C.COUNTRY_EN[c], c) for c in countries]
    q = quote(feed.get("search") or "")
    pages, seen = [], 0
    cutoff = ctx.now - timedelta(days=C.OLD_DAYS)
    for loc, iso in searches:
        start = 0
        while seen < C.MAX_POSTINGS:
            url = (f"{base}/search/?q={q}&locationsearch={quote(loc)}&sortColumn=referencedate"
                   f"&sortDirection=desc&startrow={start}")
            html = http.get(url).text
            rows, total = _rows(html)
            pages.append({"html": html, "country": iso})
            seen += len(rows)
            start += len(rows)
            dates = [C.parse_date_text(r["date"]) for r in rows]
            if not rows or (total is not None and start >= total):
                break
            if dates and all(d is not None and d < cutoff for d in dates[-3:]):
                break                                   # sorted by date: the rest is older
    # descriptions for today/yesterday
    details, want = {}, []
    for p in pages:
        rows, _ = _rows(p["html"])
        for r in rows:
            if C.country_of(r["location"]) in countries and C.is_recent(C.parse_date_text(r["date"]), ctx.now, 2):
                want.append(r["href"])
    for href in list(dict.fromkeys(want))[:C.MAX_DETAILS]:
        try:
            details[href] = http.get(urljoin(base + "/", href)).text
        except Exception as exc:
            ctx.log(f"successfactors {base}: detail failed: {exc}")
    if pages:
        pages[0]["details"] = details
    return parse(pages, feed, ctx.now)
