"""LinkedIn for one city, run as one job of a parallel GitHub Actions matrix.

LinkedIn refuses bursts from one server address; every matrix job runs on its own machine, so splitting the
searches by city keeps each address under the limit. The main run collects the files (run.py, LINKEDIN_RESULTS).

  python -m tools.linkedin_shard --city budapest [--backfill 3] [--out out/linkedin]
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import run
from pipeline import state as st
from sources import linkedin
from sources.base import UTC, Context


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True)
    ap.add_argument("--backfill", type=int, default=0)
    ap.add_argument("--out", default="out/linkedin")
    args = ap.parse_args(argv)
    cfg, companies = run.load_config()
    city = next(c for c in cfg["cities"] if c["key"] == args.city)
    cfg["cities"] = [city]
    li = cfg["sources"]["linkedin"]
    li["max_details"] = int((li.get("max_details_by_city") or {}).get(city["key"], li.get("max_details_per_city", 60)))
    li["budget_seconds"] = int(li.get("budget_seconds_per_city", 1800))
    li["backoff_seconds"] = list(li.get("backoff_seconds_per_city") or li.get("backoff_seconds") or [60, 120])
    now = datetime.now(UTC)
    since = run.compute_since(cfg, st.load(run.STATE), now, args.backfill)
    ctx = Context(config=cfg, companies=companies, now=now, since=since, log=run.log)
    out = {"city": city["key"], "jobs": [], "warning": "", "error": ""}
    try:
        jobs = linkedin.fetch(ctx, ctx.http(li), keep=run.make_linkedin_keep(cfg, companies))
        out["jobs"] = [j.to_dict() for j in jobs]
        with_desc = sum(1 for j in jobs if j.description)
        run.log(f"[linkedin {city['key']}] {len(jobs)} jobs, {with_desc} with description")
    except Exception as exc:                        # saved, so the main run can show it in the footer
        out["error"] = f"{type(exc).__name__}: {exc}"[:250]
        run.log(f"[linkedin {city['key']}] FAILED: {out['error']}")
    out["warning"] = (ctx.state.get("warnings") or {}).get("LinkedIn", "")
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{city['key']}.json").write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
