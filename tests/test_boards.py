"""Offline tests for the job-board adapters in sources/boards/: parse() on trimmed real pages."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sources.base import Job
from sources.boards import (cargadetrabalhos, derstandard_jobs, dreamjobs_hu, horizontjobs, iamexpat, infojobs,
                            karriere_at, net_empregos, undutchables)

FIX = Path(__file__).parent / "fixtures" / "boards"
NOW = datetime(2026, 11, 19, 18, 0, tzinfo=timezone.utc)   # when the fixtures were saved


def load(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def check_common(jobs: list[Job], module, min_jobs: int, company: bool = True) -> None:
    assert len(jobs) >= min_jobs
    assert len({j.source_id for j in jobs}) == len(jobs)
    for j in jobs:
        assert j.source == module.NAME
        assert j.source_id and j.title.strip()
        assert j.url.startswith("https://")
        if company:
            assert j.company.strip()


@pytest.mark.parametrize("module", [karriere_at, infojobs, iamexpat, dreamjobs_hu, derstandard_jobs, cargadetrabalhos,
                                    undutchables, horizontjobs, net_empregos])
def test_module_interface(module):
    assert isinstance(module.NAME, str) and module.NAME
    assert module.CITIES and all(isinstance(c, str) for c in module.CITIES)
    assert 1 <= len(module.SEARCHES) <= 12
    assert callable(module.parse) and callable(module.fetch)
    assert module.parse("<html><body>nothing here</body></html>", NOW) == []


def test_karriere_at():
    jobs = karriere_at.parse(load("karriere_at.json"), NOW)
    check_common(jobs, karriere_at, 10)
    assert all(j.url.startswith("https://www.karriere.at/jobs/") for j in jobs)
    assert all(j.posted_at and j.posted_precision == "day" for j in jobs)
    assert all(j.location for j in jobs)
    assert sum(1 for j in jobs if j.description) >= 8
    by_id = {j.source_id: j for j in jobs}
    today = by_id["10039738"]                       # "Heute veröffentlicht"
    assert today.posted_at.date() == datetime(2026, 11, 19).date()
    assert by_id["10036712"].posted_at.date() == datetime(2026, 11, 11).date()   # "11.11.2026"
    assert "Digital Marketing" in today.title


def test_karriere_at_html_state():
    """The plain HTML page embeds the same state as window.VUE_INITIAL_STATE."""
    import json
    state = json.loads(load("karriere_at.json"))["data"]
    page = "<html><script> window.VUE_INITIAL_STATE = " + json.dumps(state) + ";</script></html>"
    assert len(karriere_at.parse(page, NOW)) == len(karriere_at.parse(load("karriere_at.json"), NOW))


def test_infojobs():
    jobs = infojobs.parse(load("infojobs.html"), NOW)
    check_common(jobs, infojobs, 5)
    for j in jobs:
        assert j.url.startswith("https://www.infojobs.net/") and "?" not in j.url
        assert j.posted_at and j.posted_precision == "time" and j.posted_at.tzinfo
        assert NOW - timedelta(days=2) < j.posted_at <= NOW
        assert len(j.description) > 100
        assert j.location


def test_iamexpat():
    jobs = iamexpat.parse(load("iamexpat.html"), NOW)
    check_common(jobs, iamexpat, 5)
    assert all(j.url.startswith("https://www.iamexpat.nl/career/jobs-netherlands/") for j in jobs)
    assert all(j.posted_at and j.posted_precision in ("time", "day") for j in jobs)
    assert all(j.location for j in jobs)
    with_text = [j for j in jobs if j.description]
    assert len(with_text) >= 4                      # cards matched to their flight-data records
    assert any(j.posted_precision == "time" for j in with_text)
    # a card whose record is missing still yields a job dated from the card text
    bare = [j for j in jobs if not j.description]
    assert bare and all(j.posted_precision == "day" for j in bare)


def test_iamexpat_id_decoding():
    assert iamexpat._b58_to_uuid("h7NYpKXBefAFpsqmWYGq2g") == "8285a10a-1d02-4aaa-8e05-af6435ac5229"


def test_dreamjobs_hu():
    jobs = dreamjobs_hu.parse(load("dreamjobs_hu.html"), NOW)
    check_common(jobs, dreamjobs_hu, 5)
    assert all(j.url.startswith("https://dreamjobs.hu/hu/job/") for j in jobs)
    assert all(j.posted_at and j.posted_precision == "time" for j in jobs)
    assert any("Budapest" in j.location for j in jobs)
    first = jobs[0]                                  # built through Nuxt member assignments
    assert first.source_id == "15436" and first.company == "LJ Finance&Insurance Kft."
    assert first.posted_at.isoformat().startswith("2026-11-19T07:38:17")


def test_dreamjobs_hu_detail():
    text = dreamjobs_hu.parse_detail(load("dreamjobs_hu_detail.html"))
    assert "PPC" in text and len(text) > 200


def test_nuxt_evaluator():
    script = '(function(a,b,c,d){d.x={k:"v\\u002F1"};return {list:[a,b,c,d,!0,void 0,-1.5],s:\'q\'}}(1,"two",null,{}))'
    assert dreamjobs_hu.parse_nuxt(script) == {"list": [1, "two", None, {"x": {"k": "v/1"}}, True, None, -1.5],
                                               "s": "q"}


def test_derstandard_jobs():
    jobs = derstandard_jobs.parse(load("derstandard_jobs.html"), NOW)
    check_common(jobs, derstandard_jobs, 5)
    assert all(j.url.startswith("https://jobs.derstandard.at/detail/") for j in jobs)
    assert all(j.posted_at and j.posted_precision == "time" for j in jobs)
    assert all("Wien" in j.location or "wien" in j.location.lower() for j in jobs[:3])


def test_derstandard_jobs_detail():
    text = derstandard_jobs.parse_detail(load("derstandard_jobs_detail.html"))
    assert "ACP" in text and len(text) > 200


def test_cargadetrabalhos():
    jobs = cargadetrabalhos.parse(load("cargadetrabalhos.xml"), NOW)
    check_common(jobs, cargadetrabalhos, 8)
    assert all(j.url.startswith("https://cargadetrabalhos.pt/ofertas/") for j in jobs)
    assert all(j.posted_at and j.posted_precision == "time" and j.posted_at <= NOW for j in jobs)
    assert all(j.location and len(j.description) > 50 for j in jobs)
    assert sum(1 for j in jobs if j.location == "Lisboa") >= 3
    first = jobs[0]                                  # malformed "<![CDATA[...]>" fields still read
    assert first.extra["job_type"] == "Full Time" and first.location == "Loures"


def test_undutchables():
    jobs = undutchables.parse(load("undutchables.html"), NOW)
    check_common(jobs, undutchables, 10)
    assert all(j.url.startswith("https://undutchables.nl/vacancies/") for j in jobs)
    assert all(j.location for j in jobs) and any(j.location == "Amsterdam" for j in jobs)
    assert all(j.posted_at is None and j.posted_precision == "none" for j in jobs)   # list shows no dates


def test_undutchables_detail():
    posted, prec, text = undutchables.parse_detail(load("undutchables_detail.html"))
    assert prec == "time" and posted.isoformat().startswith("2026-10-27T16:35:09")
    assert "Sales Development Representative" in text and len(text) > 200


def test_horizontjobs_rest():
    jobs = horizontjobs.parse(load("horizontjobs.json"), NOW)
    check_common(jobs, horizontjobs, 4, company=False)          # REST records have no employer
    assert all(j.posted_at and j.posted_precision == "time" and j.posted_at.utcoffset().total_seconds() == 0
               for j in jobs)
    assert all(not j.title.rstrip().endswith(tuple("0123456789")) for j in jobs)   # "– 68850150" refs stripped
    import json
    raw = json.loads(load("horizontjobs.json"))
    assert len(jobs) == sum(1 for r in raw if r.get("lang") == "de")   # English duplicates dropped
    assert any(j.extra.get("page_broken") for j in jobs)


def test_horizontjobs_geo():
    jobs = horizontjobs.parse(load("horizontjobs_geo.json"), NOW)
    assert len(jobs) >= 6
    assert all(j.company and j.location and j.posted_precision == "day" for j in jobs)
    assert any("München" in j.location for j in jobs)


def test_horizontjobs_detail():
    info = horizontjobs.parse_detail(load("horizontjobs_detail.html"))
    assert info["company"] == "Kappus 1848 GmbH" and info["location"] == "Eschbach"
    assert "Marke" in info["description"] and len(info["description"]) > 500


def test_net_empregos():
    jobs = net_empregos.parse(load("net_empregos.html"), NOW)
    check_common(jobs, net_empregos, 7)
    assert net_empregos.IMPERSONATE == "safari"
    assert all(j.url.startswith("https://www.net-empregos.com/") for j in jobs)
    assert all(j.posted_at and j.posted_precision == "day" for j in jobs)
    assert sum(1 for j in jobs if j.location == "Lisboa") >= 5
    assert any("Trade Marketing" in j.title for j in jobs)


def test_net_empregos_rss_and_detail():
    rss = net_empregos.parse_rss(load("net_empregos_rss.xml"))
    assert len(rss) == 5 and all(len(v["description"]) > 50 for v in rss.values())
    assert not any("<" in v["description"] for v in rss.values())
    text = net_empregos.parse_detail(load("net_empregos_detail.html"))
    assert text.startswith("Procura-se") and "-->" not in text


def test_net_empregos_rss_fallback_jobs():
    from sources.boards import net_empregos
    jobs = net_empregos.rss_jobs((FIX / "net_empregos_rss.xml").read_text(encoding="utf-8"))
    assert len(jobs) == 5
    assert all(j.title and j.url.startswith("https://www.net-empregos.com/") and j.location.endswith("Portugal")
               for j in jobs)
    assert all(j.posted_at for j in jobs) and all(j.description for j in jobs)
