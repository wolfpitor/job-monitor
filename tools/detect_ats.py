"""Find the applicant tracking system (ATS) behind each company's careers page and suggest a `feed:` for
companies.yaml (or a `watch:` page for the page-change watcher when there is no usable ATS).

  python -m tools.detect_ats                     # every company without feed -> out/ats_report.md, out/ats_suggestions.yaml
  python -m tools.detect_ats --only budapest-dm  # one company (repeatable)
  python -m tools.detect_ats --apply             # also write confident feeds (and watch pages) into companies.yaml
  python -m tools.detect_ats --all               # also re-check companies that already have a feed

For each company it fetches the `careers` URL (following redirects) and /careers, /karrier, /jobs, /karriere,
/en/careers on the company's domain, plus up to two job-list links found there, and looks in the HTML and final URLs
for ATS signatures. A detected feed for a supported adapter (sources/ats) is test-fetched; only feeds that answer
are "confident" and written by --apply. Never stops on one bad company; stops starting new companies when the time
budget (--budget seconds) is used up. Safe for GitHub Actions.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sources.base import Context, Http  # noqa: E402

COMPANIES = ROOT / "companies.yaml"
CONFIG = ROOT / "config.yaml"
OUT = ROOT / "out"
EXTRA_PATHS = ["/careers", "/karrier", "/jobs", "/karriere", "/en/careers"]
JOBWORDS = r"(job|career|karrier|karriere|stellen|vacature|vacancies|werken-bij|werkenbij|empleo|trabaja|vagas|" \
           r"carreira|carrera|open-positions|openings|állás|allas|join-us|joinus)"

# ---------------------------------------------------------------------------------------------- ATS signatures
# Each returns a feed dict (supported adapters) or None. Order matters: most specific first.

_SKIP_SUB = {"www", "app", "api", "cdn", "assets", "static", "scripts", "career", "careers", "jobs", "help", "support"}


def _wd(text):
    m = re.search(r"https?://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)", text)
    if m and m.group(3).lower() not in ("wday", "cxs"):
        return {"type": "workday", "url": f"https://{m.group(1)}.{m.group(2)}.myworkdayjobs.com/{m.group(3)}"}
    m = re.search(r"https?://(wd\d+)\.myworkdaysite\.com/(?:[a-z]{2}-[A-Z]{2}/)?recruiting/([\w-]+)/([\w-]+)", text)
    if m:
        return {"type": "workday", "url": f"https://{m.group(1)}.myworkdaysite.com/recruiting/{m.group(2)}/{m.group(3)}"}
    return None


def _gh(text):
    m = re.search(r"greenhouse\.io/embed/job_board(?:/js)?\?(?:[^\"'>]*&)?for=([\w-]+)", text) or \
        re.search(r"(?:boards|job-boards)(\.eu)?\.greenhouse\.io/(?!embed)([\w-]+)", text)
    if not m:
        return None
    if m.lastindex == 1:
        return {"type": "greenhouse", "token": m.group(1)}
    f = {"type": "greenhouse", "token": m.group(2)}
    if m.group(1):
        f["eu"] = True
    return f


def _lever(text):
    m = re.search(r"jobs\.(eu\.)?lever\.co/([\w.-]+)", text)
    if not m:
        return None
    f = {"type": "lever", "company": m.group(2)}
    if m.group(1):
        f["eu"] = True
    return f


def _sr(text):
    m = re.search(r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)", text) or \
        re.search(r"api\.smartrecruiters\.com/v1/companies/([\w-]+)", text)
    return {"type": "smartrecruiters", "id": m.group(1)} if m and m.group(1).lower() not in _SKIP_SUB else None


def _ashby(text):
    m = re.search(r"jobs\.ashbyhq\.com/([\w.%-]+)", text)
    return {"type": "ashby", "org": m.group(1)} if m and m.group(1) not in ("api",) else None


def _personio(text):
    m = re.search(r"([\w-]+)\.jobs\.personio\.(de|com)", text)
    return {"type": "personio", "url": f"https://{m.group(1)}.jobs.personio.{m.group(2)}"} if m else None


def _recruitee(text):
    for m in re.finditer(r"([\w-]+)\.recruitee\.com", text):
        if m.group(1).lower() not in _SKIP_SUB:
            return {"type": "recruitee", "company": m.group(1)}
    return None


def _workable(text):
    m = re.search(r"apply\.workable\.com/(?!api\b|j/)([\w-]+)", text)
    if m:
        return {"type": "workable", "account": m.group(1)}
    for m in re.finditer(r"([\w-]+)\.workable\.com", text):
        if m.group(1).lower() not in _SKIP_SUB | {"apply"}:
            return {"type": "workable", "account": m.group(1)}
    return None


def _join(text):
    m = re.search(r"join\.com/companies/([\w-]+)", text)
    return {"type": "join", "slug": m.group(1)} if m else None


def _teamtailor(text, final_url):
    for m in re.finditer(r"([\w-]+)\.teamtailor\.com", text):
        if m.group(1).lower() not in _SKIP_SUB | {"career"}:
            return {"type": "teamtailor", "url": f"https://{m.group(1)}.teamtailor.com"}
    if re.search(r"teamtailor-cdn|assets\.teamtailor|teamtailor\.com/", text, re.I):
        p = urlparse(final_url)
        return {"type": "teamtailor", "url": f"{p.scheme}://{p.netloc}"}
    return None


def _sf(text, final_url):
    m = re.search(r"([\w-]+(?:-rmk)?\.jobs\.hr\.cloud\.sap)", text)
    if m:
        return {"type": "successfactors", "url": f"https://{m.group(1)}"}
    if re.search(r"rmkcdn\.successfactors\.com|jobs2web", text, re.I) and "/search/" in text:
        p = urlparse(final_url)
        return {"type": "successfactors", "url": f"{p.scheme}://{p.netloc}"}
    return None


def _avature(text, final_url):
    m = re.search(r"https?://([\w.-]+)/([a-z]{2}_[A-Z]{2})/([\w-]+)/(?:SearchJobs|JobDetail)", text)
    if m and ("avature" in text.lower() or "avature" in m.group(1)):
        return {"type": "avature", "url": f"https://{m.group(1)}/{m.group(2)}/{m.group(3)}"}
    m = re.search(r"https?://([\w-]+\.avature\.net)/(?:([a-z]{2}_[A-Z]{2})/)?([\w-]+)", text)
    if m:
        loc = f"/{m.group(2)}" if m.group(2) else ""
        return {"type": "avature", "url": f"https://{m.group(1)}{loc}/{m.group(3)}"}
    return None


def _phenom(text, final_url):
    if not re.search(r"phenompeople|phenom-?cdn|\"phenomTrackURL\"", text, re.I):
        return None
    p = urlparse(final_url)
    parts = [x for x in p.path.split("/") if x]
    path = "/".join(parts[:2]) if len(parts) >= 2 and len(parts[1]) == 2 else ""
    m = re.search(r'"locale"\s*:\s*"([a-z]{2})_([a-z]+)"', text, re.I)
    if not path and m:
        path = f"{m.group(2).lower()}/{m.group(1).lower()}"
    return {"type": "phenom", "url": f"{p.scheme}://{p.netloc}/{path}".rstrip("/")}


def _radancy(text, final_url):
    if not re.search(r"tbcdn\.talentbrew\.com|cdn\.radancy|radancy\.net|talentbrew", text, re.I):
        return None
    p = urlparse(final_url)
    parts = [x for x in p.path.split("/") if x]
    lang = parts[0] if parts and re.fullmatch(r"[a-z]{2}(-[a-z]{2})?", parts[0]) else ""
    return {"type": "radancy", "url": f"{p.scheme}://{p.netloc}" + (f"/{lang}" if lang else "")}


SUPPORTED = [_wd, _gh, _lever, _sr, _ashby, _personio, _recruitee, _workable, _join]
SUPPORTED_URL = [_sf, _avature, _phenom, _radancy, _teamtailor]

# ATS without an adapter: detected, reported, and the careers page goes to the page watcher.
OTHER = {
    "icims": r"icims\.com", "eightfold": r"eightfold\.ai", "softgarden": r"softgarden\.(io|de)|softgarden",
    "onlyfy/prescreen": r"onlyfy\.(jobs|io)|prescreen\.io", "d.vinci": r"dvinci(-easy)?\.(de|com)|d\.vinci",
    "rexx": r"rexx-systems\.com|rexx-recruitment", "bamboohr": r"bamboohr\.com", "taleo": r"taleo\.net",
    "oracle": r"oraclecloud\.com/hcmUI|CandidateExperience", "successfactors (classic)": r"career\d*\.successfactors\.(com|eu)",
    "jobvite": r"jobvite\.com", "cornerstone": r"csod\.com", "umantis": r"umantis\.com", "jobylon": r"jobylon\.com",
    "homerun": r"homerun\.co", "breezy": r"breezy\.hr", "factorial": r"factorialhr\.com", "kenjo": r"kenjo\.io",
    "talention": r"talention\.com", "concludis": r"concludis\.de", "haufe/umantis": r"haufe-umantis",
    "zoho": r"zohorecruit", "jobsoid": r"jobsoid", "hrworks": r"hrworks\.de", "pinpoint": r"pinpointhq\.com",
    "recruitify": r"recruitify", "manatal": r"manatal", "jobs.ch/abacus": r"abacus.*job", "phenom": r"phenom",
    "avature": r"avature", "smartrecruiters": r"smartrecruiters", "workday": r"myworkday",
}


def detect(text: str, final_url: str) -> tuple[dict | None, str | None]:
    """(feed for a supported adapter, name of another ATS) found in a page's HTML + URL."""
    blob = final_url + "\n" + text
    for fn in SUPPORTED:
        f = fn(blob)
        if f:
            return f, None
    for fn in SUPPORTED_URL:
        f = fn(blob, final_url)
        if f:
            return f, None
    for name, rx in OTHER.items():
        if re.search(rx, blob, re.I):
            return None, name
    return None, None


# ---------------------------------------------------------------------------------------------- crawling

@dataclass
class Result:
    company: dict
    careers: str = ""
    reached: str = ""
    feed: dict | None = None
    other_ats: str | None = None
    confident: bool = False
    verified_jobs: int | None = None
    watch: str = ""
    notes: list = field(default_factory=list)


def _norm_url(u: str) -> str:
    u = (u or "").strip()
    if u and not re.match(r"https?://", u):
        u = "https://" + u
    return u


def _fetch(http: Http, url: str):
    try:
        r = http.session.get(url, timeout=min(20, max(5, http.remaining())), allow_redirects=True,
                             headers={"Accept-Language": "en-US,en;q=0.8"})
        http.requests += 1
        return r
    except Exception as exc:
        return exc


def _job_links(html: str, base: str) -> list[str]:
    host = urlparse(base).netloc.split(":")[0].removeprefix("www.")
    out = []
    for m in re.finditer(r'href=["\']([^"\'#]+)["\']', html or ""):
        href = urljoin(base, m.group(1))
        p = urlparse(href)
        if p.scheme not in ("http", "https"):
            continue
        if re.search(JOBWORDS, p.path, re.I) and not re.search(r"\.(pdf|jpg|png|svg|css|js)$", p.path, re.I):
            same = p.netloc.removeprefix("www.").endswith(host) or host.endswith(p.netloc.removeprefix("www."))
            out.append((0 if same else 1, -len(p.path), href))
    out.sort()
    return list(dict.fromkeys(h for _, _, h in out))


def investigate(http: Http, company: dict, cache: dict) -> Result:
    res = Result(company=company, careers=_norm_url(company.get("careers") or ""))
    if not res.careers:
        res.notes.append("no careers URL in companies.yaml")
        return res
    if res.careers in cache:
        cached = cache[res.careers]
        res.reached, res.feed, res.other_ats, res.watch = cached.reached, cached.feed, cached.other_ats, cached.watch
        res.confident, res.verified_jobs = cached.confident, cached.verified_jobs
        res.notes = list(cached.notes) + ["same careers URL as " + cached.company["id"]]
        return res
    p = urlparse(res.careers)
    root = f"{p.scheme}://{p.netloc}"
    urls = [res.careers] + [root + x for x in EXTRA_PATHS if (root + x).rstrip("/") != res.careers.rstrip("/")]
    pages: list[tuple[str, str]] = []          # (final url, html)
    extra_ok = 0
    n = -1
    while n + 1 < len(urls):
        n += 1
        u = urls[n]
        if http.remaining() <= 0:
            break
        if n > 0 and (extra_ok >= 2 or (pages and re.search(JOBWORDS, urlparse(pages[0][0]).path, re.I)
                                        and extra_ok >= 1)):
            break                              # enough pages of this site looked at
        r = _fetch(http, u)
        if isinstance(r, Exception) and n == 0 and not p.netloc.startswith("www."):
            www = u.replace("://", "://www.", 1)                   # bare domain may not answer, www may
            r2 = _fetch(http, www)
            if not isinstance(r2, Exception):
                r, root = r2, f"{p.scheme}://www.{p.netloc}"
                urls[:] = [www] + [root + x for x in EXTRA_PATHS]
                u = www
        if isinstance(r, Exception):
            msg = re.sub(r"\s+", " ", str(r))
            msg = "blocked/unreachable (CONNECT 403)" if "CONNECT tunnel failed" in msg else msg[:100]
            res.notes.append(f"{u}: {type(r).__name__}: {msg}")
            if n == 0:
                break                                               # host unreachable: other paths would fail too
            continue
        if r.status_code != 200:
            if n == 0:
                res.notes.append(f"{u}: HTTP {r.status_code}")
            continue
        final = str(r.url)
        if n > 0:
            extra_ok += 1
        pages.append((final, r.text or ""))
        if not res.reached:
            res.reached = final
        f, other = detect(r.text or "", final)
        if f:
            res.feed = f
            break
        res.other_ats = res.other_ats or other
    if not res.feed and pages:
        # one hop: job-list links on the pages we have
        links = []
        for final, html in pages:
            links += [l for l in _job_links(html, final) if l not in urls]
        for l in list(dict.fromkeys(links))[:2]:
            r = _fetch(http, l)
            if isinstance(r, Exception) or r.status_code != 200:
                continue
            pages.append((str(r.url), r.text or ""))
            f, other = detect(r.text or "", str(r.url))
            if f:
                res.feed = f
                break
            res.other_ats = res.other_ats or other
    # watch page: the most job-like page reached
    best = ""
    for final, html in pages:
        if re.search(JOBWORDS, urlparse(final).path, re.I):
            best = final
            break
    if not best and pages:
        links = _job_links(pages[0][1], pages[0][0])
        best = links[0] if links else pages[0][0]
    res.watch = best
    cache[res.careers] = res
    return res


def verify(feed: dict, company: dict, config: dict, seconds: float = 90) -> tuple[bool, int | None, str]:
    from sources.ats import ADAPTERS, _common
    mod = ADAPTERS.get(feed["type"])
    if mod is None:
        return False, None, "no adapter"
    _common.configure(config)
    now = datetime.now(timezone.utc)
    ctx = Context(config=config, companies=[], now=now, since=now - timedelta(hours=30), log=lambda m: None)
    f = dict(feed, _company_id=company["id"], _company_name=company.get("name", ""),
             _countries=_common.countries_from_config(config))
    try:
        jobs = mod.fetch(Http(budget_seconds=seconds, delay=(0.5, 1.2), timeout=20), f, ctx)
        return True, len(jobs), ""
    except Exception as exc:
        return False, None, f"{type(exc).__name__}: {str(exc)[:120]}"


# ---------------------------------------------------------------------------------------------- output

def flow(feed: dict) -> str:
    parts = []
    for k, v in feed.items():
        if isinstance(v, bool):
            parts.append(f"{k}: {'true' if v else 'false'}")
        elif isinstance(v, str) and re.search(r"[:/{}\[\],#&*!|>'\"%@`]|^\s|\s$", v):
            parts.append(f'{k}: "{v}"')
        else:
            parts.append(f"{k}: {v}")
    return "{" + ", ".join(parts) + "}"


def write_report(results: list[Result], skipped: list[dict], path_md: Path, path_yaml: Path) -> None:
    path_md.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# ATS detection report", "", f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
             f"{len(results)} companies checked, {sum(1 for r in results if r.confident)} confident feeds.", "",
             "| company | careers URL reached | detected ATS | suggestion |", "|---|---|---|---|"]
    sugg = {}
    for r in results:
        c = r.company
        if r.feed:
            ats = r.feed["type"] + (" (verified, %s jobs in target countries)" % r.verified_jobs if r.confident
                                    else " (not verified)")
            suggestion = f"`feed: {flow(r.feed)}`"
        elif r.other_ats:
            ats = f"{r.other_ats} (no adapter)"
            suggestion = f"none: use page watcher" + (f" `watch: {r.watch}`" if r.watch else "")
        else:
            ats = "none found"
            suggestion = "none: use page watcher" + (f" `watch: {r.watch}`" if r.watch else "")
        note = ("<br>" + "; ".join(r.notes)[:300]) if r.notes else ""
        lines.append(f"| {c['id']} ({c.get('name', '')}) | {r.reached or ('not reached: ' + r.careers if r.careers else '-')} | {ats} | {suggestion}{note} |")
        entry = {"name": c.get("name", ""), "careers": r.careers, "reached": r.reached, "confident": r.confident}
        if r.feed:
            entry["feed"] = r.feed
            entry["verified_jobs"] = r.verified_jobs
        if r.other_ats:
            entry["other_ats"] = r.other_ats
        if r.watch and not r.confident:
            entry["watch"] = r.watch
        if r.notes:
            entry["notes"] = r.notes
        sugg[c["id"]] = entry
    if skipped:
        lines += ["", f"Not checked (time budget used up): {', '.join(c['id'] for c in skipped)}"]
    path_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path_yaml.write_text(yaml.safe_dump({"suggestions": sugg}, sort_keys=False, allow_unicode=True, width=120),
                         encoding="utf-8")


def apply(results: list[Result], path: Path = COMPANIES) -> int:
    """Insert `feed:` (confident) or `watch:` (no ATS) after `careers:` for companies that have neither."""
    by_id = {r.company["id"]: r for r in results}
    lines = path.read_text(encoding="utf-8").split("\n")
    out, cur, changed = [], None, 0
    block_has: dict[str, set] = {}
    for ln in lines:                                     # what each block already has
        m = re.match(r"^- id: (\S+)", ln)
        if m:
            cur = m.group(1)
            block_has[cur] = set()
        elif cur and re.match(r"^  (feed|feeds|watch):", ln):
            block_has[cur].add(ln.split(":")[0].strip())
    cur = None
    for ln in lines:
        m = re.match(r"^- id: (\S+)", ln)
        if m:
            cur = m.group(1)
        out.append(ln)
        r = by_id.get(cur) if cur else None
        if r and ln.startswith("  careers:"):
            has = block_has.get(cur, set())
            if r.confident and r.feed and not has & {"feed", "feeds"}:
                out.append(f"  feed: {flow(r.feed)}")
                changed += 1
            elif not r.confident and r.watch and not has & {"feed", "feeds", "watch"}:
                out.append(f'  watch: "{r.watch}"')
                changed += 1
    if changed:
        path.write_text("\n".join(out), encoding="utf-8")
    return changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write confident feeds / watch pages into companies.yaml")
    ap.add_argument("--only", action="append", default=[], help="company id (repeatable)")
    ap.add_argument("--all", action="store_true", help="also check companies that already have a feed")
    ap.add_argument("--budget", type=float, default=1500, help="overall time budget in seconds")
    ap.add_argument("--no-verify", action="store_true", help="do not test-fetch detected feeds")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)

    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    companies = yaml.safe_load(COMPANIES.read_text(encoding="utf-8"))["companies"]
    if args.only:
        todo = [c for c in companies if c["id"] in args.only]
    else:
        todo = [c for c in companies if args.all or not (c.get("feed") or c.get("feeds"))]
    start = time.monotonic()
    http = Http(budget_seconds=args.budget, delay=(0.3, 0.8), timeout=20)
    cache: dict = {}
    verified: dict = {}
    results, skipped = [], []
    for i, c in enumerate(todo):
        if time.monotonic() - start > args.budget - 30:
            skipped = todo[i:]
            break
        try:
            r = investigate(http, c, cache)
            if r.feed and not args.no_verify and not r.confident:
                key = json.dumps(r.feed, sort_keys=True)
                if key not in verified:
                    verified[key] = verify(r.feed, c, config)
                ok, n, err = verified[key]
                if ok and not n and r.feed["type"] == "phenom" and "/global/" not in r.feed["url"]:
                    # Phenom country sites (e.g. /us/en) only show that country's jobs; try the global site
                    p = urlparse(r.feed["url"])
                    alt = dict(r.feed, url=f"{p.scheme}://{p.netloc}/global/en")
                    ok2, n2, _ = verify(alt, c, config)
                    if ok2 and n2:
                        r.feed, ok, n = alt, ok2, n2
                r.confident, r.verified_jobs = ok, n
                if err:
                    r.notes.append("verify: " + err)
        except Exception as exc:                          # never stop on one company
            r = Result(company=c, careers=c.get("careers") or "", notes=[f"error: {type(exc).__name__}: {exc}"[:200]])
        results.append(r)
        print(f"[{i + 1}/{len(todo)}] {c['id']}: {r.feed['type'] if r.feed else (r.other_ats or 'none')}"
              f"{' (confident)' if r.confident else ''} {r.reached[:70]}", flush=True)
    out = Path(args.out)
    write_report(results, skipped, out / "ats_report.md", out / "ats_suggestions.yaml")
    print(f"wrote {out / 'ats_report.md'} and {out / 'ats_suggestions.yaml'}")
    if args.apply:
        n = apply(results)
        print(f"companies.yaml: {n} entries added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
