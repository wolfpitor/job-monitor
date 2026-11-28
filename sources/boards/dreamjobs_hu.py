"""DreamJobs (dreamjobs.hu), a small Hungarian job board (Budapest).

The list page https://dreamjobs.hu/hu/jobs?location=2925 (2925 = Budapest; category=52 Marketing/PR/Design,
56 Sales, 80398 Kereskedelem, comma separated) is a Nuxt 2 app. Its data comes from api.dreamjobs.hu (not reachable
from every network, and not needed): the server-rendered page embeds the API answer in
`window.__NUXT__=(function(a,b,...){...; return {...}}(args))`, a JavaScript expression that we evaluate with a small
literal parser (no JS engine). Jobs come newest first, 24 per page, with `started_at` (local time), company, office
locations, category and level, but no text; the job pages carry a JSON-LD JobPosting with the description, so we
open at most MAX_DETAILS fresh ones per run.

The board is small (~100 Budapest jobs, a few new per day).
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from sources.base import BudgetExceeded, Context, Http, Job, SourceError, clean_text, parse_iso

NAME = "dreamjobs.hu"
CITIES = ["budapest"]
# Filter query strings (the site has no free-text search): all Budapest jobs, and marketing + sales + trade ones.
SEARCHES = ["location=2925", "category=52,56,80398&location=2925"]
BASE = "https://dreamjobs.hu"
URL = BASE + "/hu/jobs?{query}"
MAX_DETAILS = 20

# ---------------------------------------------------------------------------------------------------------------
# A tiny evaluator for Nuxt 2's window.__NUXT__ payload: (function(params){ x.a=...; return {...} }(args)).
# It understands object/array literals, strings, numbers, true/false/null/void 0, !0/!1, variables and
# member assignments - all that Nuxt's devalue output uses.

_TOK = re.compile(r'''\s*(?:
 (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
|(?P<num>-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
|(?P<id>[A-Za-z_$][\w$]*)
|(?P<p>[{}\[\]():,;.=!])
)''', re.X | re.S)
_ESC = re.compile(r'\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)', re.S)
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


def _unescape(s: str) -> str:
    def rep(m):
        e = m.group(1)
        if e[0] == "u" and len(e) > 1:
            return chr(int(e[2:-1] if e[1] == "{" else e[1:], 16))
        if e[0] == "x" and len(e) > 1:
            return chr(int(e[1:], 16))
        return _SIMPLE.get(e, e)
    out = _ESC.sub(rep, s[1:-1])
    return out.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _tokenize(src: str) -> list[tuple[str, str]]:
    pos, toks, n = 0, [], len(src)
    while pos < n:
        m = _TOK.match(src, pos)
        if not m:
            if not src[pos:].strip():
                break
            raise ValueError(f"unexpected input at {pos}: {src[pos:pos + 30]!r}")
        pos = m.end()
        toks.append((m.lastgroup, m.group(m.lastgroup)))
    return toks


class _Eval:
    def __init__(self, toks, env):
        self.t, self.i, self.env = toks, 0, env

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def next(self):
        tok = self.t[self.i]
        self.i += 1
        return tok

    def expect(self, v):
        if self.next()[1] != v:
            raise ValueError(f"expected {v!r} at token {self.i}")

    def value(self):
        k, x = self.next()
        if k == "str":
            return _unescape(x)
        if k == "num":
            return float(x) if re.search(r"[.eE]", x) else int(x)
        if x == "{":
            obj = {}
            while self.peek()[1] != "}":
                kk, key = self.next()
                key = _unescape(key) if kk == "str" else key
                self.expect(":")
                obj[key] = self.value()
                if self.peek()[1] == ",":
                    self.next()
            self.next()
            return obj
        if x == "[":
            arr = []
            while self.peek()[1] != "]":
                arr.append(self.value())
                if self.peek()[1] == ",":
                    self.next()
            self.next()
            return arr
        if x == "!":
            return not self.value()
        if k == "id":
            if x == "true":
                return True
            if x == "false":
                return False
            if x in ("null", "undefined"):
                return None
            if x == "void":
                self.value()
                return None
            if x == "Array" and self.peek()[1] == "(":
                self.next()
                n = self.value()
                self.expect(")")
                return [None] * int(n)
            v = self.env.get(x)
            while self.peek()[1] == ".":
                self.next()
                attr = self.next()[1]
                v = v.get(attr) if isinstance(v, dict) else None
            return v
        raise ValueError(f"unexpected token {x!r}")


def parse_nuxt(script: str):
    toks = _tokenize(script)
    i = next(j for j, t in enumerate(toks) if t == ("id", "function"))
    j, params = i + 2, []
    while toks[j][1] != ")":
        if toks[j][0] == "id":
            params.append(toks[j][1])
        j += 1
    body_start = j + 2                              # after "){"
    depth, k = 0, body_start - 1
    while True:
        kind, v = toks[k]
        if kind == "p" and v in "{[(":
            depth += 1
        elif kind == "p" and v in "}])":
            depth -= 1
            if depth == 0:
                break
        k += 1
    body_end = k
    m = k + 1
    while toks[m][1] != "(":
        m += 1
    ev = _Eval(toks, {})
    ev.i = m + 1
    args = []
    while ev.peek()[1] != ")":
        args.append(ev.value())
        if ev.peek()[1] == ",":
            ev.next()
    env = dict(zip(params, args + [None] * (len(params) - len(args))))
    ev = _Eval(toks[:body_end], env)
    ev.i = body_start
    while ev.i < body_end:
        _, x = ev.next()
        if x == ";":
            continue
        if x == "return":
            return ev.value()
        path = []
        while ev.peek()[1] == ".":
            ev.next()
            path.append(ev.next()[1])
        ev.expect("=")
        val = ev.value()
        if not path:
            env[x] = val
        else:
            obj = env.get(x)
            if not isinstance(obj, dict):
                continue
            for a in path[:-1]:
                obj = obj.setdefault(a, {})
            obj[path[-1]] = val
    return None


def _nuxt_state(html: str) -> dict:
    m = re.search(r"<script>\s*window\.__NUXT__\s*=\s*(.*?)</script>", html, re.S)
    if not m:
        return {}
    return parse_nuxt(m.group(1)) or {}

# ---------------------------------------------------------------------------------------------------------------


def _hu(d, default=""):
    if isinstance(d, dict):
        return d.get("hu") or d.get("en") or next((v for v in d.values() if v), default)
    return d or default


def parse(payload: str, now: datetime) -> list[Job]:
    data = (_nuxt_state(payload).get("data") or {})
    lists = [v for k, v in data.items() if k.startswith("jobs-list") and isinstance(v, dict)]
    jobs = []
    for lst in lists:
        for j in lst.get("data") or []:
            try:
                slug = _hu(j.get("slug"))
                company = j.get("company") or {}
                title = clean_text(_hu(j.get("name")))
                if not j.get("id") or not slug or not title or not company.get("slug"):
                    continue
                tags = j.get("tags") or {}
                locs = [_hu(x.get("name")) for x in ((tags.get("office_location") or {}).get("data") or [])]
                posted = parse_iso(j.get("started_at"))
                extra = {"category": _hu(((tags.get("job_category") or {}).get("name"))),
                         "level": _hu(((tags.get("job_level") or {}).get("name")))}
                sal = ((j.get("boxes") or {}).get("job_salary") or {}).get("data") or {}
                if sal.get("salary_from") or sal.get("salary_to"):
                    extra["salary"] = f"{sal.get('salary_from', '')}-{sal.get('salary_to', '')} " \
                                      f"{(sal.get('currency') or '').upper()}/{sal.get('salary_period', '')}"
                jobs.append(Job(source=NAME, source_id=str(j["id"]), title=title, company=company.get("name") or "",
                                location=", ".join(x for x in locs if x),
                                url=f"{BASE}/hu/job/{company['slug']}/{slug}", posted_at=posted,
                                posted_precision="time" if posted else "none",
                                seniority_hint=extra["level"] or "", extra={k: v for k, v in extra.items() if v}))
            except Exception:
                continue
    return jobs


def parse_detail(html: str) -> str:
    """Job page -> description text from its JSON-LD JobPosting ("" if none)."""
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        for item in d if isinstance(d, list) else [d]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return clean_text(item.get("description") or "")
    return ""


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    found: dict[str, Job] = {}
    for query in cfg.get("searches") or SEARCHES:
        resp = http.get(URL.format(query=query))
        for job in parse(resp.text, ctx.now):
            found.setdefault(job.source_id, job)
    fresh = [j for j in found.values() if j.posted_at and j.posted_at >= ctx.since]
    for job in sorted(fresh, key=lambda j: j.posted_at, reverse=True)[:MAX_DETAILS]:
        try:
            job.description = parse_detail(http.get(job.url).text)
        except BudgetExceeded:
            break
        except SourceError as exc:   # one dead job page is not worth failing the source for
            ctx.log(f"{NAME}: detail {job.url}: {exc}")
    return list(found.values())
