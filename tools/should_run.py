"""Decide whether GitHub's own (backup) schedule should run the daily job.

cron-job.org starts the daily run at 07:15 Budapest time. GitHub's schedule is a backup at 07:45: it only runs the
job when no daily run has happened yet today (Budapest date), so a cron-job.org problem never costs a morning and
the email is never sent twice.

  python -m tools.should_run "<cron expression of the schedule that fired>"
Prints go=true / go=false (for $GITHUB_OUTPUT) and the reason.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Budapest")
STATE = Path(__file__).resolve().parents[1] / "data" / "state.json"
WANTED_LOCAL_HOUR = 7          # the backup fires at 07:45 Budapest time


def decide(cron: str, now: datetime, last_run: str | None) -> tuple[bool, str]:
    utc_hour = int(cron.split()[1])
    offset = int(now.astimezone(TZ).utcoffset().total_seconds() // 3600)
    local_hour = (utc_hour + offset) % 24
    if local_hour != WANTED_LOCAL_HOUR:
        return False, f"this schedule is {local_hour}:45 Budapest time (the other season's entry): skipped"
    today = now.astimezone(TZ).date()
    if last_run:
        last = datetime.fromisoformat(last_run).astimezone(TZ)
        if last.date() == today:
            return False, f"a daily run already happened today at {last:%H:%M}: nothing to do"
    return True, "no daily run yet today: running it now (cron-job.org did not start it)"


def main(argv: list[str]) -> None:
    cron = argv[0] if argv else "45 5 * * *"
    last_run = None
    if STATE.exists():
        last_run = json.loads(STATE.read_text(encoding="utf-8")).get("last_run")
    go, why = decide(cron, datetime.now(timezone.utc), last_run)
    print(f"go={'true' if go else 'false'}")
    print(why, file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
