"""Beiersdorf's own job board (NIVEA, Eucerin, La Prairie...), one endpoint for every country.

feed: {type: beiersdorf}        optional: countries

GET https://www.beiersdorf.com/ajax/Jobboard/JobResultAjax?db=web&contextItemId={213FB95D-...}&lang=en&country=<name>
    &count=100&sort=date    -> HTML list: title, function, level, location; newest first; no posting date
"""
from __future__ import annotations

import html as htmlmod
import re
from datetime import datetime
from urllib.parse import quote

from sources.base import Context, Http, Job

from . import _common as C

TYPE = "beiersdorf"
URL = ("https://www.beiersdorf.com/ajax/Jobboard/JobResultAjax?db=web&contextItemId=%7B213FB95D-4545-426C-9F6A-"
       "7CD5753A00EA%7D&lang=en&country={country}&count=100&sort=date")


def parse(payload: str, feed: dict, now: datetime) -> list[Job]:
    countries = C.feed_countries(feed)
    out = []
    for m in re.finditer(r'<li class="cw-job[^"]*">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', payload or "", re.S):
        url, inner = m.group(1), m.group(2)
        title = re.search(r'cw-job-title">([^<]+)<', inner)
        spans = [htmlmod.unescape(s).strip() for s in re.findall(r"<span>([^<]*)</span>", inner)]
        location = next((s for s in spans if "," in s and C.country_of(s)), spans[2] if len(spans) > 2 else "")
        if not title or C.country_of(location) not in countries:
            continue
        out.append(C.make_job(feed, posting_id=url.rstrip("/").rsplit("/", 1)[-1],
                              title=htmlmod.unescape(title.group(1)).strip(), location=location, url=url,
                              apply_url=url, extra={"function": spans[0] if spans else "",
                                                    "level": spans[1] if len(spans) > 1 else ""}))
    return out


def fetch(http: Http, feed: dict, ctx: Context) -> list[Job]:
    jobs: list[Job] = []
    for iso in C.feed_countries(feed):
        page = http.get(URL.format(country=quote(C.COUNTRY_EN.get(iso, iso))), retries=1).text
        jobs.extend(parse(page, feed, ctx.now))
    return jobs
