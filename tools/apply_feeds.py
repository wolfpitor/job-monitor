"""Write detected feeds / careers pages and new companies into companies.yaml, keeping its layout.

  python -m tools.apply_feeds results.yaml [more.yaml ...] [--new new_companies.yaml] [--dry-run]

results: [{id, feed: {...}} | {id, watch: url} | {id, unsupported: {type: oracle, endpoint: url}} | {id, none: why}]
new companies: [{name, city, category, priority, aliases, website, careers, ats_hint, note}]
Existing feed / watch entries are kept (never overwritten).
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPANIES = ROOT / "companies.yaml"


def flow(d: dict) -> str:
    parts = []
    for k, v in d.items():
        if isinstance(v, bool):
            parts.append(f"{k}: {'true' if v else 'false'}")
        elif isinstance(v, (int, float)):
            parts.append(f"{k}: {v}")
        elif k == "type":
            parts.append(f"{k}: {v}")
        else:
            parts.append(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
    return "{" + ", ".join(parts) + "}"


def oracle_feed(endpoint: str) -> dict | None:
    host = re.match(r"(https://[^/]+)", endpoint or "")
    site = re.search(r"siteNumber=([A-Za-z0-9_]+)|/sites/([A-Za-z0-9_]+)", endpoint or "")
    if host and site:
        return {"type": "oracle", "url": host.group(1), "site": site.group(1) or site.group(2)}
    return None


def insert_key(text: str, cid: str, key: str, value: str) -> tuple[str, bool]:
    lines = text.split("\n")
    try:
        start = lines.index(f"- id: {cid}")
    except ValueError:
        return text, False
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- id: ")), len(lines))
    block = lines[start:end]
    if any(l.startswith(f"  {key}:") for l in block) or (key == "watch" and any(l.startswith("  feed:") for l in block)):
        return text, False
    at = next((i for i, l in enumerate(block) if l.startswith("  careers:")), None)
    at = (at + 1) if at is not None else len(block)
    block.insert(at, f"  {key}: {value}")
    return "\n".join(lines[:start] + block + lines[end:]), True


def slug(name: str) -> str:
    from tools.import_companies import slug as s
    return s(name)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="*")
    ap.add_argument("--new", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    text = COMPANIES.read_text(encoding="utf-8")
    counts = {"feed": 0, "watch": 0, "oracle": 0, "skipped": 0, "new": 0}
    for path in args.results:
        for r in yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []:
            cid = r.get("id")
            feed = r.get("feed")
            if not feed and isinstance(r.get("unsupported"), dict) and r["unsupported"].get("type") == "oracle":
                feed = oracle_feed(r["unsupported"].get("endpoint", ""))
                if feed:
                    counts["oracle"] += 1
            if isinstance(feed, dict) and feed.get("type"):
                text, ok = insert_key(text, cid, "feed", flow(feed))
                counts["feed" if ok else "skipped"] += 1
            elif r.get("watch"):
                text, ok = insert_key(text, cid, "watch", json.dumps(r["watch"]))
                counts["watch" if ok else "skipped"] += 1
    if args.new:
        from pipeline.filters import fold
        data = yaml.safe_load(text)["companies"]
        known = {fold(a) for c in data for a in (c.get("aliases") or []) + [c["name"]]}
        ids = {c["id"] for c in data}
        lines = []
        for c in yaml.safe_load(Path(args.new).read_text(encoding="utf-8")) or []:
            names = {fold(a) for a in (c.get("aliases") or []) + [c["name"]]}
            cid = f"{c['city']}-{slug(c['name'])}"
            if names & known or cid in ids or c.get("city") not in ("budapest", "munich", "madrid", "lisbon",
                                                                    "amsterdam", "vienna"):
                continue
            ids.add(cid)
            known |= names
            q = lambda v: json.dumps(v or "", ensure_ascii=False)
            block = [f"- id: {cid}", f"  name: {q(c['name'])}", f"  city: {c['city']}",
                     f"  category: {c.get('category', 'agency')}", f"  priority: {c.get('priority', 'C')}", "  aliases:"]
            block += [f"  - {q(a)}" for a in (c.get("aliases") or [c["name"].lower()])]
            block.append(f"  careers: {q(c.get('careers') or c.get('website'))}")
            hint = c.get("ats_hint") or ""
            if isinstance(c.get("feed"), dict):
                block.append(f"  feed: {flow(c['feed'])}")
            elif c.get("careers") and not hint:
                block.append(f"  watch: {q(c['careers'])}")
            block += ["  linkedin_name: ''", f"  note: {q(c.get('note'))}", "  added: research (Nov 2026)"]
            lines.append("\n".join(block))
            counts["new"] += 1
        if lines:
            text = text.rstrip("\n") + "\n" + "\n".join(lines) + "\n"
    yaml.safe_load(text)                     # still valid YAML
    if not args.dry_run:
        COMPANIES.write_text(text, encoding="utf-8")
    print(counts)


if __name__ == "__main__":
    main()
