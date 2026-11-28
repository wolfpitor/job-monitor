"""IamExpat (iamexpat.nl) jobs board, English-language jobs in the Netherlands (Amsterdam).

There is no jobs RSS feed. The list pages are a Next.js app with path filters that the server applies:
/career/jobs-netherlands/amsterdam, /career/jobs-netherlands/marketing-pr-positions,
/career/jobs-netherlands/sales-positions/amsterdam ... (20 newest jobs per page; the whole board is only ~200 jobs).

Each job card (<a class="JobBoardItemCard_cardWrapper...">) gives url, title, category, location and "Posted date
November 18, 2026". The Next.js flight data (self.__next_f.push) carries the full job records (PostedDate timestamp,
company, AboutThisRole text); a card's last URL segment is the record's UUID in flickr base58, which links the two.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime

from bs4 import BeautifulSoup

from sources.base import TZ, Context, Http, Job, clean_text, day_start, from_epoch

NAME = "iamexpat.nl"
CITIES = ["amsterdam"]
# Path filters below /career/jobs-netherlands/ (category and/or location slugs; "" = newest jobs nationwide), not
# free-text keywords: the site has no server-side text search. The city gate drops non-Amsterdam-area jobs later.
SEARCHES = ["", "amsterdam", "marketing-pr-positions", "sales-positions"]
BASE = "https://www.iamexpat.nl"
URL = BASE + "/career/jobs-netherlands/{path}"
_B58 = "123456789abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ"
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}


def _b58_to_uuid(s: str) -> str | None:
    n = 0
    try:
        for c in s:
            n = n * 58 + _B58.index(c)
        return str(uuid.UUID(int=n))
    except (ValueError, OverflowError):
        return None


def _flight_rows(html: str) -> dict[str, str]:
    """Next.js RSC payload -> {row id: row text}. Text rows are 'id:T<hex byte length>,<text>' with no separator."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html, re.S)
    try:
        data = "".join(json.loads(c) for c in chunks).encode("utf-8", "surrogatepass")
    except ValueError:
        return {}
    rows, pos, n = {}, 0, len(data)
    while pos < n:
        colon = data.find(b":", pos)
        if colon < 0:
            break
        rid = data[pos:colon].decode("utf-8", "replace").strip()
        if not re.fullmatch(r"[0-9a-zA-Z]+", rid or "-"):
            nl = data.find(b"\n", pos)
            if nl < 0:
                break
            pos = nl + 1
            continue
        if data[colon + 1:colon + 2] == b"T":
            comma = data.find(b",", colon)
            try:
                ln = int(data[colon + 2:comma], 16)
            except ValueError:
                break
            rows[rid] = data[comma + 1:comma + 1 + ln].decode("utf-8", "replace")
            pos = comma + 1 + ln
        else:
            nl = data.find(b"\n", colon)
            nl = n if nl < 0 else nl
            rows[rid] = data[colon + 1:nl].decode("utf-8", "replace")
            pos = nl + 1
    return rows


def _records(rows: dict[str, str]) -> dict[str, dict]:
    out = {}
    dec = json.JSONDecoder()
    for text in rows.values():
        for m in re.finditer(r'\{"JobTitle":', text):
            try:
                rec, _ = dec.raw_decode(text, m.start())
            except ValueError:
                continue
            if rec.get("id"):
                out[rec["id"]] = rec
    return out


def _resolve(v, rows):
    if isinstance(v, str) and v.startswith("$") and v[1:] in rows:
        return rows[v[1:]]
    return v if isinstance(v, str) else ""


def parse(payload: str, now: datetime) -> list[Job]:
    rows = _flight_rows(payload)
    records = _records(rows)
    soup = BeautifulSoup(payload, "lxml")
    jobs = []
    for a in soup.select('a[class*="JobBoardItemCard_cardWrapper"][href]'):
        try:
            href = a["href"].split("?")[0]
            short = href.rstrip("/").rsplit("/", 1)[-1]
            title_el = a.select_one('span[class*="title"]') or a.find(["h2", "h3"])
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title or not short:
                continue
            info = [d.get_text(" ", strip=True) for d in a.select('div[class*="jobInfoElement"]')]
            img = a.find("img", alt=True)
            company = img["alt"].strip() if img else ""
            location = next((x for x in info if not x.lower().startswith("posted")), "")
            posted, prec = None, "none"
            dm = re.search(r"posted date\s+([a-z]+)\s+(\d{1,2}),\s*(\d{4})", " ".join(info).lower())
            if dm and dm.group(1) in _MONTHS:
                posted, prec = day_start(datetime(int(dm.group(3)), _MONTHS[dm.group(1)], int(dm.group(2)))), "day"
            description, extra = "", {}
            rec = records.get(_b58_to_uuid(short) or "")
            if rec:
                title = rec.get("JobTitle") or title
                company = ((rec.get("JobProvider") or {}).get("CompanyName") or company).strip()
                location = ((rec.get("Location") or {}).get("Title") or location).strip()
                ts = from_epoch(rec.get("PostedDate__timestamp"))
                if ts:
                    local = ts.astimezone(TZ)
                    posted = ts
                    # midnight (Amsterdam = Budapest time zone) means only the day is known
                    prec = "day" if (local.hour, local.minute, local.second) == (0, 0, 0) else "time"
                parts = [clean_text(_resolve(rec.get("AboutThisRole"), rows)),
                         clean_text(_resolve(rec.get("Requirements"), rows))]
                description = "\n".join(p for p in parts if p)
                extra = {k: v for k, v in (("salary", rec.get("Salary")),
                                            ("category", (rec.get("JobCategory") or {}).get("JobCategoryName")),
                                            ("career_level", (rec.get("CareerLevel") or {}).get("Name")),
                                            ("languages", ", ".join((x.get("Languages_id") or {}).get("Name", "")
                                                                    for x in rec.get("Languages") or [])))
                         if v}
                apply_url = rec.get("ApplyToJobAdURL") or ""
            else:
                apply_url = ""
            jobs.append(Job(source=NAME, source_id=short, title=title, company=company, location=location,
                            url=BASE + href if href.startswith("/") else href, posted_at=posted,
                            posted_precision=prec, description=description, apply_url=apply_url, extra=extra))
        except Exception:
            continue
    return jobs


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    found: dict[str, Job] = {}
    for path in cfg.get("searches") or SEARCHES:
        resp = http.get(URL.format(path=path.strip("/")).rstrip("/"))
        for job in parse(resp.text, ctx.now):
            found.setdefault(job.source_id, job)
    return list(found.values())
