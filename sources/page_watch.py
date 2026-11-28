"""Careers-page watcher for companies without a job feed (mostly boutique agencies).

For every company in companies.yaml with a `watch:` URL, the page is fetched and compared with the previous run:
- new links that look like job postings become jobs (title = link text);
- if the page has no job-like links at all, a changed page text gives one "careers page changed" note.
The first time a page is seen it is only recorded.
"""
from __future__ import annotations

import hashlib
import re

from bs4 import BeautifulSoup

from sources.base import Context, Http, Job, SourceError, absolute

NAME = "Careers pages"
JOB_HREF = re.compile(r"/(jobs?|careers?|karrier|karriere|allas|allasok|stellen|stelle|vacatures?|vacancies|vacancy|"
                      r"empleo|ofertas?|vagas?|position|positions|opening|openings|join-us|work-with-us)(/|-|$|\?)", re.I)
JOB_TEXT = re.compile(r"manager|specialist|coordinator|executive|assistant|junior|account|marketing|brand|pr\b|"
                      r"event|project|referent|berater|trainee|munkatárs|asszisztens|koordinátor|menedzser|"
                      r"ejecutiv|coordinador|gestor|técnico|assistente|consultant|associate|producer|strateg", re.I)
NAV_TEXT = re.compile(r"^(jobs?|careers?|karrier|karriere|all jobs|open positions|apply|bewerben|more|read more|"
                      r"tovább|mehr|ver más|saber mais|vacatures)$", re.I)


def job_links(html: str, base: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        t.decompose()
    out = {}
    for a in soup.find_all("a", href=True):
        text = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        href = absolute(a["href"], base)
        if not (8 <= len(text) <= 120) or NAV_TEXT.match(text):
            continue
        if JOB_HREF.search(href) and JOB_TEXT.search(text) and href.rstrip("/") != base.rstrip("/"):
            out.setdefault(href.split("#")[0], text)
    return [(text, href) for href, text in out.items()]


def page_hash(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript", "header", "footer", "nav", "form", "svg"]):
        t.decompose()
    text = re.sub(r"\d+", "", soup.get_text(" ", strip=True).lower())
    text = re.sub(r"\s+", " ", text)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def fetch(ctx: Context, http: Http) -> list[Job]:
    store = ctx.state.setdefault("page_watch", {})
    jobs: list[Job] = []
    errors = []
    watched = [c for c in ctx.companies if c.get("watch")]
    for c in watched:
        urls = c["watch"] if isinstance(c["watch"], list) else [c["watch"]]
        city = next((x for x in ctx.config["cities"] if x["key"] == c["city"]), None)
        for url in urls:
            key = f"{c['id']}|{url}"
            try:
                resp = http.get(url, headers={"Accept-Language": "en-US,en;q=0.8"}, retries=1)
            except SourceError as exc:
                errors.append(f"{c['name']}: {exc}")
                continue
            links = job_links(resp.text, url)
            h = page_hash(resp.text)
            prev = store.get(key)
            store[key] = {"links": sorted(href for _, href in links), "hash": h}
            if prev is None:
                continue                       # first visit: just remember
            old = set(prev.get("links", []))
            for text, href in links:
                if href not in old:
                    j = Job(source=NAME, source_id=hashlib.sha1(href.encode()).hexdigest()[:12], title=text,
                            company=c["name"], location=city["name"] if city else "", url=href,
                            posted_at=ctx.now, posted_precision="none", company_key=c["id"])
                    j.extra.update(search_city=c["city"], from_feed=True, watch=True)
                    jobs.append(j)
            if not links and not old and prev.get("hash") and prev["hash"] != h:
                j = Job(source=NAME, source_id=f"{c['id']}-{h}", title="Careers page changed: have a look",
                        company=c["name"], location=city["name"] if city else "", url=url,
                        posted_at=ctx.now, posted_precision="none", company_key=c["id"])
                j.extra.update(search_city=c["city"], from_feed=True, watch=True, page_changed=True)
                jobs.append(j)
    if errors:
        ctx.log(f"[page watch] {len(errors)} pages failed, e.g. {errors[0][:150]}")
        if len(errors) == sum(len(c['watch']) if isinstance(c['watch'], list) else 1 for c in watched) and watched:
            raise SourceError(f"all {len(errors)} watched pages failed: {errors[0][:120]}")
    return jobs
