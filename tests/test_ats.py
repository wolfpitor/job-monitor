"""ATS adapters: parse() on trimmed real samples (tests/fixtures/ats/) plus the shared helpers.

Fixtures captured live on 2026-11-19: workday (Mondelez), smartrecruiters (Red Bull), greenhouse (DEPT), lever
(Web Summit), ashby (eGym), successfactors (Heineken), avature (McCann), radancy (Unilever), phenom (P&G), join
(yfood). Hand-made from the documented formats: personio, recruitee, teamtailor, workable.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sources.ats import ADAPTERS, _common as C, fetch_company
from sources.ats import (ashby, avature, greenhouse, join, lever, personio, phenom, radancy, recruitee,
                         smartrecruiters, successfactors, teamtailor, workable, workday)
from sources.base import Context, Job

FIX = Path(__file__).parent / "fixtures" / "ats"
NOW = datetime(2026, 11, 19, 18, 0, tzinfo=timezone.utc)
SIX = {"HU", "DE", "ES", "PT", "NL", "AT"}


def load_json(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def feed(type_, **kw):
    return dict(kw, type=type_, _company_id="acme", _company_name="Acme Display Name")


def check_common(jobs: list[Job], type_: str, *, dated=True):
    assert jobs, "no jobs parsed"
    for j in jobs:
        assert j.source == type_
        assert j.source_id.startswith("acme:") and len(j.source_id) > 5
        assert j.company == "Acme Display Name"
        assert j.title and j.url.startswith("http")
        assert j.apply_url
        assert C.country_of(j.location) in SIX, j.location
        assert len(j.description) <= C.DESC_LIMIT
        if j.posted_at is not None:
            assert j.posted_at.tzinfo is not None
            assert j.posted_precision in ("time", "day")
    if dated:
        assert all(j.posted_at for j in jobs)
    assert len({j.source_id for j in jobs}) == len(jobs)


# ---------------------------------------------------------------------------------------------------------- helpers

@pytest.mark.parametrize("text,iso", [
    ("Budapest, Hungary", "HU"), ("Budapest, HU", "HU"), ("Sopron, GS, HU, 9400", "HU"), ("München", "DE"),
    ("Aschheim", "DE"), ("Remote, DE, 10245", "DE"), ("Madrid, Comunidad de Madrid", "ES"), ("Lisboa", "PT"),
    ("PACO DE ARCOS, LISBON, Portugal", "PT"), ("Rotterdam, South Holland", "NL"), ("Leiden, NL, 2312 AT", "NL"),
    ("Wien, AT", "AT"), ("Vienna, Austria", "AT"), ("Germany - Berlin", "DE"), ("Milan, Italy", None),
    ("Stockholm, Sweden", None), ("London", None), ("", None),
])
def test_country_of(text, iso):
    assert C.country_of(text) == iso


def test_with_country():
    assert C.with_country("Aschheim", "DE") == "Aschheim, Germany"
    assert C.with_country("Budapest, Hungary", "HU") == "Budapest, Hungary"
    assert C.with_country("Budapest, HU", "HU") == "Budapest, HU"


@pytest.mark.parametrize("text,ymd", [("13 Nov 2026", (2026, 11, 13)), ("Nov 19, 2026", (2026, 11, 19)),
                                      ("19.11.2026", (2026, 11, 19)), ("2026-11-05", (2026, 11, 5)),
                                      ("5 Okt 2026", (2026, 10, 5)), ("garbage", None)])
def test_parse_date_text(text, ymd):
    d = C.parse_date_text(text)
    assert (d.year, d.month, d.day) == ymd if ymd else d is None


def test_seen_store_baseline_then_new():
    ctx = Context(config={}, companies=[], now=NOW, since=NOW - timedelta(hours=30))
    f = {"type": "radancy", "_company_id": "x"}
    store = C.seen_store(ctx, f)
    first = C.first_seen_dates(store, ["1", "2"], NOW)
    assert first == {"1": None, "2": None}                  # baseline run: nothing is "new"
    later = NOW + timedelta(days=1)
    second = C.first_seen_dates(store, ["1", "2", "3"], later)
    assert second["3"] == later and second["1"] is None
    assert "ats_seen" in ctx.state


def test_registry_complete():
    assert set(ADAPTERS) == {"workday", "smartrecruiters", "greenhouse", "lever", "ashby", "personio", "recruitee",
                             "workable", "join", "teamtailor", "successfactors", "avature", "radancy", "phenom", "oracle", "jibe", "beiersdorf"}
    for t, m in ADAPTERS.items():
        assert m.TYPE == t and callable(m.parse) and callable(m.fetch)


# ---------------------------------------------------------------------------------------------------------- workday

def test_workday_split_url():
    assert workday.split_url("https://mdlz.wd3.myworkdayjobs.com/External") == \
        ("https://mdlz.wd3.myworkdayjobs.com", "mdlz", "External")
    assert workday.split_url("https://nike.wd1.myworkdayjobs.com/en-US/nke/") == \
        ("https://nike.wd1.myworkdayjobs.com", "nike", "nke")


@pytest.mark.parametrize("text,days", [("Posted Today", 0), ("Posted Yesterday", 1), ("Posted 3 Days Ago", 3),
                                       ("Posted 30+ Days Ago", 30)])
def test_workday_posted_on(text, days):
    dt, prec = workday.posted_from_text(text, NOW)
    assert prec == "day"
    assert (NOW.astimezone(C.TZ).date() - dt.date()).days == days


def test_workday_country_facets():
    data = load_json("workday.json")
    param, found = workday.country_facets(data["first"], sorted(SIX))
    assert param == "locationCountry"
    assert set(found) == SIX - {"PT"}            # Mondelez lists no Portugal jobs in that sample
    assert all(len(v) == 1 for v in found.values())


def test_workday_parse():
    data = load_json("workday.json")
    jobs = workday.parse(data["pages"], feed("workday", url="https://mdlz.wd3.myworkdayjobs.com/External"), NOW)
    check_common(jobs, "workday")
    assert all(j.posted_precision == "day" for j in jobs)
    assert all(j.url.startswith("https://mdlz.wd3.myworkdayjobs.com/External/job/") for j in jobs)
    with_desc = [j for j in jobs if j.description]
    assert len(with_desc) >= 2                    # details were fetched for today's/yesterday's jobs
    today = [j for j in jobs if j.extra.get("posted_text") == "Posted Today"]
    assert today and all(j.posted_at.date() == NOW.astimezone(C.TZ).date() for j in today if not j.description)


def test_workday_unfiltered_page_drops_other_countries():
    data = load_json("workday.json")
    first = dict(data["first"])                    # unfaceted response: Milan, Bratislava, ... must be dropped
    jobs = workday.parse(first, feed("workday", url="https://mdlz.wd3.myworkdayjobs.com/External"), NOW)
    assert all(C.country_of(j.location) in SIX for j in jobs)


# ------------------------------------------------------------------------------------------------- smartrecruiters

def test_smartrecruiters_parse():
    jobs = smartrecruiters.parse(load_json("smartrecruiters.json"), feed("smartrecruiters", id="RedBull"), NOW)
    check_common(jobs, "smartrecruiters")
    assert all(j.posted_precision == "time" for j in jobs)
    assert any(j.description for j in jobs)
    assert not any(", ," in j.location for j in jobs)


def test_smartrecruiters_country_filter():
    jobs = smartrecruiters.parse(load_json("smartrecruiters.json"),
                                 feed("smartrecruiters", id="RedBull", countries=["HU"]), NOW)
    assert jobs and all(C.country_of(j.location) == "HU" for j in jobs)


# ------------------------------------------------------------------------------------- greenhouse / lever / ashby

def test_greenhouse_parse():
    data = load_json("greenhouse.json")
    jobs = greenhouse.parse(data, feed("greenhouse", token="dept"), NOW)
    check_common(jobs, "greenhouse")
    assert len(jobs) < len(data["jobs"])          # the non-target-country samples are dropped
    assert all(j.description for j in jobs)
    assert "<" not in jobs[0].description


def test_lever_parse():
    jobs = lever.parse(load_json("lever.json"), feed("lever", company="websummit"), NOW)
    check_common(jobs, "lever")
    assert {C.country_of(j.location) for j in jobs} == {"PT"}
    assert all(j.description for j in jobs)


def test_ashby_parse():
    jobs = ashby.parse(load_json("ashby.json"), feed("ashby", org="egym"), NOW)
    check_common(jobs, "ashby")
    assert all(j.url.startswith("https://jobs.ashbyhq.com/") for j in jobs)


# ------------------------------------------------------------------------------- successfactors / avature / radancy

def test_successfactors_parse():
    jobs = successfactors.parse(load_json("successfactors.json"),
                                feed("successfactors", url="https://theheinekencompany-rmk.jobs.hr.cloud.sap"), NOW)
    check_common(jobs, "successfactors")
    assert all(j.posted_precision == "day" for j in jobs)
    assert sum(1 for j in jobs if j.description) >= 1
    assert all(j.url.startswith("https://theheinekencompany-rmk.jobs.hr.cloud.sap/") for j in jobs)


def test_avature_parse_with_feed_dates():
    html = (FIX / "avature.html").read_text(encoding="utf-8")
    rss = (FIX / "avature_feed.xml").read_text(encoding="utf-8")
    f = feed("avature", url="https://careers.mccann.com/en_US/careersmccann")
    cards, _ = avature.parse_list(html, f["url"])
    assert len(cards) >= 5 and all(c["location"] for c in cards)
    dates = avature.parse_feed(rss)
    assert len(dates) >= 10
    jobs = avature.parse({"pages": [html], "feed": rss}, f, NOW)
    check_common(jobs, "avature", dated=False)
    assert any(j.posted_at for j in jobs)
    # without the RSS the same cards are still returned, undated
    undated = avature.parse(html, f, NOW)
    assert len(undated) == len(jobs) and all(j.posted_at is None for j in undated)


def test_radancy_parse():
    data = load_json("radancy.json")
    jobs = radancy.parse(data, feed("radancy", url="https://careers.unilever.com/en"), NOW)
    check_common(jobs, "radancy", dated=False)
    dated = [j for j in jobs if j.posted_at]
    assert dated and all(j.description for j in dated)   # detail page JSON-LD gives date + description
    assert any(j.location.endswith(", Netherlands") for j in jobs)   # "Rotterdam, South Holland" + facet country


# ------------------------------------------------------------------------------------------------- phenom / join

def test_phenom_parse():
    jobs = phenom.parse(load_json("phenom.json"), feed("phenom", url="https://www.pgcareers.com/global/en"), NOW)
    check_common(jobs, "phenom")
    assert all(j.url.startswith("https://www.pgcareers.com/global/en/job/") for j in jobs)
    assert max(len(j.description) for j in jobs) > 500   # full description from jobDetail


def test_join_parse():
    jobs = join.parse(load_json("join.json"), feed("join", slug="yfood"), NOW)
    check_common(jobs, "join")
    assert all(j.url.startswith("https://join.com/companies/yfood/") for j in jobs)
    assert any(j.description for j in jobs)


# ------------------------------------------------------------------------------ hand-made fixtures (untested live)

def test_personio_parse():
    jobs = personio.parse((FIX / "personio.xml").read_bytes(), feed("personio", url="https://acme.jobs.personio.de"), NOW)
    check_common(jobs, "personio")
    assert [j.title for j in jobs] == ["Junior Brand Manager (m/w/d)", "PR & Communications Specialist"]
    assert jobs[0].url == "https://acme.jobs.personio.de/job/1234567"
    assert "brand" in jobs[0].description and "<" not in jobs[0].description


def test_recruitee_parse():
    jobs = recruitee.parse(load_json("recruitee.json"), feed("recruitee", company="acme"), NOW)
    check_common(jobs, "recruitee")
    assert {j.title for j in jobs} == {"Junior Account Manager", "Event Coordinator"}   # closed one skipped
    ev = next(j for j in jobs if j.title == "Event Coordinator")
    assert C.country_of(ev.location) == "PT"           # second location is the in-country one


def test_teamtailor_parse():
    jobs = teamtailor.parse((FIX / "teamtailor.xml").read_bytes(),
                            feed("teamtailor", url="https://acme.teamtailor.com"), NOW)
    check_common(jobs, "teamtailor")
    assert len(jobs) == 1 and jobs[0].location == "Lisboa, Portugal"
    assert jobs[0].source_id == "acme:4567890-marketing-specialist"


def test_workable_parse():
    jobs = workable.parse(load_json("workable.json"), feed("workable", account="acme"), NOW)
    check_common(jobs, "workable")
    assert len(jobs) == 1 and jobs[0].location.startswith("Madrid")
    assert jobs[0].apply_url.endswith("/apply")


# ------------------------------------------------------------------------------------------------- fetch_company

class _FakeMod:
    TYPE = "greenhouse"

    def __init__(self, data):
        self.data, self.feeds = data, []

    def parse(self, payload, feed, now):
        return greenhouse.parse(payload, feed, now)

    def fetch(self, http, feed, ctx):
        self.feeds.append(feed)
        if feed.get("token") == "broken":
            raise RuntimeError("boom")
        return self.parse(self.data, feed, ctx.now)


def test_fetch_company_injects_and_handles_feeds(monkeypatch):
    import sources.ats as ats
    monkeypatch.setattr(C, "_alias_map", None)      # fetch_company re-configures from ctx.config; undo afterwards
    fake = _FakeMod(load_json("greenhouse.json"))
    monkeypatch.setitem(ats.ADAPTERS, "greenhouse", fake)
    ctx = Context(config={"cities": [{"key": "budapest", "name": "Budapest", "country": "HU", "aliases": ["budapest"]}]},
                  companies=[], now=NOW, since=NOW - timedelta(hours=30), log=lambda m: None)
    company = {"id": "amsterdam-dept", "name": "DEPT (HQ)",
               "feeds": [{"type": "greenhouse", "token": "dept"}, {"type": "greenhouse", "token": "broken"}]}
    jobs = fetch_company(None, company, ctx)
    assert jobs and all(j.company_key == "amsterdam-dept" and j.company == "DEPT (HQ)" for j in jobs)
    assert all(j.source_id.startswith("amsterdam-dept:") for j in jobs)
    assert fake.feeds[0]["_company_name"] == "DEPT (HQ)" and fake.feeds[0]["_countries"] == ["HU"]
    assert all(C.country_of(j.location) == "HU" for j in jobs)        # countries come from ctx.config
    with pytest.raises(Exception):
        fetch_company(None, {"id": "x", "name": "X", "feed": {"type": "greenhouse", "token": "broken"}}, ctx)


def test_oracle_parse():
    import json
    from datetime import datetime, timezone
    from pathlib import Path
    from sources.ats import oracle
    data = json.loads((Path(__file__).parent / "fixtures" / "ats" / "oracle.json").read_text(encoding="utf-8"))
    feed = {"type": "oracle", "url": "https://fa-exox-saasfaprod1.fa.ocs.oraclecloud.com", "site": "CX_1001",
            "_company_name": "Mahou San Miguel", "_company_id": "madrid-mahou-san-miguel",
            "_countries": ["HU", "DE", "ES", "PT", "NL", "AT"]}
    jobs = oracle.parse(data, feed, datetime(2026, 11, 28, tzinfo=timezone.utc))
    assert len(jobs) == 4
    j = jobs[0]
    assert j.title and j.posted_at and "Spain" in j.location
    assert j.url.startswith("https://fa-exox-saasfaprod1.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/job/")
    full = dict(feed, url="https://fa-exox-saasfaprod1.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/es/sites/CX_1001/")
    assert oracle._site(full) == ("https://fa-exox-saasfaprod1.fa.ocs.oraclecloud.com", "CX_1001")
