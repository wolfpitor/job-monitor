import json
from datetime import datetime, timedelta
from pathlib import Path

from sources import apis, linkedin
from sources.base import TZ, UTC, relative_age
from sources.boards import profession_hu

FIX = Path(__file__).parent / "fixtures" / "sources"
NOW = datetime(2026, 11, 19, 17, 0, tzinfo=UTC)


def test_linkedin_search_cards():
    jobs = linkedin.parse_search((FIX / "linkedin_search.html").read_text(), NOW)
    assert len(jobs) == 6
    j = jobs[0]
    assert j.source_id.isdigit() and j.url == f"https://www.linkedin.com/jobs/view/{j.source_id}"
    assert j.title and j.company and "Budapest" in j.location
    assert all(x.posted_at is not None for x in jobs)


def test_linkedin_detail():
    d = linkedin.parse_detail((FIX / "linkedin_detail.html").read_text())
    assert len(d["description"]) > 1000
    assert d["seniority level"]


def test_profession_cards():
    jobs = profession_hu.parse((FIX / "profession_hu.html").read_text(), NOW)
    assert len(jobs) == 5
    for j in jobs:
        assert j.title and j.company and j.url.startswith("https://www.profession.hu/allas/")
        assert not j.company[-1].isdigit()            # review score stripped
        assert j.posted_at is not None
        assert "Requirements:" in j.description


def test_profession_url_has_41_fields():
    url = profession_hu.URL.format(page=1, kw="marketing", age=4)
    assert url.rsplit("/", 1)[1].count(",") == 40 and url.endswith(",4")


def test_arbeitsagentur():
    jobs = apis.parse_arbeitsagentur(json.loads((FIX / "arbeitsagentur.json").read_text()))
    assert len(jobs) == 3
    assert jobs[0].url.startswith("https://www.arbeitsagentur.de/jobsuche/jobdetail/")
    assert "München" in jobs[0].location and jobs[0].posted_at


def test_arbeitnow():
    jobs = apis.parse_arbeitnow(json.loads((FIX / "arbeitnow.json").read_text()))
    assert len(jobs) == 3 and all(j.posted_at and j.posted_precision == "time" for j in jobs)


def test_relative_age():
    local = NOW.astimezone(TZ)
    d, p = relative_age("Tegnap 14:17", NOW)
    assert p == "time" and d.astimezone(TZ).date() == (local - timedelta(days=1)).date() and d.hour == 14
    d, p = relative_age("22 órája", NOW)
    assert p == "time" and NOW - d == timedelta(hours=22)
    d, p = relative_age("vor 3 Tagen", NOW)
    assert p == "day" and (local.date() - d.date()).days == 3
    d, p = relative_age("Október 22.", NOW)
    assert d.month == 10 and d.day == 22 and d.year == 2026
    d, p = relative_age("Ma", NOW)
    assert d.date() == local.date()
    assert relative_age("", NOW) == (None, "none")


def test_indeed_markdown_stripped():
    from sources.indeed_jobspy import strip_markdown
    out = strip_markdown("Die **Hochschule Campus Wien** ist ...\n## Aufgaben\n* Social Media\n- Events\nMitarbeiter\\*innen [Link](https://x)")
    assert "**" not in out and "\\*" not in out and "##" not in out
    assert "• Social Media" in out and "• Events" in out and "Mitarbeiter*innen" in out and "Link" in out and "https" not in out


class _FakeResp:
    def __init__(self, text):
        self.text = text


class _FakeHttp:
    """Answers the first n searches with the fixture page, then refuses everything."""
    def __init__(self, ok_first: int):
        self.ok_first, self.calls = ok_first, 0

    def remaining(self):
        return 10_000

    def get(self, url, **kw):
        from sources.base import SourceError
        self.calls += 1
        if self.calls <= self.ok_first and "/jobs/search" in url:
            return _FakeResp((FIX / "linkedin_search.html").read_text())
        raise SourceError("HTTP 429")


def _ctx():
    import yaml
    from sources.base import Context
    cfg = yaml.safe_load((Path(__file__).parents[1] / "config.yaml").read_text(encoding="utf-8"))
    cfg["sources"]["linkedin"]["backoff_seconds"] = [0, 0]
    cfg["sources"]["linkedin"]["fetch_details"] = False
    return Context(config=cfg, companies=[], now=NOW, since=NOW - timedelta(hours=30), log=lambda m: None)


def test_linkedin_cities_take_turns():
    plan = linkedin.search_plan(_ctx())
    assert [c["key"] for c, _ in plan[:6]] == ["budapest", "munich", "madrid", "lisbon", "amsterdam", "vienna"]
    assert {kw for _, kw in plan[:6]} == {"marketing"}


def test_linkedin_keeps_results_when_refused():
    ctx = _ctx()
    jobs = linkedin.fetch(ctx, _FakeHttp(ok_first=3))
    assert len(jobs) == 6                                   # cards found before the refusals are kept
    assert "LinkedIn" in ctx.state["warnings"]


def test_linkedin_all_refused_is_an_error():
    import pytest
    from sources.base import SourceError
    with pytest.raises(SourceError):
        linkedin.fetch(_ctx(), _FakeHttp(ok_first=0))
