"""Public job APIs: Bundesagentur für Arbeit (Munich), Arbeitnow (DE/NL/AT, no key), Adzuna (free key)."""
from __future__ import annotations

import os
from datetime import timedelta
from urllib.parse import quote_plus

from sources.base import Context, Http, Job, SourceError, clean_text, from_epoch, parse_iso

# --- Bundesagentur für Arbeit -----------------------------------------------------------------------------------
BA_URL = ("https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs?was={was}&wo={wo}&umkreis=30"
          "&veroeffentlichtseit={days}&angebotsart=1&size=100&page=1")
BA_HEADERS = {"X-API-Key": "jobboerse-jobsuche",
              "User-Agent": "Jobsuche/2.9.2 (de.arbeitsagentur.jobboerse; build:1077; iOS 15.1.0) Alamofire/5.4.4"}


def parse_arbeitsagentur(data: dict) -> list[Job]:
    jobs = []
    for r in data.get("ergebnisliste") or data.get("stellenangebote") or []:
        ref = r.get("referenznummer") or r.get("refnr")
        title = r.get("stellenangebotsTitel") or r.get("titel")
        if not ref or not title:
            continue
        locs = r.get("stellenlokationen") or ([{"adresse": r["arbeitsort"]}] if r.get("arbeitsort") else [])
        addr = (locs[0].get("adresse") if locs else {}) or {}
        location = ", ".join(x for x in (addr.get("ort"), addr.get("region", "").title(), "Germany") if x)
        posted = parse_iso(r.get("datumErsteVeroeffentlichung") or r.get("aktuelleVeroeffentlichungsdatum"))
        url = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}"
        jobs.append(Job(source="Arbeitsagentur", source_id=ref, title=title, company=r.get("firma") or r.get("arbeitgeber") or "",
                        location=location, url=url, posted_at=posted, posted_precision="day" if posted else "none",
                        apply_url=r.get("externeUrl") or ""))
    return jobs


def fetch_arbeitsagentur(ctx: Context, http: Http) -> list[Job]:
    cfg = ctx.config["sources"]["arbeitsagentur"]
    days = max(1, (ctx.now - ctx.since).days + 1)
    found: dict[str, Job] = {}
    for city in ctx.config["cities"]:
        if city["country"] != "DE":
            continue
        for was in cfg.get("searches", []):
            resp = http.get(BA_URL.format(was=quote_plus(was), wo=quote_plus(city["indeed_location"]), days=days),
                            headers=BA_HEADERS)
            for j in parse_arbeitsagentur(resp.json()):
                j.extra["search_city"] = city["key"]
                found.setdefault(j.source_id, j)
    return list(found.values())


# --- Arbeitnow ------------------------------------------------------------------------------------------------------
def parse_arbeitnow(data: dict) -> list[Job]:
    jobs = []
    for r in data.get("data", []):
        posted = from_epoch(r.get("created_at"))
        jobs.append(Job(source="Arbeitnow", source_id=r.get("slug") or r.get("url"), title=r.get("title", ""),
                        company=r.get("company_name", ""), location=r.get("location", ""), url=r.get("url", ""),
                        posted_at=posted, posted_precision="time" if posted else "none",
                        description=clean_text(r.get("description"), 8000)))
    return jobs


def fetch_arbeitnow(ctx: Context, http: Http) -> list[Job]:
    cfg = ctx.config["sources"]["arbeitnow"]
    out = []
    for page in range(1, int(cfg.get("max_pages", 8)) + 1):
        jobs = parse_arbeitnow(http.get(f"https://www.arbeitnow.com/api/job-board-api?page={page}").json())
        out.extend(jobs)
        if not jobs or min((j.posted_at for j in jobs if j.posted_at), default=ctx.now) < ctx.since:
            break
    return out


# --- Adzuna ---------------------------------------------------------------------------------------------------------
ADZUNA = ("https://api.adzuna.com/v1/api/jobs/{cc}/search/{page}?app_id={id}&app_key={key}&what={what}&where={where}"
          "&max_days_old={days}&sort_by=date&results_per_page=50&content-type=application/json")


def parse_adzuna(data: dict) -> list[Job]:
    jobs = []
    for r in data.get("results", []):
        posted = parse_iso(r.get("created"))
        jobs.append(Job(source="Adzuna", source_id=str(r.get("id")), title=clean_text(r.get("title")),
                        company=(r.get("company") or {}).get("display_name", ""),
                        location=(r.get("location") or {}).get("display_name", ""),
                        url=r.get("redirect_url", ""), posted_at=posted, posted_precision="time" if posted else "none",
                        description=clean_text(r.get("description"), 4000)))
    return jobs


def fetch_adzuna(ctx: Context, http: Http) -> list[Job]:
    app_id, key = os.environ.get("ADZUNA_APP_ID", "").strip(), os.environ.get("ADZUNA_APP_KEY", "").strip()
    if not app_id or not key:
        raise SourceError("skipped: no ADZUNA_APP_ID / ADZUNA_APP_KEY secret")
    cfg = ctx.config["sources"]["adzuna"]
    days = max(1, (ctx.now - ctx.since).days + 1)
    found: dict[str, Job] = {}
    for city in ctx.config["cities"]:
        cc = {"DE": "de", "ES": "es", "NL": "nl", "AT": "at"}.get(city["country"])
        if not cc:
            continue
        for what in cfg.get("searches", []):
            resp = http.get(ADZUNA.format(cc=cc, page=1, id=app_id, key=key, what=quote_plus(what),
                                          where=quote_plus(city["indeed_location"]), days=days))
            for j in parse_adzuna(resp.json()):
                j.extra["search_city"] = city["key"]
                found.setdefault(j.source_id, j)
    return list(found.values())
