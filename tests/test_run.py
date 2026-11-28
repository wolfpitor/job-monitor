from datetime import datetime, timedelta
from pathlib import Path

import yaml

import run
from pipeline import email_report, state as st
from sources.base import UTC, Context, Job

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
NOW = datetime(2026, 11, 20, 6, 15, tzinfo=UTC)
COMPANIES = [{"id": "budapest-l-oreal", "name": "L'Oréal Hungary", "city": "budapest", "category": "beauty",
              "priority": "A", "aliases": ["l'oréal"]}]


def ctx():
    return Context(config=CFG, companies=COMPANIES, now=NOW, since=NOW - timedelta(hours=30), log=lambda m: None)


def mk(title, company="Acme", location="Budapest, Hungary", hours_ago=3, source="LinkedIn", sid=None, desc=""):
    return Job(source=source, source_id=sid or title, title=title, company=company, location=location,
               url=f"https://example.com/{sid or title}", posted_at=NOW - timedelta(hours=hours_ago),
               posted_precision="time", description=desc)


def results(*jobs, name="LinkedIn", error=""):
    return {name: {"key": "linkedin", "jobs": list(jobs), "error": error, "secs": 1}}


def test_select_and_group():
    c = ctx()
    state = st.load(Path("/nonexistent"))
    jobs = [
        mk("Trade Marketing Specialist", company="L'Oreal Magyarország Kft.", desc="1-3 years of experience"),
        mk("Senior Brand Manager"),                               # too senior
        mk("Brand Specialist", location="Berlin, Germany"),        # wrong city
        mk("Brand Specialist", hours_ago=60),                      # too old
        mk("Software Engineer"),                                   # not a target role
        mk("Key Account Manager", location="München, Bayern", desc="FMCG brands. 3-5 years of experience"),  # stretch
        mk("Key Account Manager", location="München, Bayern", sid="it", desc="Cloud software for banks."),  # weak, no fit
        mk("Marketing Coordinator", location="Madrid, Spain", desc="Spanish native level required."),
    ]
    stats = {"sources": [], "notes": []}
    cands = run.select(c, results(*jobs), state, stats)
    titles = sorted(j.title for j in cands)
    assert titles == ["Key Account Manager", "Marketing Coordinator", "Trade Marketing Specialist"]
    final = run.apply_ai(c, st.merge_duplicates(cands), stats, use_llm=False)
    by_city = run.group_cards(c, final)
    bud = by_city["budapest"][0]
    assert bud["priority"] == "A" and bud["industry"] == "beauty" and bud["block"] == "core"
    assert by_city["munich"][0]["block"] == "stretch"
    assert by_city["madrid"][0]["block"] == "language"
    assert stats["sources"][0]["in_cities"] == 7


def test_already_emailed_is_skipped():
    c = ctx()
    state = st.load(Path("/nonexistent"))
    j = mk("Brand Specialist")
    j.city = "budapest"
    st.mark_emailed(state, j, NOW.date())
    assert run.select(c, results(mk("Brand Specialist")), state, {"sources": [], "notes": []}) == []


def test_undated_source_first_run_only_records():
    c = ctx()
    state = st.load(Path("/nonexistent"))
    undated = mk("Brand Specialist", source="Zyntern", sid="z1")
    undated.posted_at, undated.posted_precision = None, "none"
    stats = {"sources": [], "notes": []}
    assert run.select(c, results(undated, name="Zyntern"), state, stats) == []
    new = mk("Marketing Coordinator", source="Zyntern", sid="z2")
    new.posted_at, new.posted_precision = None, "none"
    again = mk("Brand Specialist", source="Zyntern", sid="z1")
    again.posted_at = None
    got = run.select(c, results(again, new, name="Zyntern"), state, {"sources": [], "notes": []})
    assert [j.title for j in got] == ["Marketing Coordinator"]


def test_email_html_renders():
    c = ctx()
    stats = {"sources": [{"name": "LinkedIn", "read": 10, "in_cities": 5, "shown": 1, "error": ""},
                         {"name": "Indeed", "read": 0, "error": "HTTP 403"}], "notes": ["note"]}
    cands = run.select(c, results(mk("Trade Marketing Specialist", company="L'Oreal Magyarország Kft.")), st.load(
        Path("/nonexistent")), {"sources": [], "notes": []})
    by_city = run.group_cards(c, run.apply_ai(c, cands, stats, use_llm=False))
    html = email_report.build_html(CFG["cities"], by_city, stats, "Fri 20 Nov 2026")
    assert "Trade Marketing Specialist" in html and "Budapest" in html and "Vienna" in html
    assert "HTTP 403" in html and "★" in html
    assert "<script" not in html
    text = email_report.plain_text(CFG["cities"], by_city)
    assert "Trade Marketing Specialist" in text
    assert email_report.build_csv(by_city).count("\n") == 2


def test_posted_label():
    assert run.posted_label(mk("x", hours_ago=1), NOW).startswith("Posted today")
    j = mk("x", hours_ago=20)
    assert run.posted_label(j, NOW).startswith("Posted yesterday")


def test_employer_name():
    assert run.employer_name("Red Bull Hungary") == "Red Bull"
    assert run.employer_name("WPP Hungary (Ogilvy, Wavemaker, EssenceMediacom)") == "WPP"
    assert run.employer_name("Procter & Gamble Budapest") == "Procter & Gamble"
    assert run.employer_name("DEPT (HQ)") == "DEPT"
    assert run.employer_name("Fever") == "Fever"


def test_shared_feed_uses_entry_of_job_city():
    comps = [{"id": "budapest-red-bull", "name": "Red Bull Hungary", "city": "budapest", "category": "fmcg",
              "priority": "A", "aliases": ["red bull"]},
             {"id": "vienna-red-bull", "name": "Red Bull Austria", "city": "vienna", "category": "fmcg",
              "priority": "B", "aliases": ["red bull"]}]
    c = Context(config=CFG, companies=comps, now=NOW, since=NOW - timedelta(hours=30), log=lambda m: None)
    j = mk("Trade Marketing Specialist", company="Red Bull", location="Wien, Austria", source="smartrecruiters")
    j.extra.update(from_feed=True, feed_group=["budapest-red-bull", "vienna-red-bull"])
    got = run.select(c, results(j, name="Company career sites"), st.load(Path("/nonexistent")),
                     {"sources": [], "notes": []})
    assert got[0].company_key == "vienna-red-bull" and got[0].extra["priority"] == "B"


def test_sample_email_fixture_renders():
    import json
    s = json.loads((ROOT / "tests/fixtures/sample_jobs.json").read_text(encoding="utf-8"))
    html = email_report.build_html(CFG["cities"], s["by_city"], s["stats"], "Sat 28 Nov 2026", test=True)
    assert "Test email" in html and len(html.encode()) < 98_000


def test_jobs_the_ai_missed_need_a_clear_fit(monkeypatch):
    from pipeline import llm
    c = ctx()
    checked = mk("Brand Specialist", company="Snack Co", desc="FMCG snacks brand")
    clear = mk("Trade Marketing Specialist", company="L'Oreal Magyarország Kft.", sid="clear")
    vague = mk("Recepcionista y Marketing", company="Gym", sid="vague", location="Madrid, Spain")
    stats = {"sources": [], "notes": []}
    cands = run.select(c, results(checked, clear, vague), st.load(Path("/nonexistent")), stats)
    first = st.short(cands[0].uid)
    monkeypatch.setattr(llm, "enrich", lambda items, *a, **k: (
        {first: {"id": first, "relevance": 3, "seniority": "specialist", "industry": "fmcg", "summary": "s"}}, "ok"))
    final = run.apply_ai(c, cands, stats, use_llm=True)
    titles = {j.title for j in final}
    assert "Trade Marketing Specialist" in titles and "Recepcionista y Marketing" not in titles


def test_linkedin_results_from_parallel_jobs(tmp_path):
    import json
    j = mk("Brand Specialist", sid="li1")
    (tmp_path / "budapest.json").write_text(json.dumps({"city": "budapest", "jobs": [j.to_dict()], "warning": "",
                                                        "error": ""}))
    (tmp_path / "munich.json").write_text(json.dumps({"city": "munich", "jobs": [], "warning": "",
                                                      "error": "SourceError: refused"}))
    c = ctx()
    jobs = run.load_linkedin_results(c, tmp_path)
    assert [x.title for x in jobs] == ["Brand Specialist"]
    w = c.state["warnings"]["LinkedIn"]
    assert "Munich: SourceError: refused" in w and "no result from" in w


def test_filtered_out_jobs_have_reasons():
    c = ctx()
    jobs = [mk("Senior Brand Manager", sid="a"), mk("Software Engineer", sid="b"),
            mk("Key Account Manager", sid="c", desc="We sell cloud software to banks."),
            mk("Brand Specialist", sid="d", desc="minimum 6 years of experience"),
            mk("Brand Specialist", sid="old", hours_ago=60)]
    run.select(c, results(*jobs), st.load(Path("/nonexistent")), {"sources": [], "notes": []})
    reasons = {d["title"] + "|" + d["reason"] for d in c.state["dropped"]}
    assert "Senior Brand Manager|title contains 'Senior'" in reasons
    assert "Software Engineer|title contains 'Software'" in reasons
    assert "Key Account Manager|broad title, no sign of your industries" in reasons
    assert "Brand Specialist|asks 6 years" in reasons
    assert len(c.state["dropped"]) == 4                     # the old job is not new, so not listed
    out = email_report.build_dropped_csv(c.state["dropped"], {"budapest": "Budapest"})
    assert out.count("\n") == 5 and "Budapest" in out
