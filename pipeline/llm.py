"""AI reading of each candidate job: fit, seniority, industry, a short line about the company, what the role is
about (max 3 bullets), the must-have requirements (max 3 bullets) and the languages required.

A chain of free models, so one exhausted free tier never leaves the email without bullets:
  1. Gemini models (GEMINI_API_KEY, Google AI Studio free tier)
  2. Gemma models on the same key (separate, much larger free daily allowance; no JSON mode, so the answer is
     parsed from text)
  3. GitHub Models (free for every GitHub account; in Actions the workflow's own token with `models: read`)
A model that answers "limit reached" twice is dropped for the rest of the run and the next one takes over.
Jobs that still get no answer are handled by pipeline/extract_bullets.py (no AI) in run.py.
"""
from __future__ import annotations

import json
import os
import re
import time

import requests

GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GITHUB = "https://models.github.ai/inference/chat/completions"

DEFAULT_PROFILE = ("an early-career marketing professional (1-3 years of experience) in brand, trade and "
                   "key-account marketing, events and sponsorship")
PROMPT = """You screen job postings for one candidate. Profile: {profile}. Target roles: brand marketing (assistant / junior brand manager, brand specialist), marketing specialist /
coordinator / executive, trade, shopper, customer and retail marketing, consumer marketing & CRM, junior key account /
sales executive / business development / commercial associate in consumer goods, category assistant / specialist,
PR & communications, influencer marketing, event and experiential marketing, junior project manager (events,
marketing), partnerships & sponsorship, agency-side account executive / junior account manager / client service.
Preferred industries, best first: beauty & cosmetics, FMCG (food, drinks, personal care; health/sport-related a plus),
luxury & premium fashion, sports (brands, clubs, leagues, events, media, fitness), marketing / PR / event agencies,
consumer startups.

For every posting return an object with:
- id: unchanged
- relevance (be strict, most postings are not a fit):
  3 = one of the target roles at a consumer brand, retailer, marketing / PR / event agency, sports organisation,
      luxury, fashion or beauty company, or a consumer startup
  2 = a target role at another consumer-facing company (media, entertainment, hospitality, travel, consumer apps),
      or a close adjacent marketing / communications role in the preferred industries
  1 = a target-like title but in B2B / industrial / IT / software / SaaS / crypto / fintech / banking / insurance /
      pharma / medical / real estate / logistics / security or public-safety tech / market research & data
      companies; or customer service, call centre, shop-floor sales, admin, health & safety, HR, content
      moderation, affiliate, data or performance-marketing roles
  0 = not a marketing / sales / communications / events role at all
- reason: when relevance is 0 or 1, max 8 words on why (e.g. "B2B forklift sales", "call-centre role");
  otherwise ""
- seniority, judged by the experience the posting asks for and the real scope of the job, NOT by the word "Senior"
  in the title (many "Senior Specialist / Senior Account Executive" roles ask 2-3 years): "internship", "entry"
  (0-1 years, junior, assistant, trainee, graduate), "specialist" (1-3 years), "manager" (3-5 years, or a real
  manager role leading people or a budget), "senior" (more than 5 years, or lead / head / director of a team)
- years_min: minimum years of experience asked, a number, or null if not stated
- industry: "beauty", "fmcg", "luxury", "sport", "agency", "startup", "retail" or "other" (judge the employer; for a
  recruiter's post judge the client if named)
- company_info: what the employer is, max 8 words, e.g. "French beauty group (L'Oréal Paris, Garnier)",
  "Independent creative agency, FMCG clients", "Recruiter, client: FMCG drinks brand"; use what you know about
  well-known companies, otherwise only the posting
- role: up to 3 very short English bullets (max 12 words each) on what the person will actually do, concrete
  (brands, channels, clients), no filler
- requirements: up to 3 very short English bullets (max 10 words each) with the real must-haves (years, field,
  degree, skills, tools); not languages (they go below), not "team player"
- languages_required: languages the job requires, lower-case English names (e.g. ["english","spanish"]); a language
  that is only "a plus" is not required
Write only what the posting supports. Answer with JSON only: {"jobs": [ ... one object per posting ... ]}.
Postings (JSON):
"""

SCHEMA = {
    "type": "OBJECT",
    "properties": {"jobs": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "STRING"},
            "relevance": {"type": "INTEGER"},
            "seniority": {"type": "STRING"},
            "years_min": {"type": "NUMBER", "nullable": True},
            "industry": {"type": "STRING"},
            "company_info": {"type": "STRING"},
            "role": {"type": "ARRAY", "items": {"type": "STRING"}},
            "requirements": {"type": "ARRAY", "items": {"type": "STRING"}},
            "languages_required": {"type": "ARRAY", "items": {"type": "STRING"}},
            "reason": {"type": "STRING"},
        },
        "required": ["id", "relevance", "seniority", "industry", "role", "requirements"],
    }}},
    "required": ["jobs"],
}


class Retryable(Exception):
    """Rate limit / overloaded: wait once, then give the next model a go."""


class ModelGone(Exception):
    """Model unknown, not allowed or no key: skip it."""


def _parse_jobs(text: str) -> list[dict]:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0] or [0])
    data = json.loads(text[start:])
    if isinstance(data, dict):
        data = data.get("jobs") or next((v for v in data.values() if isinstance(v, list)), [])
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def prompt() -> str:
    """The candidate profile can be set privately with a CANDIDATE_PROFILE secret (the repository is public)."""
    profile = os.environ.get("CANDIDATE_PROFILE", "").strip() or DEFAULT_PROFILE
    return PROMPT.replace("{profile}", profile)


def _gemini(model: str, items: list[dict]) -> list[dict]:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ModelGone("no GEMINI_API_KEY")
    body = {"contents": [{"parts": [{"text": prompt() + json.dumps(items, ensure_ascii=False)}]}],
            "generationConfig": {"temperature": 0}}
    if not model.startswith("gemma"):                 # Gemma has no JSON mode: the text answer is parsed
        body["generationConfig"].update(responseMimeType="application/json", responseSchema=SCHEMA)
    resp = requests.post(GEMINI.format(model=model), headers={"x-goog-api-key": key}, json=body, timeout=180)
    if resp.status_code in (429, 500, 502, 503, 504):
        raise Retryable(f"{model}: HTTP {resp.status_code}")
    if resp.status_code in (400, 403, 404):
        raise ModelGone(f"{model}: HTTP {resp.status_code} {resp.text[:120]}")
    resp.raise_for_status()
    parts = resp.json()["candidates"][0]["content"]["parts"]
    return _parse_jobs("".join(p.get("text", "") for p in parts))


def _github(model: str, items: list[dict]) -> list[dict]:
    token = (os.environ.get("GITHUB_MODELS_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token:
        raise ModelGone("no GitHub token for GitHub Models")
    body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt() + json.dumps(items, ensure_ascii=False)}]}
    resp = requests.post(GITHUB, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                         json=body, timeout=180)
    if resp.status_code in (429, 500, 502, 503, 504):
        raise Retryable(f"github/{model}: HTTP {resp.status_code}")
    if resp.status_code in (400, 401, 403, 404, 410, 413, 422):
        raise ModelGone(f"github/{model}: HTTP {resp.status_code} {resp.text[:120]}")
    resp.raise_for_status()
    try:
        content = resp.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError):
        raise ModelGone(f"github/{model}: unexpected answer {resp.text[:80]!r}")
    return _parse_jobs(content)


def discover_gemma(key: str) -> list[str]:
    """Current Gemma models on the Gemini API, largest first (names change between generations)."""
    try:
        resp = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                            headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
        names = [m["name"].removeprefix("models/") for m in resp.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    except Exception:
        return []
    gemma = [n for n in names if n.startswith("gemma") and "-it" in n and "e2b" not in n and "e4b" not in n]

    def size(n: str) -> int:
        m = re.search(r"(\d+)b", n)
        return int(m.group(1)) if m else 0
    return sorted(gemma, key=lambda n: (-size(n), n))[:3]


def chain(cfg: dict) -> list[tuple[str, str]]:
    out = [("gemini", m) for m in cfg.get("models", [])]
    out += [("gemini", m) for m in cfg.get("gemma_models", [])]
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key and cfg.get("discover_gemma", True):
        out += [("gemini", m) for m in discover_gemma(key) if ("gemini", m) not in out]
    out += [("github", m) for m in cfg.get("github_models", [])]
    return list(dict.fromkeys(out))


def enrich(items: list[dict], cfg: dict, budget_seconds: float | None = None) -> tuple[dict[str, dict], str]:
    """items: [{"id", "title", "company", "location", "text"}]. Returns ({id: fields}, status line)."""
    if not items:
        return {}, "AI not needed"
    providers = chain(cfg)
    batch_size = int(cfg.get("batch_size", 10))
    deadline = time.monotonic() + (budget_seconds or cfg.get("budget_seconds", 1200))
    results: dict[str, dict] = {}
    errors: list[str] = []
    used: dict[str, int] = {}
    for start in range(0, len(items), batch_size):
        batch = items[start:start + batch_size]
        while providers and time.monotonic() < deadline:
            kind, model = providers[0]
            call = _gemini if kind == "gemini" else _github
            try:
                try:
                    rows = call(model, batch)
                except Retryable as exc:
                    errors.append(str(exc))
                    time.sleep(15)
                    rows = call(model, batch)
            except (Retryable, ModelGone) as exc:
                errors.append(str(exc))
                providers.pop(0)                      # limit reached / not available: next model
                continue
            except Exception as exc:                  # a cut-off or malformed answer: next model for this batch
                errors.append(f"{model}: {type(exc).__name__}: {str(exc)[:80]}")
                providers.append(providers.pop(0))
                if len(errors) > 40:
                    break
                continue
            for row in rows:
                if row.get("id"):
                    results[str(row["id"])] = row
            used[model] = used.get(model, 0) + len(rows)
            time.sleep(float(cfg.get("pause_seconds", 4)))
            break
        if not providers or time.monotonic() >= deadline:
            break
    names = ", ".join(f"{m} {n}" for m, n in used.items())
    status = f"AI: {len(results)}/{len(items)} jobs" + (f" ({names})" if names else "")
    if len(results) < len(items):
        status += f"; the rest summarised without AI" + (f" (last error: {errors[-1][:100]})" if errors else "")
    return results, status
