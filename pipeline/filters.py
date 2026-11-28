"""Which jobs make it into the email, and how they are grouped and sorted.

Rule-based first (fast, free, explainable); the LLM step can refine seniority, languages and industry later.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from sources.base import TZ, Job

COUNTRY_WORDS = {
    "HU": ["hungary", "magyarorszag", "ungarn"],
    "DE": ["germany", "deutschland", "alemania"],
    "ES": ["spain", "espana", "espanha"],
    "PT": ["portugal"],
    "NL": ["netherlands", "nederland", "the netherlands", "niederlande"],
    "AT": ["austria", "osterreich", "oesterreich"],
}
INDUSTRY_ORDER = ["beauty", "fmcg", "luxury", "sport", "agency", "startup"]   # your preference, best first
# "retail" (beauty / department-store retail) ranks with beauty in the email; see CATEGORY_TO_INDUSTRY
CATEGORY_TO_INDUSTRY = {"beauty": "beauty", "fmcg": "fmcg", "luxury": "luxury", "retail": "beauty",
                        "sport": "sport", "startup": "startup", "agency": "agency", "agency_pr": "agency",
                        "agency_events": "agency"}
INDUSTRY_WORDS = {
    "beauty": r"cosmetic|kozmetik|kosmetik|cosmétic|cosmetica|beauty|skincare|skin care|make-?up|fragrance|parfum|"
              r"perfum|haircare|hair care|drogerie|drogéria|dermo|personal care",
    "fmcg": r"fmcg|consumer goods|consumer products|\bcpg\b|beverage|drinks|food|snack|confection|brewer|brewery|"
            r"spirits|\bwine\b|coffee|dairy|nutrition|tobacco|élelmiszer|lebensmittel|getränke|alimentaci|bebidas|"
            r"markenartikel|gyorsan forgó",
    "luxury": r"luxury|luxus|luxo|lujo|haute|premium fashion|fashion|apparel|jewel|watch(?:es|maker)|lifestyle brand",
    "sport": r"\bsport|fitness|football|soccer|athlet|running|outdoor|\bclub\b|league|olymp|tennis|motorsport|\bgym\b|"
             r"wellness",
    "agency": r"(?:advertising|creative|pr|media|marketing|communications?|event|digital|brand|influencer) agenc|"
              r"advertising services|marketing services|public relations|events services|ügynökség|werbeagentur|"
              r"agentur für|kommunikationsagentur|eventagentur|pr-agentur|agencia de (?:publicidad|comunicaci|marketing|eventos)|"
              r"agência de (?:publicidade|comunica|marketing|eventos)|reclamebureau|communicatiebureau|mediabureau",
    "retail": r"\bretail(?!\s+bank)|kiskereskedel|einzelhandel|drugstore|department store|supermarket|grocery|"
              r"handelskette|retailer",
    "startup": r"start-?up|scale-?up|d2c|direct-to-consumer",
}
EVIDENCE_INDUSTRIES = ("beauty", "fmcg", "luxury", "sport", "agency", "retail")
LANG_NAMES = {
    "spanish": r"spanish|español|espanol|castellano|spanisch|spanyol",
    "portuguese": r"portuguese|português|portugues|portugiesisch|portugál",
    "dutch": r"dutch|nederlands|niederländisch|holland",
    "french": r"french|français|francais|französisch|francia",
    "italian": r"italian|italiano|italienisch|olasz",
    "polish": r"polish|polski|polnisch|lengyel",
    "czech": r"czech|čeština|tschechisch|cseh",
    "romanian": r"romanian|română|rumänisch|román",
    "german": r"german|deutsch|német|alemán|aleman",
    "hungarian": r"hungarian|magyar|ungarisch",
    "english": r"english|englisch|angol|inglés|ingles|inglês",
}
REQUIRED_NEAR = r"fluen|native|mother tongue|c1|c2|business level|proficien|required|must|excellent|verhandlungssicher|" \
                r"fließend|sehr gute|anyanyelv|tárgyalóképes|felsőfok|kiváló|imprescindible|nativo|fluido|" \
                r"obrigatório|fluente|vloeiend|uitstekend|perfect"
STOP = {
    "spanish": r"\b(de|la|el|los|las|para|con|una|experiencia|empresa|trabajo|funciones|requisitos)\b",
    "portuguese": r"\b(de|da|do|para|com|uma|experiência|empresa|funções|requisitos|não|são)\b",
    "dutch": r"\b(de|het|een|en|van|voor|met|ervaring|wij|jij|bent|werkzaamheden)\b",
    "english": r"\b(the|and|with|for|you|our|experience|will|team|skills)\b",
    "german": r"\b(und|der|die|das|mit|für|sie|wir|erfahrung|ihre|deine)\b",
    "hungarian": r"\b(és|a|az|hogy|vagy|tapasztalat|feladatok|elvárások|munkatárs|cég)\b",
}


def fold(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(ch))


def _any(patterns, text: str) -> list[str]:
    return [p for p in patterns if re.search(p, text, re.I)]


# ----------------------------------------------------------------------------------------------------------- city
def match_city(job: Job, cities: list[dict]) -> str:
    loc = fold(job.location)
    for c in cities:
        for a in c["aliases"]:
            if re.search(r"(^|[^a-z])" + re.escape(fold(a)) + r"([^a-z]|$)", loc):
                return c["key"]
    # "Hungary" / "Germany" only (remote or country-wide posting) found by a search for that city
    sc = job.extra.get("search_city")
    if sc:
        city = next((c for c in cities if c["key"] == sc), None)
        if city and loc.strip(" ,") in COUNTRY_WORDS.get(city["country"], []):
            return sc
        if not loc.strip() and job.source in ("profession.hu",):
            return sc
    return ""


# ----------------------------------------------------------------------------------------------------------- roles
def role_groups(text: str, roles: dict) -> list[str]:
    t = text.lower()
    return [g for g, pats in roles.items() if _any(pats, t)]


def excluded_by_title(title: str, patterns: list[str]) -> str:
    hit = _any(patterns, title.lower())
    return hit[0] if hit else ""


EXPERIENCE_WORD = r"experience|erfahrung|tapasztalat|experiencia|experiência|ervaring|berufserfahrung|praxis"
YEARS = r"(\d{1,2})\s*(?:\+|-|–|to|bis|a|até|tot)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs|év|éves|jahre?n?|años|anos|jaar)"


def min_years(text: str) -> int | None:
    """Smallest 'N years of experience' figure mentioned, if any (None when the text does not say)."""
    t = (text or "").lower()
    best = None
    for m in re.finditer(YEARS, t):
        window = t[max(0, m.start() - 80): m.end() + 80]
        if not re.search(EXPERIENCE_WORD, window):
            continue
        n = int(m.group(1))
        if 0 <= n <= 15:
            best = n if best is None else min(best, n)
    if best is None and re.search(r"nem kell tapasztalat|no experience (?:required|needed)|keine erfahrung|"
                                  r"pályakezdő|berufseinsteiger|recién titulad|recém-licenciad", t):
        best = 0
    return best


def seniority(job: Job, cfg: dict) -> tuple[str, int | None]:
    """-> (tier, years). tier: entry | specialist | manager | excluded"""
    title = job.title.lower()
    years = min_years(job.description)
    hint = (job.seniority_hint or "").lower()
    if re.search(r"internship|director|executive\b", hint) and "executive" not in title:
        return "excluded", years
    if years is not None and years > cfg.get("max_years", 4):
        return "excluded", years
    if _any(cfg.get("entry", []), title) or hint == "entry level":
        tier = "entry"
    elif _any(cfg.get("manager", []), title):
        tier = "manager"
    else:
        tier = "specialist"
    if years is not None and years >= cfg.get("stretch_min_years", 3) and tier != "manager" \
            and not (re.search(r"\bsenior\b|\bsr\.?\b|medior", title) and years <= 3):
        tier = "manager"
    if tier == "manager" and years is not None:
        senior_word = re.search(r"\bsenior\b|\bsr\.?\b|medior", title)
        if years <= 2 or (senior_word and years <= 3):
            tier = "specialist"      # "Manager" / "Senior" in the title, but asks for only a few years
    return tier, years


# ----------------------------------------------------------------------------------------------------------- language
def text_language(text: str) -> str:
    t = (text or "").lower()[:3000]
    if len(t) < 80:
        return ""
    scores = {lang: len(re.findall(p, t)) for lang, p in STOP.items()}
    lang, n = max(scores.items(), key=lambda kv: kv[1])
    return lang if n >= 8 else ""


def required_languages(job: Job) -> list[str]:
    """Languages the posting clearly asks for (explicitly, or by being written in that language)."""
    text = f"{job.title}\n{job.description}"
    t = text.lower()
    out = []
    sentences = re.split(r"(?<=[.!?;•\n])\s+|\n", t)
    for lang, pat in LANG_NAMES.items():
        for sent in sentences:
            if not re.search(pat, sent):
                continue
            if re.search(REQUIRED_NEAR, sent) and not re.search(r"\bplus\b|advantage|előny|von vorteil|wünschenswert|"
                                                                r"valorará|valoriza|is a plus|nice to have", sent):
                out.append(lang)
                break
    written = text_language(job.description)
    if written and written not in out:
        out.append(written)
    if re.search(r"\((?:francia|német|olasz|spanyol|cseh|lengyel|román)\)", t):
        out.append({"francia": "french", "német": "german", "olasz": "italian", "spanyol": "spanish",
                    "cseh": "czech", "lengyel": "polish", "román": "romanian"}[
                        re.search(r"\((francia|német|olasz|spanyol|cseh|lengyel|román)\)", t).group(1)])
    return sorted(set(out))


def needs_other_language(langs: list[str], allowed: list[str]) -> list[str]:
    return [l for l in langs if l not in allowed]


# ----------------------------------------------------------------------------------------------------------- company
def company_norm(name: str) -> str:
    from tools.import_companies import norm
    return fold(norm(name or ""))


def build_company_index(companies: list[dict]) -> list[tuple[str, dict]]:
    idx = []
    for c in companies:
        for a in c.get("aliases") or [c["name"]]:
            a = fold(a)
            if len(a) >= 3:
                idx.append((a, c))
    idx.sort(key=lambda t: -len(t[0]))
    return idx


def match_company(job: Job, index: list[tuple[str, dict]]) -> dict | None:
    if job.company_key:
        return next((c for _, c in index if c["id"] == job.company_key), None)
    n = company_norm(job.company)
    if len(n) < 3:
        return None
    best = None
    for alias, c in index:
        if n == alias or n.startswith(alias + " ") or (len(n) >= 5 and alias.startswith(n + " ")):
            if c["city"] in (job.city, "all"):
                return c
            best = best or c
    return best        # same employer, listed under another city


def industry(job: Job, company: dict | None) -> str:
    if company and CATEGORY_TO_INDUSTRY.get(company.get("category")):
        return CATEGORY_TO_INDUSTRY[company["category"]]
    text = f"{job.company} {job.title} {job.extra.get('industry', '')} {job.description[:2500]}".lower()
    for ind in INDUSTRY_ORDER + ["retail"]:
        if re.search(INDUSTRY_WORDS[ind], text):
            return ind
    return "other"


def in_your_industries(job: Job, company: dict | None) -> bool:
    """Evidence that a broad title (Account Manager, Business Development...) is in one of your industries."""
    if company:
        return True
    return industry(job, None) in EVIDENCE_INDUSTRIES


# ----------------------------------------------------------------------------------------------------------- freshness
def is_fresh(job: Job, since: datetime) -> bool | None:
    """True/False when the posting date is known; None when it is not (decided by the seen-before check)."""
    if not job.posted_at:
        return None
    if job.posted_precision == "day":
        return job.posted_at.astimezone(TZ).date() >= since.astimezone(TZ).date()
    return job.posted_at >= since


def score(job: Job) -> float:
    e = job.extra
    ind = e.get("industry", "other")
    s = (len(INDUSTRY_ORDER) - INDUSTRY_ORDER.index(ind)) if ind in INDUSTRY_ORDER else 0
    s += {"A": 6, "B": 4, "C": 2}.get(e.get("priority", ""), 0)
    s += 3 * float(e.get("relevance", 2))
    s += 1 if e.get("tier") == "specialist" else 0
    return s
