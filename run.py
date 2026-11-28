"""Daily run: collect jobs from every source -> filter -> merge duplicates -> AI summaries -> email -> save state.

  python run.py                      # daily: email what is new since the last run, then remember it
  python run.py --dry-run            # everything except email and saving; writes out/email.html
  python run.py --preview            # like daily but the email is marked TEST and nothing is saved
  python run.py --backfill 7         # first real run: last 7 days, emailed and remembered
  python run.py --test-email         # sample email from tests/fixtures/sample_jobs.json
  python run.py --only linkedin,indeed --no-llm   # handy while developing
"""
from __future__ import annotations

import argparse
import csv
import importlib
import json
import os
import pkgutil
import re
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from pipeline import email_report, filters, llm, state as st
from sources.base import TZ, UTC, Context, Http, Job

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "out"
STATE = DATA / "state.json"
HISTORY = DATA / "jobs.csv"


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def load_config() -> tuple[dict, list[dict]]:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    comp = yaml.safe_load((ROOT / "companies.yaml").read_text(encoding="utf-8")) or {}
    return cfg, comp.get("companies", [])


# ------------------------------------------------------------------------------------------------------ sources
def make_linkedin_keep(cfg: dict, companies: list[dict]):
    index = filters.build_company_index(companies)

    def linkedin_keep(job: Job) -> int:
        """Which cards are worth opening for the description: 2 = clearly, 1 = only if time allows, 0 = no."""
        if filters.excluded_by_title(job.title, cfg["exclude_titles"]):
            return 0
        if filters.role_groups(job.title, cfg["roles"]) or filters.match_company(job, index) is not None:
            return 2
        return 1 if filters.role_groups(job.title, cfg.get("weak_roles", {})) else 0
    return linkedin_keep


def load_linkedin_results(ctx: Context, folder: Path) -> list[Job]:
    """LinkedIn ran as parallel per-city jobs (tools/linkedin_shard.py); collect what they saved."""
    from sources.base import SourceError
    jobs, notes, missing = [], [], []
    done = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in folder.glob("*.json")}
    for city in ctx.config["cities"]:
        d = done.get(city["key"])
        if d is None:
            missing.append(city["name"])
            continue
        jobs.extend(Job.from_dict(j) for j in d.get("jobs", []))
        if d.get("error") or d.get("warning"):
            notes.append(f"{city['name']}: {d.get('error') or d.get('warning')}")
    if missing:
        notes.insert(0, "no result from " + ", ".join(missing))
    if notes:
        ctx.state.setdefault("warnings", {})["LinkedIn"] = "; ".join(notes)[:250]
    if not jobs and notes:
        raise SourceError("; ".join(notes)[:250])
    return jobs


def compute_since(cfg: dict, state: dict, now: datetime, backfill_days: int = 0) -> datetime:
    fr = cfg["freshness"]
    if backfill_days:
        return now - timedelta(days=backfill_days)
    if state.get("last_run"):
        since = datetime.fromisoformat(state["last_run"]) - timedelta(hours=fr["overlap_hours"])
        return max(since, now - timedelta(hours=fr["max_window_hours"]))
    return now - timedelta(hours=fr["default_window_hours"])


def source_plan(cfg: dict, companies: list[dict], only: set[str] | None) -> list[tuple[str, str, callable]]:
    """[(display name, config key, function(ctx) -> jobs)]"""
    s = cfg["sources"]
    plan = []

    def want(key: str) -> bool:
        return s.get(key, {}).get("enabled", True) and (not only or key in only)

    index = filters.build_company_index(companies)

    if want("linkedin"):
        from sources import linkedin
        keep = make_linkedin_keep(cfg, companies)
        results_dir = os.environ.get("LINKEDIN_RESULTS", "")
        if results_dir and Path(results_dir).is_dir() and any(Path(results_dir).glob("*.json")):
            plan.append(("LinkedIn", "linkedin", lambda ctx: load_linkedin_results(ctx, Path(results_dir))))
        else:
            plan.append(("LinkedIn", "linkedin",
                         lambda ctx: linkedin.fetch(ctx, ctx.http(s["linkedin"]), keep=keep)))
    if want("indeed"):
        from sources import indeed_jobspy
        plan.append(("Indeed", "indeed", lambda ctx: indeed_jobspy.fetch(ctx)))
    if want("profession_hu"):
        from sources.boards import profession_hu
        plan.append(("profession.hu", "profession_hu",
                     lambda ctx: profession_hu.fetch(ctx, ctx.http(s["profession_hu"], delay=(1.5, 3)))))
    from sources import apis
    for key, name, fn in (("arbeitsagentur", "Arbeitsagentur", apis.fetch_arbeitsagentur),
                          ("arbeitnow", "Arbeitnow", apis.fetch_arbeitnow),
                          ("adzuna", "Adzuna", apis.fetch_adzuna)):
        if want(key):
            plan.append((name, key, lambda ctx, fn=fn, key=key: fn(ctx, ctx.http(s[key], delay=(0.5, 1.5)))))
    if want("boards"):
        import sources.boards as pkg
        disabled = set(s["boards"].get("disabled") or [])
        for m in pkgutil.iter_modules(pkg.__path__):
            if m.name == "profession_hu" or m.name.startswith("_") or m.name in disabled:
                continue
            mod = importlib.import_module(f"sources.boards.{m.name}")
            if not hasattr(mod, "fetch"):
                continue
            budget = {**s["boards"], "budget_seconds": min(240, s["boards"].get("budget_seconds", 600))}
            imp = {"impersonate": mod.IMPERSONATE} if getattr(mod, "IMPERSONATE", None) else {}
            plan.append((getattr(mod, "NAME", m.name), f"boards.{m.name}",
                         lambda ctx, mod=mod, budget=budget, imp=imp: mod.fetch(ctx, ctx.http(budget, delay=(1.0, 2.5),
                                                                                              **imp))))
    if want("ats"):
        plan.append(("Company career sites", "ats", lambda ctx: fetch_company_feeds(ctx)))
    if want("page_watch"):
        from sources import page_watch
        plan.append(("Careers pages", "page_watch",
                     lambda ctx: page_watch.fetch(ctx, ctx.http(s["page_watch"], delay=(0.5, 1.0)))))
    return plan


PLACE_WORDS = r"Hungary|Magyarország|Spain|España|Iberia|Portugal|Germany|Deutschland|Netherlands|Nederland|" \
              r"Austria|Österreich|Budapest|Munich|München|Madrid|Lisbon|Lisboa|Amsterdam|Vienna|Wien|EMEA|Europe"


def employer_name(name: str) -> str:
    """"Red Bull Hungary" -> "Red Bull", "WPP Hungary (Ogilvy, ...)" -> "WPP", "DEPT (HQ)" -> "DEPT"."""
    import re
    n = re.sub(r"\s*\(.*?\)", "", name)
    n = re.sub(rf"\s+(?:{PLACE_WORDS})\b.*$", "", n).strip()
    return n or name


def fetch_company_feeds(ctx: Context) -> list[Job]:
    try:
        from sources import ats
    except ImportError:
        return []
    cfg = ctx.config["sources"]["ats"]
    with_feed = [c for c in ctx.companies if c.get("feed") or c.get("feeds")]
    # One employer listed in several cities shares a feed: fetch it once.
    unique: dict[str, dict] = {}
    groups: dict[str, list[str]] = {}
    for c in with_feed:
        feeds = c.get("feeds") or [c["feed"]]
        k = json.dumps(feeds, sort_keys=True)
        unique.setdefault(k, c)
        groups.setdefault(k, []).append(c["id"])
    http = Http(budget_seconds=cfg.get("budget_seconds", 1200), delay=(0.7, 1.5))
    jobs, failed = [], []
    for k, c in unique.items():
        if http.remaining() <= 0:
            failed.append(f"{c['name']}: time budget reached")
            continue
        try:
            got = ats.fetch_company(http, c, ctx)
        except Exception as exc:
            failed.append(f"{c['name']}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        for j in got:
            j.extra["from_feed"] = True
            j.extra["feed_group"] = groups[k]       # the list entries (one per city) sharing this feed
            j.company = employer_name(c["name"])
        jobs.extend(got)
    ctx.state.setdefault("_ats_failed", []).extend(failed)
    log(f"[career sites] {len(unique)} feeds, {len(jobs)} jobs, {len(failed)} failed")
    return jobs


def run_sources(ctx: Context, plan) -> dict[str, dict]:
    results: dict[str, dict] = {}

    def one(name, key, fn):
        t = time.monotonic()
        try:
            jobs = fn(ctx)
            results[name] = {"key": key, "jobs": jobs, "error": "", "secs": round(time.monotonic() - t)}
            log(f"[{name}] {len(jobs)} jobs in {results[name]['secs']} s")
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            results[name] = {"key": key, "jobs": [], "error": msg[:300], "secs": round(time.monotonic() - t)}
            log(f"[{name}] FAILED: {msg[:300]}")
            if not str(exc).startswith("skipped"):
                traceback.print_exc()

    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, key, fn in plan:
            pool.submit(one, name, key, fn)
    return results


# ------------------------------------------------------------------------------------------------------ pipeline
def posted_label(job: Job, now: datetime) -> str:
    if not job.posted_at:
        return "new since yesterday"
    local, today = job.posted_at.astimezone(TZ), now.astimezone(TZ).date()
    days = (today - local.date()).days
    hm = f" {local:%H:%M}" if job.posted_precision == "time" else ""
    if days <= 0:
        return "Posted today" + hm
    if days == 1:
        return "Posted yesterday" + hm
    return f"Posted {local:%a %d %b}"


def readable(pattern: str) -> str:
    """'\\bsenior\\b' -> 'senior', '(?<!media )buyer' -> 'buyer'."""
    text = re.sub(r"\(\?<?[!=][^)]*\)", "", pattern)
    text = re.sub(r"\\b|\\s|[\\^$?*+()|]", "", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:30]


def drop(ctx: Context, job: Job, reason: str) -> None:
    """Remember a new job in your cities that was left out, and why (second CSV attachment)."""
    ctx.state.setdefault("dropped", []).append({
        "city": job.city, "reason": reason, "title": job.title, "company": job.company,
        "source": job.extra.get("source_name", job.source), "link": job.apply_url or job.url})


def select(ctx: Context, results: dict, state: dict, stats: dict) -> list[Job]:
    cfg = ctx.config
    index = filters.build_company_index(ctx.companies)
    candidates = []
    for name, res in results.items():
        error = res["error"]
        warning = (ctx.state.get("warnings") or {}).get(name, "")
        if not error and warning:
            error = "partly: " + warning
        if not error and not res["jobs"] and res["key"] not in ("page_watch", "adzuna"):
            error = "0 jobs read: the site may be blocking GitHub or has changed"
        info = {"name": name, "read": len(res["jobs"]), "error": error, "in_cities": 0, "shown": 0}
        stats["sources"].append(info)
        undated = [j for j in res["jobs"] if not j.posted_at or j.extra.get("watch")]
        for job in res["jobs"]:
            job.city = filters.match_city(job, cfg["cities"])
            if not job.city and job.extra.get("watch"):
                job.city = job.extra.get("search_city", "")
            if not job.city:
                continue
            info["in_cities"] += 1
            group = job.extra.get("feed_group")
            if group:                                  # shared feed: the list entry for this job's city
                entries = [c for c in ctx.companies if c["id"] in group]
                company = next((c for c in entries if c["city"] == job.city), entries[0] if entries else None)
            else:
                company = filters.match_company(job, index)
            if company:
                job.company_key = company["id"]
                job.extra.update(priority=company.get("priority", ""), on_list=True,
                                 category=company.get("category", ""))
            job.extra["source_name"] = name
            if job.extra.get("page_broken"):
                continue
            fresh = filters.is_fresh(job, ctx.since)
            if fresh is None:
                fresh = st.new_in_snapshot(state, name, job)
                if fresh is None and not job.extra.get("watch"):
                    fresh = False                       # first run of an undated source: only record
                elif fresh is None:
                    fresh = True
            if not fresh or st.already_emailed(state, job):
                continue
            # From here on the job is new and in your cities: if it is dropped, say why (filtered-out list).
            if not job.extra.get("page_changed"):
                hit = filters.excluded_by_title(job.title, cfg["exclude_titles"])
                if hit:
                    m = re.search(hit, job.title, re.I)
                    drop(ctx, job, f"title contains '{(m.group(0) if m else readable(hit)).strip()}'")
                    continue
                groups = filters.role_groups(job.title, cfg["roles"])
                weak = []
                if not groups:
                    weak = filters.role_groups(job.title, cfg.get("weak_roles", {}))
                    if weak and filters.in_your_industries(job, company):
                        groups = weak
                if not groups and company:
                    groups = filters.role_groups(job.description[:3000], cfg["roles"])
                if not groups and not job.extra.get("watch"):
                    drop(ctx, job, "broad title, no sign of your industries" if weak else "no target role in the title")
                    continue
                job.extra["roles"] = groups
            tier, years = filters.seniority(job, cfg["seniority"])
            if tier == "excluded":
                drop(ctx, job, f"asks {years} years" if years is not None else "internship or director level")
                continue
            job.extra.update(tier=tier, years=years)
            candidates.append(job)
        if undated and not res["error"]:
            st.update_snapshot(state, name, [j for j in undated if not j.extra.get("watch")], ok=True)
    return candidates


def apply_ai(ctx: Context, jobs: list[Job], stats: dict, use_llm: bool) -> list[Job]:
    cfg = ctx.config
    by_id = {st.short(j.uid): j for j in jobs}
    ai: dict[str, dict] = {}
    ai_ran = False
    if use_llm and cfg["llm"].get("enabled", True):
        items = [{"id": k, "title": j.title, "company": j.company, "location": j.location,
                  "text": j.description[:2500]} for k, j in by_id.items() if not j.extra.get("page_changed")]
        ai, status = llm.enrich(items, cfg["llm"])
        ai_ran = bool(ai)
        stats["notes"].append(status)
        log(status)
    allowed = [l.lower() for l in cfg.get("languages", [])]
    sen = cfg["seniority"]
    keep = []
    for k, j in by_id.items():
        a = ai.get(k) or {}
        e = j.extra
        if a:
            rel = int(a.get("relevance", 2))
            if rel < int(cfg["llm"].get("min_relevance", 2)):
                why = (a.get("reason") or "").strip()
                drop(ctx, j, "AI: " + (why or ("not a marketing, sales or communications role" if rel <= 0
                                               else "different field or a weaker fit")))
                continue
            if a.get("seniority") == "internship":
                drop(ctx, j, "AI: internship")
                continue
            if a.get("seniority") == "senior" and not (isinstance(a.get("years_min"), (int, float))
                                                       and a["years_min"] <= sen.get("max_years", 4)):
                drop(ctx, j, "AI: more than 5 years or a leadership role")
                continue
            ym = a.get("years_min")
            if isinstance(ym, (int, float)) and ym > sen.get("max_years", 4):
                drop(ctx, j, f"asks {int(ym)} years")
                continue
            if isinstance(ym, (int, float)) and e.get("years") is None:
                e["years"] = int(ym)
            if a.get("seniority") in ("entry", "specialist", "manager", "senior"):
                e["tier"] = "manager" if a["seniority"] == "senior" else a["seniority"]
                if e.get("years") is not None and e["years"] >= sen.get("stretch_min_years", 3):
                    e["tier"] = "manager"
            e["relevance"] = int(a.get("relevance", 2))
            e["role"] = [r.strip() for r in a.get("role") or [] if r and r.strip()][:3]
            e["requirements"] = [r.strip() for r in a.get("requirements") or [] if r and r.strip()][:3]
            e["company_info"] = (a.get("company_info") or "").strip()[:80]
            langs = [l.lower() for l in a.get("languages_required") or []]
            if not e.get("category"):
                e["industry"] = a.get("industry") if a.get("industry") in email_report.CHIPS else "other"
        else:
            langs = filters.required_languages(j)
            if ai_ran and not e.get("page_changed"):
                # The AI checked the others but not this one (limit / time): show it only if the rules alone
                # make it a clear fit - a target role in the title and a company or industry of yours.
                strong = set(e.get("roles", [])) & set(cfg["roles"])
                if not strong or not filters.in_your_industries(j, {"id": j.company_key} if e.get("on_list") else None):
                    drop(ctx, j, "not checked by AI and not a clear fit by the rules")
                    continue
                e["unchecked"] = True
        if not e.get("role") and not e.get("page_changed"):
            fill_without_ai(j)
        if e.get("category"):
            e["industry"] = filters.CATEGORY_TO_INDUSTRY.get(e["category"], "other")
        e.setdefault("industry", filters.industry(j, None))
        e["languages"] = langs
        e["other_languages"] = filters.needs_other_language(langs, allowed)

        if e.get("page_changed"):
            e["block"] = "core"
        elif e["other_languages"]:
            e["block"] = "language"
        elif e.get("tier") == "manager":
            if not sen.get("show_manager_level", True):
                drop(ctx, j, "manager level (switched off)")
                continue
            e["block"] = "stretch"
        else:
            e["block"] = "core"
        keep.append(j)
    return keep


def fill_without_ai(j: Job) -> None:
    """Role / requirement bullets straight from the posting text when no AI answered for this job."""
    try:
        from pipeline.extract_bullets import extract
        got = extract(j.description, j.title)
    except Exception:
        got = {}
    e = j.extra
    e["role"] = (got.get("role") or [])[:3]
    if not e.get("requirements"):
        e["requirements"] = (got.get("requirements") or [])[:3]
    if not e.get("company_info") and got.get("company_info"):
        e["company_info"] = got["company_info"][:80]


def tidy_location(loc: str) -> str:
    """"Budapest, Budapest, Hungary" -> "Budapest, Hungary"."""
    parts, seen = [], set()
    for p in (x.strip() for x in (loc or "").split(",")):
        if p and p.lower() not in seen:
            parts.append(p)
            seen.add(p.lower())
    return ", ".join(parts)


COUNTRY_PARTS = {"hungary", "magyarország", "germany", "deutschland", "spain", "españa", "portugal", "netherlands",
                 "nederland", "austria", "österreich", "pe", "by", "w", "nh", "community of madrid", "bavaria", "bayern",
                 "north holland", "noord-holland", "lisbon district", "vienna"}


def office_location(loc: str, city_name: str) -> str:
    """Short office location: "Budapest, Budapest, Hungary" -> "Budapest"; keeps districts and suburbs."""
    parts = []
    for p in (x.strip() for x in re.split(r",|·|\|", loc or "")):
        if p and p.lower() not in COUNTRY_PARTS and p.lower() not in {x.lower() for x in parts}:
            parts.append(p)
    text = ", ".join(parts[:2]) or city_name
    m = re.match(r"(?i)(hibrid|hybrid|remote|távmunka|home ?office)\s*[•·-]\s*(.+)", text)
    if m:
        text = f"{m.group(2)} · {'Hybrid' if m.group(1).lower() in ('hibrid', 'hybrid') else 'Remote'}"
    text = re.sub(r"(\d+|[IVX]+)\.\s*kerület", r"\1. kerület", text)
    return text


def to_card(j: Job, now: datetime, city_name: str = "") -> dict:
    e = j.extra
    link = j.apply_url or j.url
    source = e.get("source_name", j.source)
    if e.get("page_changed"):
        button = "Open careers page"
    elif j.apply_url or e.get("from_feed"):
        button = "Apply on company site"
    else:
        button = f"View on {source}"
    also = [a for a in e.get("also", []) if a["url"] != link]
    if j.apply_url and j.url != j.apply_url:
        also.insert(0, {"source": source, "url": j.url})
    return {"title": j.title, "company": j.company or "Company not named", "link": link, "button": button,
            "company_info": e.get("company_info", ""), "industry": e.get("industry"), "tier": e.get("tier"),
            "years": e.get("years"), "priority": e.get("priority"), "on_list": e.get("on_list"),
            "role": e.get("role", []), "requirements": e.get("requirements", []),
            "languages": e.get("languages", []), "other_languages": e.get("other_languages", []),
            "posted_label": posted_label(j, now), "location": office_location(j.location, city_name),
            "source": source, "also": also, "block": e["block"], "page_changed": bool(e.get("page_changed")),
            "uid": j.uid, "score": filters.score(j)}


def group_cards(ctx: Context, jobs: list[Job]) -> dict[str, list[dict]]:
    order = {"core": 0, "stretch": 1, "language": 2}
    by_city: dict[str, list[dict]] = {c["key"]: [] for c in ctx.config["cities"]}
    for j in jobs:
        name = next((c["name"] for c in ctx.config["cities"] if c["key"] == j.city), "")
        by_city.setdefault(j.city, []).append(to_card(j, ctx.now, name))
    cap = int(ctx.config["email"].get("max_per_city", 40))
    for k, cards in by_city.items():
        cards.sort(key=lambda c: (order[c["block"]], -c["score"]))
        by_city[k] = cards[:cap]
    return by_city


def append_history(by_city: dict[str, list[dict]], day: str) -> None:
    cols = ["date", "city", "block", "title", "company", "industry", "tier", "years", "source", "link"]
    new = not HISTORY.exists()
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if new:
            w.writeheader()
        for city, cards in by_city.items():
            for c in cards:
                w.writerow({**c, "date": day, "city": city})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--backfill", type=int, default=0, metavar="DAYS")
    ap.add_argument("--test-email", action="store_true")
    ap.add_argument("--only", default="", help="comma separated config keys of sources to run")
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args(argv)

    cfg, companies = load_config()
    OUT.mkdir(exist_ok=True)
    now = datetime.now(UTC)
    today = now.astimezone(TZ).strftime("%a %d %b %Y")

    if args.test_email:
        sample = json.loads((ROOT / "tests/fixtures/sample_jobs.json").read_text(encoding="utf-8"))
        html_body = email_report.build_html(cfg["cities"], sample["by_city"], sample["stats"], today, test=True)
        (OUT / "email.html").write_text(html_body, encoding="utf-8")
        email_report.send(f"[TEST] {cfg['email']['subject_prefix']} {today}", html_body,
                          email_report.plain_text(cfg["cities"], sample["by_city"]), None, "", cfg["email"]["recipients"])
        return 0

    state = st.load(STATE)
    since = compute_since(cfg, state, now, args.backfill)
    log(f"window: jobs posted since {since.astimezone(TZ):%a %d %b %H:%M} (Budapest time)")

    ctx = Context(config=cfg, companies=companies, now=now, since=since, log=log,
                  state={"page_watch": state.setdefault("page_watch", {})})
    only = {x.strip() for x in args.only.split(",") if x.strip()} or None
    results = run_sources(ctx, source_plan(cfg, companies, only))
    (OUT / "raw_jobs.json").write_text(json.dumps({k: [j.to_dict() for j in v["jobs"]] for k, v in results.items()},
                                                  ensure_ascii=False, default=str), encoding="utf-8")

    stats = {"sources": [], "notes": []}
    candidates = select(ctx, results, state, stats)
    merged = st.merge_duplicates(candidates)
    log(f"{len(candidates)} candidates, {len(merged)} after merging duplicates")
    final = apply_ai(ctx, merged, stats, use_llm=not args.no_llm)
    by_city = group_cards(ctx, final)
    shown = {c["uid"] for cards in by_city.values() for c in cards}
    for s in stats["sources"]:
        s["shown"] = sum(1 for j in final if j.uid in shown and j.extra.get("source_name") == s["name"])
    failed = ctx.state.get("_ats_failed") or []
    if failed:
        stats["notes"].append(f"{len(failed)} company feeds failed, e.g. {failed[0][:120]}")
    n_dropped = len(ctx.state.get("dropped") or [])
    if n_dropped:
        stats["notes"].append(f"{n_dropped} other new jobs in your cities were left out; the attached "
                              "filtered-out CSV lists each one with the reason.")
    stats["notes"].append(f"Window: posted since {since.astimezone(TZ):%a %d %b %H:%M}. "
                          f"Edit config.yaml / companies.yaml on GitHub to change what is searched.")

    (OUT / "health.json").write_text(json.dumps(
        {"sources": [{k: s.get(k) for k in ("name", "read", "in_cities", "shown", "error")} for s in stats["sources"]],
         "notes": [n for n in stats["notes"] if not n.startswith("Window")],
         "per_city": {k: len(v) for k, v in by_city.items()}}, indent=1), encoding="utf-8")
    total = sum(len(v) for v in by_city.values())
    test = args.preview
    html_body = email_report.build_html(cfg["cities"], by_city, stats, today, test=test,
                                        full_cards=int(cfg["email"].get("full_cards_per_city", 10)))
    (OUT / "email.html").write_text(html_body, encoding="utf-8")
    (OUT / "jobs.json").write_text(json.dumps({"by_city": by_city, "stats": stats}, ensure_ascii=False, indent=1,
                                              default=str), encoding="utf-8")
    log(f"{total} jobs in the email: " + ", ".join(f"{k} {len(v)}" for k, v in by_city.items()))
    if args.dry_run:
        log("dry run: no email, nothing saved; see out/email.html")
        return 0

    counts = " · ".join(f"{c['name']} {len(by_city.get(c['key'], []))}" for c in cfg["cities"]
                        if by_city.get(c["key"]))
    subject = f"{'[TEST] ' if test else ''}{cfg['email']['subject_prefix']} {now.astimezone(TZ):%d %b}: " \
              f"{total} new" + (f" ({counts})" if counts else "")
    csv_text = email_report.build_csv(by_city) if cfg["email"].get("attach_csv") and total else None
    dropped = ctx.state.get("dropped") or []
    extra = []
    if cfg["email"].get("attach_filtered_out", True) and dropped:
        extra.append((f"filtered-out-{now.astimezone(TZ):%Y-%m-%d}.csv",
                      email_report.build_dropped_csv(dropped, {c["key"]: c["name"] for c in cfg["cities"]})))
    email_report.send(subject, html_body, email_report.plain_text(cfg["cities"], by_city), csv_text,
                      f"jobs-{now.astimezone(TZ):%Y-%m-%d}.csv", cfg["email"]["recipients"], extra_files=extra)
    if test:
        return 0
    day = now.astimezone(TZ).date()
    for j in final:
        if j.uid in shown:
            st.mark_emailed(state, j, day)
    state["last_run"] = now.isoformat()
    state["page_watch"] = ctx.state.get("page_watch", {})
    st.save(state, STATE, day, cfg["dedupe"]["remember_days"])
    if cfg["email"].get("keep_history_in_repo", False):
        append_history(by_city, day.isoformat())
    log("state saved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
