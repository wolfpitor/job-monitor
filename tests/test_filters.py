from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from pipeline import filters, state as st
from sources.base import TZ, UTC, Job

CFG = yaml.safe_load((Path(__file__).parents[1] / "config.yaml").read_text(encoding="utf-8"))


def job(title, company="Acme", location="Budapest, Hungary", desc="", **kw):
    return Job(source=kw.pop("source", "LinkedIn"), source_id=kw.pop("sid", title), title=title, company=company,
               location=location, url="https://x/" + title, description=desc, **kw)


@pytest.mark.parametrize("loc,city", [
    ("Budapest, Budapest, Hungary", "budapest"), ("Budaörs, Pest, Hungary", "budapest"),
    ("Aschheim, Bavaria, Germany", "munich"), ("München, Bayern, Germany", "munich"),
    ("Alcobendas, Community of Madrid, Spain", "madrid"), ("Oeiras, Lisbon, Portugal", "lisbon"),
    ("Hoofddorp, North Holland, Netherlands", "amsterdam"), ("Wien, W, Austria", "vienna"),
    ("Berlin, Germany", ""), ("Debrecen, Hungary", ""), ("Porto, Portugal", ""), ("Hamburg", ""),
])
def test_city(loc, city):
    assert filters.match_city(job("x", location=loc), CFG["cities"]) == city


def test_country_only_location_uses_search_city():
    j = job("x", location="Hungary")
    j.extra["search_city"] = "budapest"
    assert filters.match_city(j, CFG["cities"]) == "budapest"


@pytest.mark.parametrize("title", [
    "Junior Brand Manager (m/w/d)", "Trade Marketing Specialist", "Shopper Marketing Executive",
    "Key Account Executive", "Junior Key Account Manager", "Junior Account Executive", "Referent Marketing (m/w/d)", "PR Executive",
    "Junior Communications Specialist", "Event Coordinator", "Partnerships Coordinator",
    "Junior Kundenberater (m/w/d)", "Trainee Marketing / Vertrieb", "Junior Projektmanager Events",
    "Category Manager Assistant", "CRM Specialist", "Junior márkamenedzser", "Trade marketing koordinátor",
    "Rendezvényszervező", "Asistente de Marketing", "Ejecutivo de Cuentas", "Executivo de Contas", "Marketing Trainee", "PR-Berater (m/w/d)",
    "Influencer Marketing Coordinator", "Sponsorship Coordinator", "Marketing asszisztens",
])
def test_target_titles_kept(title):
    assert filters.role_groups(title, CFG["roles"]), title          # strong: no industry evidence needed
    assert not filters.excluded_by_title(title, CFG["exclude_titles"]), title


@pytest.mark.parametrize("title", [
    "Head of Marketing", "Marketing Director", "Marketing Intern", "Praktikum Marketing",
    "Werkstudent Kommunikation", "Marketing gyakornok", "Prácticas Marketing", "Estágio em Comunicação",
    "Marketing Vezető", "Teamleiter Vertrieb", "Software Engineer Marketing Platform", "Lead Event Manager",
    "Sales Director DACH", "Customer Service Representative", "IT Sales Manager",
])
def test_unwanted_titles_dropped(title):
    assert filters.excluded_by_title(title, CFG["exclude_titles"]), title


@pytest.mark.parametrize("text,years", [
    ("3-5 years of experience in FMCG", 3), ("1-3 év tapasztalat", 1), ("mind. 2 Jahre Berufserfahrung", 2),
    ("At least 5+ years experience", 5), ("experiencia de 2 años", 2), ("Nem kell tapasztalat", 0),
    ("A company with 120 years of history", None), ("", None),
])
def test_min_years(text, years):
    assert filters.min_years(text) == years


def test_seniority_tiers():
    s = CFG["seniority"]
    assert filters.seniority(job("Junior Brand Manager"), s)[0] == "entry"
    assert filters.seniority(job("Trade Marketing Specialist", desc="2-3 years of experience"), s)[0] == "specialist"
    assert filters.seniority(job("Key Account Manager"), s)[0] == "manager"
    assert filters.seniority(job("Key Account Manager", desc="1-2 years of experience"), s)[0] == "specialist"
    assert filters.seniority(job("Brand Specialist", desc="3-5 years of experience"), s)[0] == "manager"
    assert filters.seniority(job("Brand Specialist", desc="minimum 6 years of experience"), s)[0] == "excluded"
    assert filters.seniority(job("Marketing Coordinator", seniority_hint="Internship"), s)[0] == "excluded"


def test_languages():
    j = job("Marketing Specialist", desc="Fluent Spanish is required. English is a plus.")
    assert "spanish" in filters.required_languages(j)
    j = job("Marketing Specialist", desc="German is a plus. Excellent English.")
    assert filters.needs_other_language(filters.required_languages(j), ["hungarian", "english", "german"]) == []
    j = job("International retail asszisztens (francia)")
    assert "french" in filters.required_languages(j)


def test_company_match_and_industry():
    companies = [{"id": "budapest-l-oreal", "name": "L'Oréal Hungary", "city": "budapest", "category": "beauty",
                  "priority": "A", "aliases": ["l'oréal"]},
                 {"id": "munich-paulaner", "name": "Paulaner Brewery", "city": "munich", "category": "fmcg",
                  "priority": "B", "aliases": ["paulaner", "paulaner brewery"]}]
    idx = filters.build_company_index(companies)
    j = job("Trade Marketing Specialist", company="L'Oreal Magyarország Kft.")
    j.city = "budapest"
    c = filters.match_company(j, idx)
    assert c and c["id"] == "budapest-l-oreal"
    assert filters.industry(j, c) == "beauty"
    j2 = job("Brand Manager", company="Paulaner Brauerei GmbH & Co. KG", location="München")
    j2.city = "munich"
    assert filters.match_company(j2, idx)["id"] == "munich-paulaner"
    assert filters.match_company(job("x", company="Acme"), idx) is None


def test_freshness():
    since = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
    assert filters.is_fresh(job("x", posted_at=since + timedelta(hours=1), posted_precision="time"), since)
    assert not filters.is_fresh(job("x", posted_at=since - timedelta(hours=1), posted_precision="time"), since)
    day = datetime(2026, 11, 18, tzinfo=TZ)
    assert filters.is_fresh(job("x", posted_at=day, posted_precision="day"), since)
    assert not filters.is_fresh(job("x", posted_at=day - timedelta(days=1), posted_precision="day"), since)
    assert filters.is_fresh(job("x"), since) is None


def test_merge_duplicates_prefers_rich_copy():
    a = job("Trade Marketing Specialist (m/w/d)", company="Ferrero", source="LinkedIn", sid="1")
    b = job("Trade Marketing Specialist", company="Ferrero Hungary Kft.", source="Indeed", sid="2",
            desc="long description " * 20, apply_url="https://ferrero/apply")
    for x in (a, b):
        x.city = "budapest"
    out = st.merge_duplicates([a, b])
    assert len(out) == 1
    assert out[0].source == "Indeed" and out[0].apply_url
    assert out[0].extra["also"][0]["source"] == "LinkedIn"


def test_state_roundtrip(tmp_path):
    s = st.load(tmp_path / "state.json")
    j = job("Brand Specialist", company="Nivea")
    j.city = "budapest"
    assert not st.already_emailed(s, j)
    st.mark_emailed(s, j, datetime(2026, 11, 19).date())
    st.save(s, tmp_path / "state.json", datetime(2026, 11, 19).date(), 90)
    s2 = st.load(tmp_path / "state.json")
    assert st.already_emailed(s2, j)
    same_elsewhere = job("Brand Specialist (m/w/d)", company="Nivea", source="Indeed", sid="other")
    same_elsewhere.city = "budapest"
    assert st.already_emailed(s2, same_elsewhere)


def test_snapshot_for_undated_sources():
    s = st.load(Path("/nonexistent"))
    a, b = job("A", sid="a"), job("B", sid="b")
    assert st.new_in_snapshot(s, "Careers", a) is None
    st.update_snapshot(s, "Careers", [a], ok=True)
    assert st.new_in_snapshot(s, "Careers", a) is False
    assert st.new_in_snapshot(s, "Careers", b) is True


@pytest.mark.parametrize("title", ["Key Account Manager", "Account Executive", "Business Development Manager",
                                   "Sales Representative", "Accountmanager", "Graduate Programme"])
def test_broad_titles_are_weak(title):
    assert not filters.role_groups(title, CFG["roles"]) and filters.role_groups(title, CFG["weak_roles"])


def test_weak_title_needs_industry_evidence():
    it = job("Key Account Manager", company="CloudCorp", desc="We sell cloud software to banks.")
    fmcg = job("Key Account Manager", company="Snack Co", desc="Leading FMCG company with beverage brands.")
    assert not filters.in_your_industries(it, None)
    assert filters.in_your_industries(fmcg, None)


@pytest.mark.parametrize("title", ["PRICING SPECIALIST - DHL EXPRESS PORTUGAL", "Global IT Category Buyer",
                                   "Accounts Payable Junior Accountant", "Sales Assistant - Max Mara",
                                   "Employer Brand Specialist", "Azafato/a Evento"])
def test_false_friends_excluded(title):
    assert filters.excluded_by_title(title, CFG["exclude_titles"]) or not filters.role_groups(title, CFG["roles"])


def test_senior_is_judged_by_years():
    s = CFG["seniority"]
    assert not filters.excluded_by_title("Senior Trade Marketing Specialist", CFG["exclude_titles"])
    assert filters.seniority(job("Senior Trade Marketing Specialist", desc="2-3 years of experience in FMCG"), s)[0] == "specialist"
    assert filters.seniority(job("Senior Account Executive", desc="3 years of agency experience"), s)[0] == "specialist"
    assert filters.seniority(job("Senior Brand Manager"), s)[0] == "manager"          # years not stated: stretch
    assert filters.seniority(job("Senior Brand Manager", desc="at least 7 years of experience"), s)[0] == "excluded"
