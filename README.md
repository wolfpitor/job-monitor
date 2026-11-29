# Daily job monitor

Every morning this repository collects the marketing, brand, trade marketing, key account, PR, event, partnership and
agency-account jobs published since the previous email in **Budapest, Munich, Madrid, Lisbon, Amsterdam and Vienna**,
keeps the ones that fit (1–3 years, entry level, manager level as a stretch), and emails them grouped by city,
Budapest first. Each job card shows the title, company, industry, seniority, when it was posted, a two-line summary,
the key requirements, the languages required and an **Apply** button.

It runs on GitHub's servers for free (your computer can stay off) and is started every morning by
[cron-job.org](https://cron-job.org). No paid service, no LinkedIn login: no account of yours can be locked.

## Where the jobs come from

| Layer | Sources | Notes |
|---|---|---|
| LinkedIn | Public job search, 24-hour filter, ~20 keyword searches per city in English and the local language | No login. LinkedIn may refuse some searches on a given day; the footer then shows it in red |
| Job boards | Indeed (all six countries), profession.hu, Arbeitsagentur (Germany's public job API), Arbeitnow, Adzuna (optional), plus the smaller portals in `sources/boards/` | Each board is one small file; switch one off in `config.yaml` |
| Company career sites | The job feeds of the companies in `companies.yaml` (Workday, SmartRecruiters, Greenhouse, Lever, SuccessFactors, Avature, Personio, Recruitee, Teamtailor, Workable, JOIN, Ashby) | Straight from the employer, with the employer's own apply link |
| Careers pages | Companies with no job feed (boutique agencies): their careers page is compared with the day before | Shows new job links, or "careers page changed" |

The same job found in several places appears once, with the richest description and the employer's own link;
the other places are listed under "Also on".

## How a job gets into the email

1. **City**: the job's location must be one of the six cities or their suburbs (`config.yaml` → `cities` → `aliases`).
2. **Role**: the title must match a role keyword (`roles`) and none of `exclude_titles` (senior, head, director,
   intern, Werkstudent, gyakornok, prácticas, estágio, …). For companies on your list a match in the description is enough.
3. **New**: posted since the previous email (sources without a date: not listed the day before), never emailed before.
4. **Seniority**: more than 4 years of experience required → left out; 3–4 years or a manager title → "Stretch"
   block; otherwise core.
5. **AI check** (Gemini, free tier): rates the fit with your target roles, drops what is not marketing / sales /
   communications, writes the summary and requirements, lists the languages required.
6. **Language**: jobs requiring a language other than Hungarian, English or German go to the city's
   "Local language required" block.
7. **Order inside a city**: best fit first: your industry preference (beauty, FMCG, luxury, sport, agencies,
   startups), companies on your list (priority A ★ first), AI fit score.

## Setup (once, about 15 minutes)

### 1. Secrets

Repository → **Settings → Secrets and variables → Actions → New repository secret**. The first four are the same
values as in the property monitor:

| Name | Value |
|---|---|
| `GMAIL_ADDRESS` | the Gmail address that sends the email |
| `GMAIL_APP_PASSWORD` | a Gmail app password (Google Account → Security → 2-Step Verification → App passwords) |
| `EMAIL_TO` | who gets the email (comma separated); without it the email goes to `GMAIL_ADDRESS` |
| `GEMINI_API_KEY` | free key from https://aistudio.google.com/apikey (summaries and fit check; optional but recommended) |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | optional, free at https://developer.adzuna.com (extra source for Munich, Madrid, Amsterdam, Vienna) |

### 2. First runs (Actions tab → *Daily job report* → Run workflow)

1. `test-email`: a sample email marked TEST arrives. Check it on your phone.
2. `probe`: checks every source from GitHub and detects the career system of every company. Results are in the
   run's **run-output** artifact (`probe.md`, `ats_report.md`). Nothing is emailed.
3. `backfill` with days = 3: real jobs of the last three days, emailed and remembered, so the daily emails only show
   what is new after that.

### 3. Daily start with cron-job.org

GitHub's own schedule often starts hours late, so cron-job.org starts the run instead (the same approach as the
property monitor). As a backup, GitHub's schedule also fires at 07:45: if no daily run has happened yet that day
(cron-job.org failed), it runs the daily job itself; otherwise it stops after a few seconds. The email is never
sent twice.

1. **Token**: GitHub → your picture → Settings → Developer settings → Personal access tokens → **Fine-grained
   tokens** → Generate new token. Name it "cron-job job-monitor", expiration up to 1 year, Repository access: *Only
   select repositories* → this repository, Permissions → Repository permissions → **Actions: Read and write**.
   Generate and copy the token. Put a reminder in your calendar for the expiry date.
2. **cron-job.org** → Create cronjob:
   - URL: `https://api.github.com/repos/<owner>/<repo>/actions/workflows/daily.yml/dispatches`
     (owner and repo as in this repository's address)
   - Schedule: every day at **07:15**, time zone **Europe/Budapest** (cron-job.org handles summer/winter time)
   - Advanced → Request method: **POST**
   - Headers:
     - `Accept: application/vnd.github+json`
     - `Authorization: Bearer <the token>`
     - `X-GitHub-Api-Version: 2022-11-28`
     - `Content-Type: application/json`
   - Request body: `{"ref":"main","inputs":{"mode":"daily"}}`
   - Save, then **Test run**: the answer should be `204 No Content`, and a new run appears in the Actions tab.
3. The run takes about 20–30 minutes; the email arrives around 07:40–07:50.

## Run modes

| Mode | What it does |
|---|---|
| `daily` | Emails what is new since the last email, then remembers it (what cron-job.org starts) |
| `preview` | Same email now, marked TEST; nothing is remembered |
| `dry-run` | No email; the email is in the run-output artifact (`email.html`) |
| `test-email` | Sample email from `tests/fixtures/sample_jobs.json` |
| `backfill` | Jobs of the last N days (input `days`), emailed and remembered |
| `probe` | Reachability check of every source + career-system detection report |

`only` limits a run to some sources, e.g. `linkedin,indeed` (config keys).

## Changing what is searched

Edit on GitHub (pencil icon) and commit; the next run uses the new values.

- **Companies**: `companies.yaml`. Add a company by copying an entry: `name`, `city`, `category`, `priority`,
  `aliases` (names it appears under on job boards). If it has a job feed, add `feed:` (examples in the file; the
  `probe` run's `ats_report.md` suggests feeds). If it only has a careers page, add `watch: https://…/careers`.
- **Keywords**: `config.yaml` → `roles` (what counts), `exclude_titles` (never shown), `sources` → `linkedin` /
  `indeed` → `searches` (what is searched).
- **Seniority**: `config.yaml` → `seniority` (`max_years`, `stretch_min_years`, `show_manager_level`).
- **Languages you work in**: `config.yaml` → `languages`.
- **Switch a source off**: `enabled: false` under it in `config.yaml`, or add a board's file name to
  `sources → boards → disabled`.

## Files

```
run.py                 the daily run
config.yaml            cities, keywords, seniority, sources, email
companies.yaml         the company list (imported from the Excel with tools/import_companies.py)
sources/               linkedin.py, indeed_jobspy.py, apis.py, page_watch.py, boards/*, ats/*
pipeline/              filters.py (city, role, seniority, language), state.py (what was emailed), llm.py, email_report.py
data/state.json        what was emailed and when the last run was (committed back by the workflow)
data/jobs.csv          every emailed job, for your own records
tools/                 import_companies.py, detect_ats.py, probe.py
tests/                 python -m pytest -q
```

## Running locally

```bash
pip install -r requirements.txt pytest
python -m pytest -q
python run.py --dry-run --no-llm --only profession_hu,arbeitsagentur   # writes out/email.html
```

## Limits

- LinkedIn's public pages can refuse requests on some days. The run then continues with the other sources and the
  footer shows LinkedIn in red; jobs from companies on your list still arrive through their own feeds.
- "Posted" is exact to the minute where the source says so (Indeed, profession.hu, Arbeitnow, most company feeds),
  otherwise to the day.
- Agencies that announce jobs only on Instagram or by word of mouth cannot be caught.
- Scraping job boards is against some boards' terms; keep this for personal use, at the gentle pace configured.
