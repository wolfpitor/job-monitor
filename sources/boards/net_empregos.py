"""Net-Empregos (net-empregos.com), the largest Portuguese job board (Lisbon).

The site answers HTTP 502 to Chrome's TLS fingerprint but serves Safari normally, hence IMPERSONATE (the runner
builds the Http client with it). Pages are ISO-8859-1.

Search: https://www.net-empregos.com/pesquisa-empregos.asp?chaves=<kw>&categoria=<id>&zona=1&tipo=0&page=N
(zona 1 = Lisboa; categoria 19 Publicidade/Marketing, 18 Relações Públicas, 8 Comunicação Social, 53 Comercial/Vendas).
Results are newest first, 18 per page, each card with id, title, company, zona, category and a dd-mm-yyyy date, but
no text. Volume is high (~30 Lisbon "marketing" hits a day), so we page until results are older than ctx.since.

Text: rssfeed.asp lists the latest 250 offers nationwide (a few hours' worth) with a ~300-character excerpt, which
we attach by id; for at most MAX_DETAILS other fresh jobs whose title matches the config's role patterns we open the
offer page (div.job-description).
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from urllib.parse import urlencode

from bs4 import BeautifulSoup, Comment

from sources.base import TZ, BudgetExceeded, Context, Http, Job, SourceError, absolute, clean_text, day_start

NAME = "net-empregos.com"
CITIES = ["lisbon"]
IMPERSONATE = "safari"
SEARCHES = ["marketing", "marca", "trade marketing", "key account", "gestor de conta", "comunicação",
            "relações públicas", "eventos", "parcerias"]
CATEGORIES = [19, 18, 8]        # Publicidade/Marketing, Relações Públicas, Comunicação Social (no keyword)
ZONA_LISBOA = 1
MAX_PAGES = 3
MAX_DETAILS = 20
BASE = "https://www.net-empregos.com"
SEARCH = BASE + "/pesquisa-empregos.asp?"
RSS = BASE + "/rssfeed.asp"


def _decode(resp) -> str:
    raw = resp.content
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _date(text: str):
    m = re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})", text or "")
    if not m:
        return None
    try:
        return day_start(datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))))
    except ValueError:
        return None


def parse(payload: str, now: datetime) -> list[Job]:
    """Search result page -> jobs (no description)."""
    soup = BeautifulSoup(payload, "lxml")
    jobs, seen = [], set()
    for a in soup.select("h2 a.oferta-link[href]"):
        try:
            m = re.search(r"/(\d+)/", a["href"])
            if not m or m.group(1) in seen:
                continue
            jid = m.group(1)
            card = a.find_parent(class_="media-body") or a.parent.parent

            def li(icon: str) -> str:
                i = card.find("i", class_=re.compile(icon))
                return i.parent.get_text(" ", strip=True) if i and i.parent else ""

            posted = _date(li("flaticon-calendar"))
            title = a.get_text(" ", strip=True)
            if not title:
                continue
            seen.add(jid)
            jobs.append(Job(source=NAME, source_id=jid, title=title, company=li("flaticon-work"),
                            location=li("flaticon-pin"), url=absolute(a["href"], BASE + "/"), posted_at=posted,
                            posted_precision="day" if posted else "none",
                            extra={"category": li("fa-tags")} if li("fa-tags") else {}))
        except Exception:
            continue
    return jobs


def parse_rss(payload: str) -> dict[str, dict]:
    """rssfeed.asp -> {id: {"description", "company", "zona"}} (the feed's excerpt per offer)."""
    out = {}
    for item in re.findall(r"<item>(.*?)</item>", payload, re.S):
        link = re.search(r"<link>\s*(.*?)\s*</link>", item, re.S)
        desc = re.search(r"<description>(.*?)</description>", item, re.S)
        m = re.search(r"/(\d+)/", link.group(1)) if link else None
        if not m or not desc:
            continue
        d = desc.group(1).strip()
        d = re.sub(r"^<!\[CDATA\[(.*)\]\]>$", r"\1", d, flags=re.S)
        d = html.unescape(d)
        text = d.split("Descrição:", 1)[-1] if "Descrição:" in d else d
        text = re.split(r"Ver Oferta de Emprego", text)[0]
        out[m.group(1)] = {"description": clean_text(text)}
    return out


def rss_jobs(payload: str) -> list[Job]:
    """Whole offers from the RSS feed (latest offers nationwide): the fallback when the search page is not served
    (GitHub's servers get the candidate-login page). The city gate keeps the Lisbon ones."""
    jobs = []
    for item in re.findall(r"<item>(.*?)</item>", payload, re.S):
        def tag(name: str) -> str:
            m = re.search(rf"<{name}>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{name}>", item, re.S)
            return html.unescape(m.group(1)).strip() if m else ""
        link, title = tag("link"), tag("title")
        m = re.search(r"/(\d+)/", link)
        if not m or not title:
            continue
        d = html.unescape(tag("description"))
        zona = re.search(r"Zona:\s*</b>\s*([^<]+)", d)
        data = re.search(r"Data:\s*</b>\s*(\d{1,2}-\d{1,2}-\d{4})", d)
        text = d.split("Descrição:", 1)[-1] if "Descrição:" in d else d
        text = re.split(r"Ver Oferta de Emprego", text)[0]
        posted = None
        if data:
            dd, mm, yy = (int(x) for x in data.group(1).split("-"))
            try:
                posted = day_start(datetime(yy, mm, dd).date())
            except ValueError:
                posted = None
        jobs.append(Job(source=NAME, source_id=m.group(1), title=title, company=tag("dc:creator"),
                        location=(zona.group(1).strip() if zona else "") + ", Portugal", url=link,
                        posted_at=posted, posted_precision="day" if posted else "none",
                        description=clean_text(text)))
    return jobs


def parse_detail(page: str) -> str:
    soup = BeautifulSoup(page, "lxml")
    el = soup.select_one("div.job-description")
    if not el:
        return ""
    for c in el.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()
    for t in el.find_all(["script", "style"]):
        t.decompose()
    text = clean_text(str(el))
    return re.sub(r"^\s*Detalhe da Oferta:\s*", "", text)


def _role_match(title: str, config: dict) -> bool:
    t = title.lower()
    try:
        if any(re.search(p, t) for p in config.get("exclude_titles") or []):
            return False
        return any(re.search(p, t) for pats in (config.get("roles") or {}).values() for p in pats)
    except re.error:
        return True


def fetch(ctx: Context, http: Http) -> list[Job]:
    cfg = (ctx.config.get("sources", {}).get("boards", {}) or {}).get(NAME, {}) or {}
    since_day = day_start(ctx.since.astimezone(TZ).date())      # the site only gives dates
    queries = [{"chaves": kw, "categoria": 0} for kw in (cfg.get("searches") or SEARCHES)]
    queries += [{"chaves": "", "categoria": c} for c in CATEGORIES]
    found: dict[str, Job] = {}
    page_text = ""
    for q in queries:
        for page in range(1, MAX_PAGES + 1):
            params = {"page": page} if page > 1 else {}
            params.update(q, zona=ZONA_LISBOA, tipo=0)
            page_text = _decode(http.get(SEARCH + urlencode(params)))
            batch = parse(page_text, ctx.now)
            for job in batch:
                found.setdefault(job.source_id, job)
            dates = [j.posted_at for j in batch if j.posted_at]
            if len(batch) < 18 or not dates or min(dates) < since_day:
                break
    if not found:
        title = re.search(r"<title>([^<]*)", page_text or "", re.I)
        why = title.group(1).strip()[:60] if title else "none"
        try:
            rss = rss_jobs(_decode(http.get(RSS)))
        except SourceError as exc:
            raise SourceError(f"search page not served ({why}) and RSS failed: {exc}")
        if not rss:
            raise SourceError(f"no offers on the search page ({why}) nor in the RSS feed")
        ctx.log(f"{NAME}: search page not served ({why}); using the RSS feed ({len(rss)} offers)")
        return rss
    # excerpts from the RSS feed (latest offers nationwide)
    try:
        excerpts = parse_rss(_decode(http.get(RSS)))
    except SourceError as exc:   # BudgetExceeded included; the excerpts are a bonus
        ctx.log(f"{NAME}: rss: {exc}")
        excerpts = {}
    for jid, info in excerpts.items():
        if jid in found and not found[jid].description:
            found[jid].description = info["description"]
    todo = [j for j in found.values() if not j.description and j.posted_at and j.posted_at >= since_day
            and _role_match(j.title, ctx.config)]
    for job in todo[:MAX_DETAILS]:
        try:
            job.description = parse_detail(_decode(http.get(job.url)))
        except BudgetExceeded:
            break
        except SourceError as exc:   # one dead offer page is not worth failing the source for
            ctx.log(f"{NAME}: detail {job.url}: {exc}")
    return list(found.values())
