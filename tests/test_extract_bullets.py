"""The no-AI bullet extractor: real postings (tests/fixtures/extract/samples.json) and small synthetic cases."""
import json
import re
from pathlib import Path

import pytest

from pipeline.extract_bullets import extract

SAMPLES = json.loads((Path(__file__).parent / "fixtures" / "extract" / "samples.json").read_text(encoding="utf-8"))
BOILER = re.compile(r"equal opportunit|\bbenefits?\b|\bsalary\b|apply now|jetzt bewerben|bewirb dich|jelentkezz|"
                    r"cafeteria|vacation days|urlaubstage|#li-|cookie", re.I)


def check_shape(r):
    assert set(r) == {"role", "requirements", "company_info"}
    assert isinstance(r["company_info"], str) and len(r["company_info"]) <= 110
    for key in ("role", "requirements"):
        items = r[key]
        assert isinstance(items, list) and len(items) <= 3
        assert len(set(items)) == len(items), items
        for it in items:
            assert isinstance(it, str) and it == it.strip()
            assert len(it) <= 110, it
            assert len(it.split()) >= 2, it
            assert not re.match(r"^[•·▪*\-–—►✓]", it), it
            assert not re.search(r"[.,;:]$", it), it
            assert not BOILER.search(it), it
        for it in items:
            if it.endswith("…"):
                assert not it[:-1].endswith(" "), it  # cut at a word boundary


@pytest.mark.parametrize("s", SAMPLES, ids=[s["id"] for s in SAMPLES])
def test_real_samples(s):
    r = extract(s["description"], s["title"])
    check_shape(r)
    e = s["expect"]
    if e.get("expect_role"):
        assert r["role"], s["title"]
    if e.get("expect_req"):
        assert r["requirements"], s["title"]
    if "role_has" in e:
        assert any(e["role_has"] in it for it in r["role"]), r["role"]
    if "req_has" in e:
        assert any(e["req_has"] in it for it in r["requirements"]), r["requirements"]
    if "company_has" in e:
        assert e["company_has"] in r["company_info"], r["company_info"]
    # the role and the requirements are different things
    assert not set(r["role"]) & set(r["requirements"])


def test_samples_cover_languages_and_sources():
    assert len(SAMPLES) >= 25
    assert {s["lang"] for s in SAMPLES} >= {"en", "de", "hu", "es", "pt", "nl", "fr"}
    assert len({s["source"] for s in SAMPLES}) >= 8
    size = (Path(__file__).parent / "fixtures" / "extract" / "samples.json").stat().st_size
    assert size < 120_000


def test_fixture_coverage():
    results = [extract(s["description"], s["title"]) for s in SAMPLES]
    assert sum(bool(r["role"]) for r in results) == len(SAMPLES)
    assert sum(bool(r["requirements"]) for r in results) >= 0.75 * len(SAMPLES)


# ---------------------------------------------------------------- synthetic cases

def test_profession_hu_adapter_format():
    text = ("Requirements: 3-5 év tapasztalat • Angol középfok\nMain tasks:\n"
            "• Márkáink pozicionálásának, kommunikációjának és\nmarketingstratégiájának fejlesztése.\n"
            "• Integrált marketingkampányok és termékbevezetések tervezése,\nkoordinálása és megvalósítása.\n"
            "• Piaci trendek, fogyasztói insightok és versenytársak\naktivitásának figyelése.\n"
            "Conditions: Teljes munkaidő • Kötött munkarend •\nAlkalmazotti jogviszony · Cafeteria")
    r = extract(text, "Marketing manager")
    assert r["requirements"] == ["3-5 év tapasztalat", "Angol középfok"]
    assert r["role"][0] == "Márkáink pozicionálásának, kommunikációjának és marketingstratégiájának fejlesztése"
    assert len(r["role"]) == 3
    assert not any("Teljes munkaidő" in x or "Cafeteria" in x for x in r["role"] + r["requirements"])


def test_english_headings_bullets_and_stop_sections():
    text = """About us
Acme is a leading beauty company with brands in 40 countries.
What you'll do
- Plan and run trade marketing campaigns with our retail partners.
- Manage the shopper marketing budget and report on results.
- Coordinate events and sampling with agencies
- Write briefs
What we're looking for:
* 1-3 years of experience in FMCG or beauty marketing
* Fluent English and German
* Strong Excel skills; PowerPoint is a plus
* Experience with influencer marketing is a plus
What we offer
- Competitive salary and bonus
- 30 vacation days
We are an equal opportunity employer. Apply now!"""
    r = extract(text, "Trade Marketing Specialist")
    assert r["role"] == ["Plan and run trade marketing campaigns with our retail partners",
                         "Manage the shopper marketing budget and report on results",
                         "Coordinate events and sampling with agencies"]
    assert r["requirements"][:2] == ["1-3 years of experience in FMCG or beauty marketing", "Fluent English and German"]
    assert not any("a plus" in x for x in r["requirements"])
    assert r["company_info"] == "Acme is a leading beauty company with brands in 40 countries"


@pytest.mark.parametrize("role_h,req_h", [
    ("Ihre Aufgaben:", "Ihr Profil:"),
    ("DEINE AUFGABEN", "WAS DU MITBRINGST"),
    ("Feladatok:", "Elvárások:"),
    ("Főbb feladatok", "Amit kérünk"),
    ("Funciones", "Requisitos"),
    ("¿Qué harás?", "¿Qué buscamos?"),
    ("Responsabilidades", "Perfil"),
    ("O que vais fazer", "O que procuramos"),
    ("Tarefas:", "Requisitos:"),
    ("Wat ga je doen?", "Wat vragen wij?"),
    ("Taken", "Profiel"),
    ("Vos missions", "Profil recherché"),
    ("Key responsibilities", "Must have"),
    ("The role", "Qualifications"),
    ("Your tasks", "Your profile"),
])
def test_headings_in_seven_languages(role_h, req_h):
    text = (f"Intro sentence about the company and its long history of excellence.\n{role_h}\n"
            "• Alpha beta gamma delta\n• Epsilon zeta eta theta\n"
            f"{req_h}\n• Kappa lambda mu nu\n• Xi omicron pi rho\n")
    r = extract(text)
    assert r["role"] == ["Alpha beta gamma delta", "Epsilon zeta eta theta"]
    assert r["requirements"] == ["Kappa lambda mu nu", "Xi omicron pi rho"]


def test_underlined_headings():
    text = ("Responsabilidades\n---------------------\n• Gestionar la cartera de clientes clave\n"
            "Requisitos\n----------\n• Experiencia mínima de 2 años en ventas\n• Inglés fluido\n")
    r = extract(text)
    assert r["role"] == ["Gestionar la cartera de clientes clave"]
    assert r["requirements"] == ["Experiencia mínima de 2 años en ventas", "Inglés fluido"]


def test_glued_headings_without_newlines():
    text = ("Salary: Competitive Location: Kampen Job Title: Sales Support DutiesSupport the sales team on a daily "
            "levelProcess customer orders accurately and on timePerform price checks and manage price lists "
            "What is NeededCompleted MBO-4 educationFluent in German, Dutch, and English About the Client Our client "
            "is an international trading organisation operating across Europe.")
    r = extract(text, "Sales Support")
    assert r["role"][0] == "Support the sales team on a daily level"
    assert len(r["role"]) == 3
    assert r["requirements"] == ["Completed MBO-4 education", "Fluent in German, Dutch, and English"]
    assert r["company_info"].startswith("Our client is an international trading organisation")


def test_inline_dash_list_portuguese():
    text = ("A INNOVART procura um operador de impressão digital para reforçar a equipa. O que vais fazer – Operar as "
            "impressoras de grande formato. – Verificar ficheiros e preparar trabalhos. – Fazer a manutenção diária.")
    r = extract(text)
    assert r["role"] == ["Operar as impressoras de grande formato", "Verificar ficheiros e preparar trabalhos",
                         "Fazer a manutenção diária"]


def test_semicolon_list_after_prefix_heading():
    text = ("Responsabilidades: Liderar equipa de social media; Definir e executar estratégia de conteúdos; "
            "Criar e gerir calendário editorial; Analisar métricas e otimizar")
    r = extract(text)
    assert r["role"] == ["Liderar equipa de social media", "Definir e executar estratégia de conteúdos",
                         "Criar e gerir calendário editorial"]


def test_no_sections_fallback_short_summary():
    text = ("Vertrieb von KI-Lösungen, Softwareentwicklung und Beratung. Mindestens 7 Jahre B2B-Vertriebserfahrung im "
            "Technologieumfeld. Eigenes Netzwerk in regulierten Branchen ist Voraussetzung. Individuelle "
            "Lernprogramme und Homeoffice-Möglichkeit.")
    r = extract(text, "Senior Go-to-Market Sales Director")
    assert r["role"] == ["Vertrieb von KI-Lösungen, Softwareentwicklung und Beratung"]
    assert r["requirements"] == ["Mindestens 7 Jahre B2B-Vertriebserfahrung im Technologieumfeld",
                                 "Eigenes Netzwerk in regulierten Branchen ist Voraussetzung"]


def test_no_sections_fallback_skips_company_intro():
    text = ("Founded in 1998, Globex is the world's leading maker of premium snacks with 5,000 employees. "
            "We are looking for a Junior Brand Manager to drive our snack brands in Hungary. "
            "You will own the marketing calendar and work with agencies. "
            "You have 1-2 years of experience in FMCG marketing and speak fluent Hungarian and English. "
            "A degree in marketing or economics is required.")
    r = extract(text, "Junior Brand Manager")
    assert r["role"][0].startswith("We are looking for a Junior Brand Manager")
    assert len(r["role"]) <= 2
    assert not any("Founded" in x for x in r["role"])
    assert any("1-2 years of experience" in x for x in r["requirements"])
    assert any("degree" in x for x in r["requirements"])


def test_long_bullets_are_cut_at_a_word_boundary():
    long = ("Develop and execute integrated consumer marketing campaigns across television, digital, social, retail "
            "media and in-store activation for our biggest skincare brands")
    r = extract("Responsibilities:\n• " + long + "\n• Second task here\n")
    first = r["role"][0]
    assert len(first) <= 110 and first.endswith("…")
    assert long.startswith(first[:-1])
    assert first[-2] != " "


def test_multi_sentence_bullet_keeps_first_sentence():
    r = extract("Requirements\n• Strong Python and SQL. You use AI tools to move faster.\n• Fluent English\n")
    assert r["requirements"] == ["Strong Python and SQL", "Fluent English"]


def test_html_markup_is_handled():
    text = ("<p><strong>What you will do:</strong></p><ul><li>Run social media channels</li>"
            "<li>Plan influencer campaigns</li></ul><p><strong>Requirements:</strong></p>"
            "<ul><li>2+ years in social media marketing</li></ul><p>&nbsp;</p>")
    r = extract(text)
    assert r["role"] == ["Run social media channels", "Plan influencer campaigns"]
    assert r["requirements"] == ["2+ years in social media marketing"]


def test_about_section_company_info():
    text = ("Über uns\nDie Beispiel GmbH ist ein führender Hersteller von Naturkosmetik aus Wien.\n"
            "Deine Aufgaben\n• Du betreust unsere Key Accounts im Handel\n")
    assert extract(text)["company_info"] == "Die Beispiel GmbH ist ein führender Hersteller von Naturkosmetik aus Wien"


def test_nothing_fits_returns_empty_lists():
    assert extract("") == {"role": [], "requirements": [], "company_info": ""}
    assert extract("   \n\n ") == {"role": [], "requirements": [], "company_info": ""}
    r = extract("Budapest")
    assert r["role"] == [] and r["requirements"] == []


@pytest.mark.parametrize("bad", [None, 42, ["x"], {"a": 1}, b"bytes", "\x00\x01\x02", "•\n•\n•", ":" * 500,
                                 "Requirements:\n" * 300, "a" * 50_000])
def test_never_raises(bad):
    r = extract(bad, title=None)
    check_shape(r)
