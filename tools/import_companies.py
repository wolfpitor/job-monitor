"""Convert the company Excel (sheet "Companies") into companies.yaml.

The Excel's personal "Why it fits you" notes stay in the Excel: this repository is public.

  python -m tools.import_companies path/to/file.xlsx            # writes companies.yaml (keeps existing feeds)

Existing entries in companies.yaml keep their feed / watch / aliases; new rows are appended.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

CITY_KEYS = {"budapest": "budapest", "munich": "munich", "madrid": "madrid", "lisbon": "lisbon",
             "amsterdam": "amsterdam", "vienna": "vienna", "all cities": "all"}
CATEGORY = {"beauty": "beauty", "fmcg": "fmcg", "luxury": "luxury", "retail": "retail", "startup": "startup",
            "sport": "sport", "agency – marketing": "agency", "agency – pr": "agency_pr",
            "agency – events/sport": "agency_events"}
LEGAL = r"\b(kft|zrt|nyrt|bt|gmbh|ag|se|kgaa|co|kg|sa|s\.a|sl|s\.l|lda|bv|b\.v|nv|inc|ltd|llc|plc|group|groupe|" \
        r"holding|international|company|hungary|magyarország|magyarorszag|germany|deutschland|spain|españa|espana|" \
        r"iberia|portugal|netherlands|nederland|austria|österreich|osterreich|emea|europe|the|budapest|munich|münchen|" \
        r"muenchen|madrid|lisbon|lisboa|amsterdam|vienna|wien|hq|global)\b"
GENERIC = {"consumer brands", "consumer", "brands", "retail", "marketing", "agency", "sports", "media"}


def norm(name: str) -> str:
    s = name.lower().replace("&", " and ").replace("’", "'")
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(LEGAL, " ", s)
    s = re.sub(r"[^\w' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def aliases_for(name: str) -> list[str]:
    """Names the company may appear under on job boards."""
    out = {norm(name)}
    base = re.sub(r"\(.*?\)", "", name)
    for part in re.split(r"/| – | - ", base):
        n = norm(part)
        if len(n) >= 3:
            out.add(n)
    for inner in re.findall(r"\((.*?)\)", name):          # "Beiersdorf (NIVEA) Hungary" -> nivea
        for part in re.split(r",|/", inner):
            n = norm(part)
            if len(n) >= 3 and not re.match(r"^(near|about|hq|owned)", n):
                out.add(n)
    return sorted(a for a in out if a and a not in GENERIC)


def fold(s: str) -> str:
    """Lower case without accents: "L'Oréal" -> "l'oreal"."""
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(ch))


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(norm(name))).strip("-")[:40]


def read_excel(path: str) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["Companies"]
    rows = list(ws.iter_rows(values_only=True))
    head = [str(h or "").strip().lower() for h in rows[0]]
    out = []
    for r in rows[1:]:
        if not any(r):
            continue
        d = {head[i]: (str(v).strip() if v is not None else "") for i, v in enumerate(r) if i < len(head)}
        if not d.get("company"):
            continue
        city = CITY_KEYS.get(d.get("city", "").lower(), d.get("city", "").lower())
        where = d.get("where to check", "")
        careers = ""
        linkedin = ""
        if where.lower().startswith("linkedin"):
            linkedin = where.split(":", 1)[-1].strip() if ":" in where else d["company"]
        else:
            careers = re.split(r"\s|\(", where)[0]
            if careers and not careers.startswith("http"):
                careers = "https://" + careers
        out.append({
            "id": f"{city}-{slug(d['company'])}",
            "name": d["company"],
            "city": city,
            "category": CATEGORY.get(d.get("category", "").lower(), d.get("category", "").lower()),
            "priority": d.get("priority") or "C",
            "aliases": aliases_for(d["company"]),
            "careers": careers,
            "linkedin_name": linkedin,
            "roles": d.get("roles to look for", ""),
            "language": d.get("language", ""),
        })
    return out


def main(argv: list[str]) -> None:
    src = argv[0]
    target = Path(argv[1] if len(argv) > 1 else "companies.yaml")
    existing = {}
    if target.exists():
        for c in (yaml.safe_load(target.read_text(encoding="utf-8")) or {}).get("companies", []):
            existing[c["id"]] = c
    merged = []
    for c in read_excel(src):
        old = existing.pop(c["id"], None)
        if old:
            for k in ("feed", "feeds", "watch", "aliases", "note"):
                if k in old:
                    c[k] = old[k]
        merged.append(c)
    merged.extend(existing.values())          # entries added by hand stay
    header = ("# Companies watched by the job monitor. Edit on GitHub and commit.\n"
              "# city: budapest | munich | madrid | lisbon | amsterdam | vienna   priority: A (top) | B | C\n"
              "# category: beauty | fmcg | luxury | retail | sport | startup | agency | agency_pr | agency_events\n"
              "# aliases: names the company appears under on job boards (lower case, without Kft/GmbH/...)\n"
              "# feed: the company's own job feed (see README, 'Company feeds'); watch: a careers page compared daily\n")
    target.write_text(header + yaml.safe_dump({"companies": merged}, allow_unicode=True, sort_keys=False,
                                              width=120), encoding="utf-8")
    print(f"{len(merged)} companies written to {target}")


if __name__ == "__main__":
    main(sys.argv[1:])
