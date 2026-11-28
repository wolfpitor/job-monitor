"""ATS adapters: parse() on trimmed real samples (tests/fixtures/ats/) plus the shared helpers.

Fixtures captured live on 2026-11-19: workday (Mondelez), smartrecruiters (Red Bull), greenhouse (DEPT), lever
(Web Summit), ashby (eGym), successfactors (Heineken), avature (McCann), radancy (Unilever), phenom (P&G), join
(yfood). Hand-made from the documented formats: personio, recruitee, teamtailor, workable.
Captured live on 2026-11-28 (trimmed, a few entries edited to non-target locations): softgarden (Paulaner,
Serviceplan, Bergzeit feed), homerun (Ask Phill), pinpoint (DAZN), personio search.json (Bogner), successfactors
job tiles (Under Armour), rss (G-Star), hibob (Otrium), umantis (SportScheck).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sources.ats import ADAPTERS, _common as C, fetch_company
from sources.ats import (ashby, avature, greenhouse, hibob, homerun, join, lever, personio, phenom, pinpoint, radancy,
                         recruitee, rss, smartrecruiters, softgarden, successfactors, teamtailor, umantis, workable,
                         workday)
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
                             "workable", "join", "teamtailor", "successfactors", "avature", "radancy", "phenom", "oracle",
                             "jibe", "beiersdorf", "henkel", "dm", "douglas", "softgarden", "homerun", "pinpoint", "rss", "hibob",
                             "umantis"}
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


# ------------------------------------------------------- softgarden / homerun / pinpoint / rss / hibob / umantis

class _FakeHttp:
    """Answers GETs from {url substring: body | Exception}; records the URLs asked for."""

    def __init__(self, routes: dict):
        self.routes, self.urls = routes, []

    def get(self, url, **kw):
        from types import SimpleNamespace
        self.urls.append(url)
        for k, v in self.routes.items():
            if k in url:
                if isinstance(v, Exception):
                    raise v
                body = v if isinstance(v, bytes) else str(v).encode()
                return SimpleNamespace(content=body, text=body.decode(), json=lambda b=body: json.loads(b))
        from sources.base import SourceError
        raise SourceError(f"HTTP 404 for {url}")


def _ctx(now=NOW):
    return Context(config={}, companies=[], now=now, since=now - timedelta(hours=30), log=lambda m: None)


def test_softgarden_widget_parse():
    html = (FIX / "softgarden.html").read_text(encoding="utf-8")
    f = feed("softgarden", url="https://paulaner.softgarden.io")
    jobs = softgarden.parse(html, f, NOW)
    check_common(jobs, "softgarden")
    assert len(jobs) == 5                                          # the Zürich job is dropped
    assert not any("Zürich" in j.location for j in jobs)
    j = next(j for j in jobs if j.source_id == "acme:66268933")
    assert j.title == "Berufskraftfahrer (m/w/d) mit Führerschein Kl. CE" and j.location == "Gräfelfing, Germany"
    assert j.url == "https://paulaner.softgarden.io/job/66268933/Berufskraftfahrer-m-w-d-mit-F%C3%BChrerschein-Kl.-CE?l=de"
    assert j.posted_precision == "day" and j.posted_at.date().isoformat() == "2026-11-26"
    assert j.extra["entity"] == "Paulaner Getränke und Service Gesellschaft mbH"
    assert any(j.location == "Donaueschingen, Germany" for j in jobs)    # unknown town -> default country DE
    multi = [j for j in jobs if len(j.extra["all_locations"]) > 1]
    assert len(multi) == 2 and all(j.location == "München, Germany" for j in multi)   # trailing commas stripped
    assert any("Wien" in j.extra["all_locations"] for j in multi)
    # a detail page adds the exact time and the description
    detail = (FIX / "softgarden_detail.html").read_text(encoding="utf-8")
    jobs = softgarden.parse({"html": html, "details": {"66268933": detail}}, f, NOW)
    j = next(j for j in jobs if j.source_id == "acme:66268933")
    assert j.posted_precision == "time" and j.posted_at.hour == 15 and "Projektleitung" in j.description


def test_softgarden_feed_json_parse():
    data = load_json("softgarden_feed.json")
    jobs = softgarden.parse(data, feed("softgarden", url="https://jobs.bergzeit.de/jobs.feed.json"), NOW)
    check_common(jobs, "softgarden")
    assert len(jobs) == 2 and all("Otterfing" in j.location and j.posted_precision == "time" for j in jobs)
    assert all(j.url.startswith("https://jobs.bergzeit.de/jobs/") and j.description for j in jobs)
    assert jobs[0].source_id == "acme:" + jobs[0].url.split("/jobs/")[1].split("/")[0]


def test_softgarden_fetch_reads_recent_details():
    html = (FIX / "softgarden.html").read_text(encoding="utf-8")
    http = _FakeHttp({"/de/widgets/jobs": html, "/job/": (FIX / "softgarden_detail.html").read_text(encoding="utf-8")})
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    jobs = softgarden.fetch(http, feed("softgarden", url="https://paulaner.softgarden.io/"), _ctx(now))
    assert http.urls[0] == "https://paulaner.softgarden.io/de/widgets/jobs"
    assert 1 <= len([u for u in http.urls if "/job/" in u]) <= C.MAX_DETAILS
    assert any(j.description for j in jobs)
    http = _FakeHttp({"jobs.feed.json": json.dumps(load_json("softgarden_feed.json"))})
    assert len(softgarden.fetch(http, feed("softgarden", url="https://jobs.bergzeit.de/jobs.feed.json"), _ctx())) == 2


def test_homerun_parse():
    jobs = homerun.parse((FIX / "homerun.xml").read_bytes(), feed("homerun", slug="ask-phill"), NOW)
    check_common(jobs, "homerun", dated=False)
    assert [j.location for j in jobs] == ["Amsterdam, Netherlands", "Rotterdam, Netherlands"]     # London dropped
    j = jobs[0]
    assert j.title == "E-commerce Manager" and j.url == "https://jobs.askphill.com/e-commerce-manager"
    assert j.source_id == "acme:job_lDeDi0rykfv9TzkqpbTg" and j.posted_at is None and j.description
    assert j.extra["department"] == "Project Management" and j.extra["updated"].startswith("2026-")
    # an empty <location> uses the configured default
    xml = (FIX / "homerun.xml").read_text(encoding="utf-8").replace("<name>London</name>", "")
    jobs = homerun.parse(xml, feed("homerun", slug="ask-phill", location="Amsterdam, Netherlands"), NOW)
    assert len(jobs) == 3


def test_pinpoint_parse():
    jobs = pinpoint.parse(load_json("pinpoint.json"), feed("pinpoint", url="https://careers.dazn.com"), NOW)
    check_common(jobs, "pinpoint", dated=False)
    assert sorted(j.location for j in jobs) == ["Germany - Munich", "Portugal - Lisboa", "Spain - Madrid"]
    assert all(j.url.startswith("https://careers.dazn.com/en/postings/") and j.description for j in jobs)
    assert all(j.apply_url == j.url for j in jobs)


def test_personio_search_json_fallback():
    data = load_json("personio_search.json")
    f = feed("personio", url="https://willybognergmbh.jobs.personio.com")
    jobs = personio.parse_search_json(data, f, NOW)
    check_common(jobs, "personio", dated=False)
    assert len(jobs) == 2 and jobs[0].url == "https://willybognergmbh.jobs.personio.com/job/2724266"
    assert jobs[0].location == "München, Germany"
    # fetch: /xml answers 404 -> search.json; /xml with positions -> the XML parser as before
    http = _FakeHttp({"/search.json": json.dumps(data)})
    assert len(personio.fetch(http, f, _ctx())) == 2
    assert any("/xml?" in u for u in http.urls) and any("/search.json" in u for u in http.urls)
    http = _FakeHttp({"/xml?": (FIX / "personio.xml").read_bytes()})
    jobs = personio.fetch(http, feed("personio", url="https://acme.jobs.personio.de"), _ctx())
    assert jobs and all(j.posted_at for j in jobs) and not any("search.json" in u for u in http.urls)
    http = _FakeHttp({"/xml?": b"<workzag-jobs></workzag-jobs>", "/search.json": json.dumps(data)})
    assert len(personio.fetch(http, f, _ctx())) == 2              # empty XML -> search.json


def test_successfactors_job_tiles():
    html = (FIX / "successfactors_tiles.html").read_text(encoding="utf-8")
    rows, total = successfactors._rows(html)
    assert len(rows) == 3 and total == 3
    assert rows[0]["href"].startswith("/job/") and rows[0]["location"].endswith("NL, 8242PS")
    jobs = successfactors.parse([{"html": html, "country": "HU"}],
                                feed("successfactors", url="https://careers.underarmour.com"), NOW)
    check_common(jobs, "successfactors", dated=False)
    assert len(jobs) == 2 and all(C.country_of(j.location) == "NL" for j in jobs)    # Baltimore is not "+N more"
    assert jobs[0].url.startswith("https://careers.underarmour.com/job/")


def test_rss_parse():
    xml = (FIX / "rss.xml").read_bytes()
    f = feed("rss", url="https://careers.g-star.com/jobs/feed/")
    jobs = rss.parse(xml, f, NOW)
    check_common(jobs, "rss")
    # no location in the feed: guessed from the title (Almere -> NL; Oostende is Belgium -> dropped)
    assert [j.location for j in jobs] == ["Málaga, Spain", "Amsterdam, Netherlands"]
    assert not any("OOSTENDE" in j.title for j in jobs)
    assert all(j.posted_precision == "day" and j.url.startswith("https://careers.g-star.com/jobs/") for j in jobs)
    # a posting page's JSON-LD gives the location
    items = rss._items(xml)
    link = next(d["link"] for d in items if "Málaga" in d["title"] or "Retail Operations" in d["title"])
    detail = (FIX / "rss_detail.html").read_text(encoding="utf-8")
    jobs2 = rss.parse([{"xml": xml, "details": {link: detail}}], f, NOW)
    j = next(j for j in jobs2 if j.url == link)
    assert j.location == "Valencia, Spain"
    # default location only for items without any location hint
    jobs3 = rss.parse(xml, dict(f, location="Amsterdam, Netherlands"), NOW)
    assert len(jobs3) > len(jobs) and any(j.location == "Amsterdam, Netherlands" for j in jobs3)


def test_rss_fetch_pages_and_details():
    xml = (FIX / "rss.xml").read_bytes()
    detail = (FIX / "rss_detail.html").read_text(encoding="utf-8")
    http = _FakeHttp({"paged=": b"<rss><channel></channel></rss>", "/jobs/feed/": xml, "careers.g-star.com/jobs/": detail})
    jobs = rss.fetch(http, feed("rss", url="https://careers.g-star.com/jobs/feed/"), _ctx(datetime(2026, 11, 26, tzinfo=timezone.utc)))
    assert http.urls[0] == "https://careers.g-star.com/jobs/feed/"
    assert any(j.location == "Valencia, Spain" for j in jobs)        # details read for recent items
    assert len([u for u in http.urls if "/feed/" not in u]) <= C.MAX_DETAILS


def test_hibob_parse():
    jobs = hibob.parse(load_json("hibob.json"), feed("hibob", company="otrium"), NOW)
    check_common(jobs, "hibob")
    assert len(jobs) == 2 and all(j.location == "Amsterdam, Netherlands" for j in jobs)
    assert jobs[0].url == f"https://otrium.careers.hibob.com/jobs/{jobs[0].source_id.split(':', 1)[1]}"
    assert jobs[0].posted_precision == "time" and jobs[0].description


def test_hibob_fetch_sends_company_header():
    seen = {}

    class H(_FakeHttp):
        def get(self, url, **kw):
            seen.update(kw.get("headers") or {})
            return super().get(url, **kw)
    jobs = hibob.fetch(H({"/api/job-ad": json.dumps(load_json("hibob.json"))}), feed("hibob", company="otrium"), _ctx())
    assert len(jobs) == 2 and seen.get("companyidentifier") == "otrium"


def test_umantis_parse():
    html = (FIX / "umantis.html").read_text(encoding="utf-8")
    f = feed("umantis", url="https://recruitingapp-5384.de.umantis.com/Jobs/1?lang=ger")
    jobs = umantis.parse(html, f, NOW)
    check_common(jobs, "umantis", dated=False)
    assert len(jobs) == 3 and not any("Zürich" in j.location for j in jobs)
    j = jobs[0]
    assert j.title == "Verkäufer (m/w/d)*" and j.location == "Filiale Hamburg Altstadt, Germany"
    assert j.url == "https://recruitingapp-5384.de.umantis.com/Vacancies/1309/Description/1"
    assert j.extra["fields"].get("Stellennummer") == "1309"
