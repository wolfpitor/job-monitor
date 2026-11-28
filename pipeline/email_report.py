"""The daily email, in a quiet Apple-like style: one section per city (Budapest first), one card per job.

Each card: position, company with a one-line description, office location and posting time, what the role is
about (max 3 bullets), the requirements (max 3 bullets), the languages required and an Apply button.
Email clients ignore most CSS, so the layout is nested tables; a <style> block holds the shared styles and the
critical ones are repeated inline. Gmail cuts emails above ~102 KB, so the number of full cards per city shrinks
until the email fits (the rest are compact rows; the CSV attachment has every job).
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
import smtplib
from email.message import EmailMessage

FONT = ("font-family:-apple-system,BlinkMacSystemFont,'SF Pro Text','SF Pro Display','Helvetica Neue',Helvetica,"
        "Arial,sans-serif;")
INK = "#1d1d1f"          # Apple's near-black
GREY = "#6e6e73"         # secondary text
FAINT = "#86868b"        # tertiary text
BLUE = "#0071e3"         # the one accent colour
BG = "#f5f5f7"           # page background
LINE = "#e8e8ed"
RED = "#c9341c"
INDUSTRY = {"beauty": "Beauty & cosmetics", "fmcg": "FMCG", "luxury": "Luxury & fashion", "sport": "Sport",
            "agency": "Agency", "startup": "Startup", "retail": "Retail", "other": ""}
CHIPS = INDUSTRY          # kept for run.py, which checks AI industry values against it
TIER = {"entry": "Entry level", "specialist": "1–3 years", "manager": "Manager level"}
BLOCKS = [("core", "", ""),
          ("stretch", "Worth a stretch",
           "Manager level or 3–4 years asked: worth applying when the company is a strong fit."),
          ("language", "Local language required",
           "These ask for a language beyond Hungarian, English and German.")]

CSS = f"""
body{{margin:0;padding:0;background:{BG};-webkit-text-size-adjust:100%}}
.f{{{FONT}}}
.card{{background:#ffffff;border-radius:18px;word-wrap:break-word;overflow-wrap:anywhere}}
.t{{{FONT}font-size:19px;line-height:1.25;font-weight:600;color:{INK};text-decoration:none;letter-spacing:-0.01em}}
.co{{{FONT}font-size:15px;line-height:1.35;color:{INK};padding-top:6px}}
.ci{{color:{GREY}}}
.m{{{FONT}font-size:13px;line-height:1.4;color:{GREY};padding-top:3px}}
.h{{{FONT}font-size:12px;font-weight:600;color:{FAINT};padding-top:16px;letter-spacing:0.02em}}
.l{{{FONT}font-size:15px;line-height:1.4;color:{INK};margin:5px 0 0 0;padding:0 0 0 18px}}
.l li{{margin:0 0 4px 0;padding:0}}
.b{{display:inline-block;{FONT}font-size:15px;font-weight:500;color:#ffffff;text-decoration:none;
   background:{BLUE};border-radius:980px;padding:9px 20px}}
.a{{color:{BLUE};text-decoration:none}}
.row{{{FONT}font-size:15px;color:{INK};padding:12px 20px;border-top:1px solid {LINE}}}
.row a{{color:{INK};font-weight:600;text-decoration:none}}
"""


def _e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def _company_line(j: dict) -> str:
    star = f'<span style="color:{BLUE}">★</span> ' if j.get("priority") == "A" else ""
    info = j.get("company_info") or INDUSTRY.get(j.get("industry") or "other", "")
    info_html = f'<span class="ci" style="color:{GREY}"> · {_e(info)}</span>' if info else ""
    return f'{star}<span style="font-weight:500">{_e(j["company"])}</span>{info_html}'


def _meta_line(j: dict) -> str:
    bits = [j.get("location"), j.get("posted_label"), TIER.get(j.get("tier") or "", "")]
    if j.get("years") and j.get("tier") != "manager":
        bits[-1] = f"{j['years']}+ years asked"
    return " · ".join(_e(b) for b in bits if b)


def _bullets(title: str, items: list[str]) -> str:
    if not items:
        return ""
    lis = "".join(f'<li style="margin:0 0 4px 0">{_e(x)}</li>' for x in items[:3])
    return (f'<div class="h" style="{FONT}font-size:12px;font-weight:600;color:{FAINT};padding-top:16px">{_e(title)}</div>'
            f'<ul class="l" style="{FONT}font-size:15px;line-height:1.4;color:{INK};margin:5px 0 0 0;'
            f'padding:0 0 0 18px">{lis}</ul>')


def _card(j: dict) -> str:
    lang = ""
    if j.get("other_languages"):
        lang = (f'<div class="m" style="{FONT}font-size:13px;color:{RED};padding-top:12px">'
                f'{_e(", ".join(l.capitalize() for l in j["other_languages"]))} required</div>')
    elif j.get("languages"):
        lang = (f'<div class="m" style="{FONT}font-size:13px;color:{GREY};padding-top:12px">Languages: '
                f'{_e(", ".join(l.capitalize() for l in j["languages"]))}</div>')
    also = ""
    if j.get("also"):
        links = " · ".join(f'<a class="a" href="{_e(a["url"])}" style="color:{BLUE};text-decoration:none">'
                           f'{_e(a["source"])}</a>' for a in j["also"][:3])
        also = f'<div class="m" style="{FONT}font-size:13px;color:{GREY};padding-top:10px">Also on {links}</div>'
    body = _bullets("THE ROLE", j.get("role") or []) + _bullets("REQUIREMENTS", j.get("requirements") or [])
    if j.get("page_changed"):
        body = (f'<div class="m" style="{FONT}font-size:14px;color:{GREY};padding-top:10px">This company has no job '
                'feed; its careers page changed since yesterday. Open it to see what is new.</div>')
    return (f'<tr><td style="padding:0 16px 14px 16px"><table role="presentation" width="100%" cellpadding="0" '
            f'cellspacing="0" class="card" style="background:#ffffff;border-radius:18px"><tr>'
            f'<td style="padding:20px 20px 20px 20px">'
            f'<a class="t" href="{_e(j["link"])}" style="{FONT}font-size:19px;line-height:1.25;font-weight:600;'
            f'color:{INK};text-decoration:none">{_e(j["title"])}</a>'
            f'<div class="co" style="{FONT}font-size:15px;color:{INK};padding-top:6px">{_company_line(j)}</div>'
            f'<div class="m" style="{FONT}font-size:13px;color:{GREY};padding-top:3px">{_meta_line(j)}</div>'
            f'{body}{lang}'
            f'<div style="padding-top:18px"><a class="b" href="{_e(j["link"])}" style="display:inline-block;{FONT}'
            f'font-size:15px;font-weight:500;color:#ffffff;text-decoration:none;background:{BLUE};'
            f'border-radius:980px;padding:9px 20px">{_e(j["button"])}</a></div>{also}'
            f'</td></tr></table></td></tr>')


def _row(j: dict) -> str:
    info = j.get("company_info") or INDUSTRY.get(j.get("industry") or "other", "")
    meta = " · ".join(_e(x) for x in (j["company"], info, j.get("location"), j.get("posted_label")) if x)
    return (f'<tr><td class="row" style="{FONT}font-size:15px;padding:12px 20px;border-top:1px solid {LINE}">'
            f'<a href="{_e(j["link"])}" style="color:{INK};font-weight:600;text-decoration:none">{_e(j["title"])}</a>'
            f'<div style="font-size:13px;color:{GREY};padding-top:2px">{meta}</div></td></tr>')


def _city(city: dict, jobs: list[dict], full_cards: int) -> str:
    n = len(jobs)
    out = [f'<tr><td style="padding:34px 20px 12px 20px">'
           f'<div class="f" style="{FONT}font-size:28px;line-height:1.1;font-weight:700;color:{INK};'
           f'letter-spacing:-0.02em">{_e(city["name"])}</div>'
           f'<div class="f" style="{FONT}font-size:15px;color:{GREY};padding-top:4px">'
           f'{n} new position{"s" if n != 1 else ""}</div></td></tr>']
    if not jobs:
        out.append(f'<tr><td class="f" style="{FONT}padding:0 20px 4px 20px;font-size:15px;color:{FAINT}">'
                   'Nothing new since the last email.</td></tr>')
        return "".join(out)
    shown = 0
    for key, title, note in BLOCKS:
        block = [j for j in jobs if j["block"] == key]
        if not block:
            continue
        if title:
            out.append(f'<tr><td style="padding:14px 20px 10px 20px"><div class="f" style="{FONT}font-size:17px;'
                       f'font-weight:600;color:{INK}">{_e(title)}</div><div class="f" style="{FONT}font-size:13px;'
                       f'color:{GREY};padding-top:2px">{_e(note)}</div></td></tr>')
        cards, rows = [], []
        for j in block:
            (cards if shown < full_cards else rows).append(j)
            shown += 1
        out.extend(_card(j) for j in cards)
        if rows:
            out.append('<tr><td style="padding:0 16px 14px 16px"><table role="presentation" width="100%" '
                       'cellpadding="0" cellspacing="0" class="card" style="background:#ffffff;border-radius:18px">'
                       f'<tr><td class="f" style="{FONT}font-size:12px;font-weight:600;color:{FAINT};'
                       f'padding:14px 20px 4px 20px">MORE IN {_e(city["name"].upper())}</td></tr>'
                       + "".join(_row(j) for j in rows) + "</table></td></tr>")
    return "".join(out)


def build_html(cities: list[dict], by_city: dict[str, list[dict]], stats: dict, today: str, test: bool = False,
               full_cards: int = 10, max_bytes: int = 98_000) -> str:
    """Full cards for the best `full_cards` jobs per city, compact rows for the rest, shrinking until it fits."""
    while True:
        html_text = _build(cities, by_city, stats, today, test, full_cards)
        if len(html_text.encode("utf-8")) <= max_bytes or full_cards <= 2:
            return html_text
        full_cards -= 1


def _build(cities, by_city, stats, today, test, full_cards) -> str:
    total = sum(len(v) for v in by_city.values())
    counts = " &nbsp; ".join(
        f'<span style="white-space:nowrap">{_e(c["name"])} <b style="color:{INK};font-weight:600">'
        f'{len(by_city.get(c["key"], []))}</b></span>' for c in cities)
    banner = (f'<tr><td class="f" style="{FONT}padding:12px 20px 0 20px;font-size:13px;color:{RED}">'
              'Test email · sample data or a preview, nothing was saved.</td></tr>') if test else ""
    headline = f"{total} new position{'s' if total != 1 else ''}" if total else "Nothing new today"
    body = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light only">
<meta name="supported-color-schemes" content="light"><title>Jobs · {_e(today)}</title><style>{CSS}</style></head>
<body style="margin:0;padding:0;background:{BG}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}"><tr>
<td align="center" style="padding:8px 0 24px 0">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:620px">
{banner}
<tr><td style="padding:28px 20px 4px 20px">
 <div class="f" style="{FONT}font-size:13px;font-weight:600;color:{FAINT};letter-spacing:0.02em">{_e(today.upper())}</div>
 <div class="f" style="{FONT}font-size:34px;line-height:1.1;font-weight:700;color:{INK};letter-spacing:-0.02em;padding-top:6px">{_e(headline)}</div>
 <div class="f" style="{FONT}font-size:15px;line-height:1.5;color:{GREY};padding-top:10px">{counts}</div>
</td></tr>"""]
    for c in cities:
        body.append(_city(c, by_city.get(c["key"], []), full_cards))
    body.append(_footer(stats))
    body.append("</table></td></tr></table></body></html>")
    return "".join(body)


def _footer(stats: dict) -> str:
    rows = []
    for s in stats.get("sources", []):
        err = s.get("error") or ""
        status = (f'<span style="color:{RED}">{_e(err[:90])}</span>' if err and not err.startswith("partly")
                  else f'{s.get("read", 0)} read · {s.get("shown", 0)} shown'
                  + (f' · <span style="color:{RED}">{_e(err[:80])}</span>' if err else ""))
        rows.append(f'<tr><td class="f" style="{FONT}font-size:12px;color:{GREY};padding:3px 12px 3px 0;'
                    f'white-space:nowrap;vertical-align:top">{_e(s["name"])}</td>'
                    f'<td class="f" style="{FONT}font-size:12px;color:{FAINT};padding:3px 0">{status}</td></tr>')
    notes = "".join(f'<div style="padding-top:4px">{_e(n)}</div>' for n in stats.get("notes", []))
    return (f'<tr><td style="padding:40px 20px 8px 20px;border-top:1px solid {LINE}">'
            f'<div class="f" style="{FONT}font-size:12px;font-weight:600;color:{FAINT};padding-bottom:8px">SOURCES</div>'
            f'<table role="presentation" cellpadding="0" cellspacing="0">{"".join(rows)}</table>'
            f'<div class="f" style="{FONT}font-size:12px;line-height:1.5;color:{FAINT};padding-top:12px">{notes}</div>'
            f'</td></tr>')


CSV_COLUMNS = ["city", "block", "title", "company", "company_info", "industry", "tier", "years", "posted_label", "location",
               "source", "link"]


def build_csv(by_city: dict[str, list[dict]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for city, jobs in by_city.items():
        for j in jobs:
            w.writerow({**{k: j.get(k, "") for k in CSV_COLUMNS}, "city": city})
    return "﻿" + buf.getvalue()


def build_dropped_csv(rows: list[dict], city_names: dict[str, str]) -> str:
    """New jobs in your cities that were left out, and why: to check that nothing good is filtered away."""
    buf = io.StringIO()
    cols = ["city", "reason", "title", "company", "source", "link"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    order = list(city_names)
    for r in sorted(rows, key=lambda r: (order.index(r["city"]) if r["city"] in order else 99, r["reason"], r["title"])):
        w.writerow({**r, "city": city_names.get(r["city"], r["city"])})
    return "\ufeff" + buf.getvalue()


def plain_text(cities: list[dict], by_city: dict[str, list[dict]]) -> str:
    out = []
    for c in cities:
        jobs = by_city.get(c["key"], [])
        out.append(f"== {c['name']} ({len(jobs)}) ==")
        for j in jobs:
            out.append(f"- {j['title']} | {j['company']} | {j.get('posted_label', '')}\n  {j['link']}")
        out.append("")
    return "\n".join(out)


def recipient_list(configured: list[str] | None, sender: str) -> list[str]:
    if os.environ.get("EMAIL_TO", "").strip():
        return [a.strip() for a in os.environ["EMAIL_TO"].split(",") if a.strip()]
    if configured:
        return [str(a).strip() for a in configured if str(a).strip()]
    return [sender]


def send(subject: str, html_body: str, text_body: str, csv_text: str | None, csv_name: str,
         recipients: list[str] | None = None, extra_files: list[tuple[str, str]] | None = None) -> None:
    sender = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = re.sub(r"\s+", "", os.environ.get("GMAIL_APP_PASSWORD", ""))
    if not sender or not password:
        raise RuntimeError("GMAIL_ADDRESS and GMAIL_APP_PASSWORD must be set to send email")
    to = recipient_list(recipients, sender)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Job monitor <{sender}>"
    msg["To"] = ", ".join(to)
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    if csv_text:
        msg.add_attachment(csv_text.encode("utf-8"), maintype="text", subtype="csv", filename=csv_name)
    for name, text in extra_files or []:
        msg.add_attachment(text.encode("utf-8"), maintype="text", subtype="csv", filename=name)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as smtp:
        smtp.login(sender, password)
        smtp.send_message(msg)
    print(f"[email] sent to {len(to)} recipient(s)")
