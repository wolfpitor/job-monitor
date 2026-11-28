"""Check every source from where the monitor really runs (GitHub Actions) and detect company career systems.

  python -m tools.probe            # writes out/probe.md (+ out/ats_report.md from tools.detect_ats)

Each source runs with a short time budget; nothing is emailed or saved.
"""
from __future__ import annotations

import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import run
from pipeline import filters
from sources.base import UTC, Context

OUT = Path(__file__).resolve().parents[1] / "out"


def main() -> None:
    cfg, companies = run.load_config()
    # short budgets: this is a reachability check, not a full run
    for key, src in cfg["sources"].items():
        if isinstance(src, dict) and "budget_seconds" in src:
            src["budget_seconds"] = min(src["budget_seconds"], 240 if key in ("ats", "linkedin") else 120)
    cfg["sources"]["linkedin"]["max_details"] = 10
    now = datetime.now(UTC)
    ctx = Context(config=cfg, companies=companies, now=now, since=now - timedelta(days=3), log=run.log,
                  state={"page_watch": {}})
    results = run.run_sources(ctx, run.source_plan(cfg, companies, None))
    lines = ["# Probe", "", f"Run at {now:%Y-%m-%d %H:%M} UTC from {Path.cwd()}", "",
             "| Source | Jobs read | In your cities | With date | With description | Seconds | Error |",
             "|---|---|---|---|---|---|---|"]
    for name, res in sorted(results.items()):
        jobs = res["jobs"]
        in_c = sum(1 for j in jobs if filters.match_city(j, cfg["cities"]))
        dated = sum(1 for j in jobs if j.posted_at)
        desc = sum(1 for j in jobs if len(j.description) > 200)
        lines.append(f"| {name} | {len(jobs)} | {in_c} | {dated} | {desc} | {res['secs']} | {res['error'][:150]} |")
    failed = ctx.state.get("_ats_failed") or []
    if failed:
        lines += ["", "## Company feeds that failed", ""] + [f"- {f}" for f in failed[:80]]
    OUT.mkdir(exist_ok=True)
    try:
        from tools import detect_ats
        t = time.monotonic()
        detect_ats.main(["--budget", "1500"])
        lines += ["", f"Career-system detection finished in {round(time.monotonic() - t)} s: see ats_report.md"]
    except SystemExit:
        pass
    except Exception as exc:
        lines += ["", f"Career-system detection failed: {exc}", "```", traceback.format_exc()[-1500:], "```"]
    (OUT / "probe.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
