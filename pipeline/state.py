"""What the monitor remembers between runs (data/state.json, committed back to the repo).

- last_run: when the previous successful daily run started (the freshness window starts there, minus overlap)
- emailed: job ids and fingerprints already emailed, with the date (forgotten after remember_days)
- snapshots: for sources without posting dates, the ids listed last time (a job not listed before is new)
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from pipeline.filters import company_norm, fold
from sources.base import Job

EMPTY = {"last_run": None, "emailed": {}, "fingerprints": {}, "snapshots": {}, "sources_seen": {}}


def load(path: Path) -> dict:
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        return {**json.loads(json.dumps(EMPTY)), **data}
    return json.loads(json.dumps(EMPTY))


def save(state: dict, path: Path, today: date, remember_days: int) -> None:
    cutoff = (today - timedelta(days=remember_days)).isoformat()
    for key in ("emailed", "fingerprints"):
        state[key] = {k: v for k, v in state[key].items() if v >= cutoff}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def short(uid: str) -> str:
    return hashlib.sha1(uid.encode("utf-8")).hexdigest()[:14]


def clean_title(title: str) -> str:
    t = fold(title)
    t = re.sub(r"\((?:m|w|f|d|x|h|mwd|all genders?|alle|gn\*?|w/m/d|m/w/d|m/f/d|f/m/d|m/w/x|w/m/x|h/m|m/f|m/v)[^)]*\)", " ", t)
    t = re.sub(r"\b(m/w/d|m/f/d|f/m/d|w/m/d|m/w/x|all genders|h/m|m/v)\b", " ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def fingerprint(job: Job) -> str:
    return short(f"{company_norm(job.company)}|{clean_title(job.title)}|{job.city}")


def already_emailed(state: dict, job: Job) -> bool:
    return short(job.uid) in state["emailed"] or fingerprint(job) in state["fingerprints"]


def mark_emailed(state: dict, job: Job, today: date) -> None:
    state["emailed"][short(job.uid)] = today.isoformat()
    state["fingerprints"][fingerprint(job)] = today.isoformat()
    for other in job.extra.get("also", []):
        state["emailed"][short(other["uid"])] = today.isoformat()


def new_in_snapshot(state: dict, source: str, job: Job) -> bool | None:
    """For undated sources: True if the job was not listed last time, None on the source's first run."""
    snap = state["snapshots"].get(source)
    if snap is None:
        return None
    return short(job.uid) not in set(snap)


def update_snapshot(state: dict, source: str, jobs: list[Job], ok: bool) -> None:
    ids = sorted({short(j.uid) for j in jobs})
    old = state["snapshots"].get(source)
    if not ok:
        return
    if old and len(ids) < 0.5 * len(old):
        ids = sorted(set(ids) | set(old))      # a half-empty answer is more likely a glitch than mass removal
    state["snapshots"][source] = ids


def merge_duplicates(jobs: list[Job]) -> list[Job]:
    """The same job found on several sources -> one job, the richest copy, with the others under extra['also']."""
    rank = {"ats": 0, "profession.hu": 1, "Indeed": 2, "LinkedIn": 3}
    groups: dict[str, list[Job]] = {}
    for j in jobs:
        groups.setdefault(fingerprint(j), []).append(j)
    out = []
    for group in groups.values():
        group.sort(key=lambda j: (rank.get("ats" if j.company_key and j.extra.get("from_feed") else j.source, 2),
                                  -len(j.description)))
        main = group[0]
        if not main.description:
            main.description = max((g.description for g in group), key=len)
        if not main.apply_url:
            main.apply_url = next((g.apply_url for g in group if g.apply_url), "")
        dates = [g.posted_at for g in group if g.posted_at and g.posted_precision == "time"]
        if dates and main.posted_precision != "time":
            main.posted_at, main.posted_precision = min(dates), "time"
        seen_src = {main.source}
        also = []
        for g in group[1:]:
            if g.source not in seen_src:
                also.append({"source": g.source, "url": g.url, "uid": g.uid})
                seen_src.add(g.source)
        main.extra["also"] = also
        out.append(main)
    return out
