from datetime import datetime, timezone

from tools.should_run import decide

WINTER_MORNING = datetime(2026, 11, 30, 6, 50, tzinfo=timezone.utc)   # 07:50 Budapest (UTC+1)
SUMMER_MORNING = datetime(2026, 7, 1, 5, 50, tzinfo=timezone.utc)     # 07:50 Budapest (UTC+2)


def test_runs_when_no_run_today():
    go, _ = decide("45 6 * * *", WINTER_MORNING, "2026-11-29T06:15:00+00:00")
    assert go


def test_skips_when_already_ran_today():
    go, why = decide("45 6 * * *", WINTER_MORNING, "2026-11-30T06:16:00+00:00")
    assert not go and "already" in why


def test_skips_the_other_seasons_entry():
    assert not decide("45 5 * * *", WINTER_MORNING, None)[0]      # 06:45 in winter
    assert decide("45 5 * * *", SUMMER_MORNING, None)[0]          # 07:45 in summer
    assert not decide("45 6 * * *", SUMMER_MORNING, None)[0]      # 08:45 in summer


def test_runs_on_first_ever_day():
    assert decide("45 6 * * *", WINTER_MORNING, None)[0]
