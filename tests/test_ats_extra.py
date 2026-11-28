"""Adapters added for PepsiCo (Jibe) and Beiersdorf's own job board."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from sources.ats import beiersdorf, jibe

FIX = Path(__file__).parent / "fixtures" / "ats"
NOW = datetime(2026, 11, 28, tzinfo=timezone.utc)
COUNTRIES = ["HU", "DE", "ES", "PT", "NL", "AT"]


def feed(**kw):
    return {"_company_name": "X", "_company_id": "x", "_countries": COUNTRIES, **kw}


def test_jibe_parse():
    data = json.loads((FIX / "jibe.json").read_text(encoding="utf-8"))
    jobs = jibe.parse(data, feed(type="jibe", url="https://www.pepsicojobs.com"), NOW)
    assert len(jobs) == 4
    assert all(j.title and j.posted_at and "Spain" in j.location and j.description for j in jobs)
    assert jobs[0].url.startswith("https://www.pepsicojobs.com/jobs/")


def test_beiersdorf_parse():
    jobs = beiersdorf.parse((FIX / "beiersdorf.html").read_text(encoding="utf-8"), feed(type="beiersdorf"), NOW)
    assert len(jobs) >= 5
    assert all(j.title and "Germany" in j.location and re.match(r"https://www\.beiersdorf\.(com|de)/(career|karriere)/jobs/", j.url)
               for j in jobs)


def test_douglas_parse():
    from sources.ats import douglas
    jobs = douglas.parse(json.loads((FIX / "douglas.json").read_text(encoding="utf-8")), feed(type="douglas"), NOW)
    assert len(jobs) == 4 and all(j.title and j.posted_at and j.url for j in jobs)


def test_dm_parse():
    from sources.ats import dm
    jobs = dm.parse(json.loads((FIX / "dm.json").read_text(encoding="utf-8")),
                    feed(type="dm", url="https://www.dm-jobs.hu", country="hu"), NOW)
    assert len(jobs) == 4 and all("Hungary" in j.location and j.url.startswith("https://www.dm-jobs.hu/") for j in jobs)


def test_henkel_parse():
    from sources.ats import henkel
    jobs = henkel.parse(json.loads((FIX / "henkel.json").read_text(encoding="utf-8")), feed(type="henkel"), NOW)
    assert jobs and all(j.url.startswith("https://www.henkel.com/careers/") and j.location for j in jobs)
