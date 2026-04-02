# 🧞 JobSeeker Genie

> **Automated job application assistant** — powered by Playwright, OpenAI, and Streamlit.  
> Current version: **v0.2.0 — Learning Phase**  
> Author: [R. Maldonado](https://www.linkedin.com/in/rmaldonado)

JobSeeker Genie finds relevant job postings on LinkedIn, Dice, and other platforms, scores them with AI against your intent, lets you review and approve before the bot applies, and learns from your feedback over time to keep improving its matching accuracy.

> **⚠️ Educational Purpose Disclaimer**  
> This project is built **strictly for educational and demonstration purposes**. It showcases how Playwright browser automation and Large Language Models (LLMs) can work together to learn over time — recognising form fields, making decisions, handling dropdowns and radio buttons, interpreting screen layouts, and incorporating user feedback to improve with each interaction.  
>
> **This project is not intended to circumvent, violate, or bypass the Terms of Service or usage policies of LinkedIn, Dice, or any other job search platform.** Users are solely responsible for ensuring their use of this software complies with all applicable platform policies and laws.  
>
> This is a **work in progress**. Everyone is welcome to **fork the project, contribute, and expand it** for their own learning and experimentation.

---

## Table of Contents

- [Features](#features)
- [Screenshot](#screenshot)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Quick Start (Local)](#quick-start-local)
- [Running with Docker](#running-with-docker)
- [User Workflow](#user-workflow)
- [Cover Letter System](#cover-letter-system)
- [Learning Phase & Job Review](#learning-phase--job-review)
- [Adaptive Learning](#adaptive-learning)
- [Adding a New Job Platform](#adding-a-new-job-platform)
- [Configuration Reference](#configuration-reference)
- [Development Roadmap](#development-roadmap)
- [12-Factor Compliance](#12-factor-compliance)
- [Testing](#testing)
- [Contributing](#contributing)

---

## Features

| Feature | Status | Notes |
|---|---|---|
| Streamlit UI (7 pages) | ✅ | Dashboard, Resume, Cover Letter, Job Search, Job Review, Learning, Settings |
| Resume upload (PDF / DOCX / TXT) | ✅ | Parsed with `pdfplumber` / `python-docx` |
| AI resume enrichment | ✅ | OpenAI extracts summary + skills |
| Natural-language job intent | ✅ | Plain-English description → structured search criteria |
| AI job-match scoring | ✅ | 0–100 score with reasoning, highlights, and concerns |
| Two-phase discover → review → apply | ✅ | Bots discover; you approve; then bot applies |
| Job Review UI | ✅ | Approve / reject jobs inline before any application is sent |
| Template-based cover letters | ✅ | 4 templates (professional, technical, creative, executive) |
| AI cover letter generation | ✅ | Uses resume highlights + job details; TXT + PDF export |
| Auto-attach cover letter | ✅ | Bot detects and fills cover letter fields automatically |
| Feedback & mismatch categories | ✅ | Tag rejected jobs with 13 predefined reasons + free text |
| Adaptive learning signals | ✅ | AI scorer improves over time from your feedback |
| SQLite persistence | ✅ | 5 tables: jobs, feedback, intents, learning signals, platforms |
| LinkedIn Easy Apply bot | ✅ | Single-step Easy Apply forms |
| Dice one-click Apply bot | ✅ | Direct-apply listings |
| Plugin registry | ✅ | Add new platforms with zero changes to core code |
| Background polling scheduler | ✅ | APScheduler, configurable interval |
| Docker support | ✅ | Dockerfile + docker-compose |
| 12-factor configuration | ✅ | All config via env vars / `.env` |
| Indeed / Glassdoor / ZipRecruiter | 🔜 | Credential slots already wired; bots in progress |
| Multi-page Easy Apply automation | ✅ | Interactive wizard with learning-over-time decisions |
| Learning Dashboard | ✅ | Tracks fields discovered, buttons learned, scoring, and event timeline |
| Application analytics dashboard | 🔜 | Charts, funnel, success rate |
| Cloud deployment | 🔜 | AWS / GCP one-command deploy |

---

## Screenshot

<p align="center">
  <img src="assets/jobseeker-genie-screenshot.png" alt="JobSeeker Genie — Job Review page" width="900" />
</p>

---

## Architecture

```mermaid
graph TD
    subgraph UI["Streamlit UI — app/main.py"]
        direction LR
        P1[Dashboard] ~~~ P2[Resume] ~~~ P3[Cover Letter] ~~~ P4[Job Search] ~~~ P5[Job Review] ~~~ P6[Learning] ~~~ P7[Settings]
    end

    subgraph Core["Core Business Logic"]
        resume_parser
        job_searcher
        scheduler
        wizard_decisions
    end

    subgraph AI["AI Module"]
        openai_client
        job_intent
        cover_letter
    end

    subgraph Plugins["Plugin Registry — registry.py"]
        linkedin_bot
        dice_bot
    end

    UI --> Core
    Core --> AI
    Core --> Plugins
    Plugins --> PW["Playwright (Chromium)"]
    PW --> DB["SQLite (data/) — jobs · feedback · intents · learning_signals/events · platforms · app_settings"]
```

All configuration flows in from **environment variables** (12-factor). No secrets are ever committed to the repository.

---

## Project Structure

```
jobseeker-genie/
├── app/
│   ├── main.py                      # Streamlit entry point (6 pages)
│   ├── config.py                    # Pydantic-settings 12-factor config
│   ├── ai/
│   │   ├── openai_client.py         # Shared OpenAI client
│   │   ├── job_intent.py            # NL intent parser + adaptive job scorer
│   │   └── cover_letter.py          # Template engine + AI generation + PDF export
│   ├── automation/
│   │   ├── registry.py              # Plugin registry (lazy-loads bots)
│   │   ├── base_bot.py              # Abstract Playwright base class
│   │   ├── linkedin_bot.py          # LinkedIn Easy Apply automation
│   │   └── dice_bot.py              # Dice.com automation
│   ├── core/
│   │   ├── resume_parser.py         # PDF / DOCX / TXT parsing
│   │   ├── job_searcher.py          # Orchestrates discover → review → apply
│   │   └── scheduler.py             # APScheduler background polling
│   ├── db/
│   │   ├── database.py              # SQLite schema bootstrap (WAL mode)
│   │   └── repository.py            # Full CRUD + learning signals helpers
│   ├── templates/
│   │   └── cover_letters/           # professional / technical / creative / executive
│   └── ui/
│       └── pages/
│           ├── dashboard.py         # Live stats + activity log
│           ├── resume.py            # Upload + AI parse
│           ├── cover_letter.py      # Template selector + AI generator + download
│           ├── jobs.py              # NL intent + discover + scheduler
│           ├── job_review.py        # Approve / reject + feedback + apply queue
│           └── settings.py          # Dynamic per-platform credential management
├── data/
│   └── jobseeker.db                 # Auto-created SQLite database
├── tests/
│   ├── test_config.py
│   └── test_resume_parser.py
├── scripts/
│   ├── setup.sh                     # One-time local dev setup
│   └── run_local.sh                 # Start the app locally
├── Dockerfile
├── docker-compose.yml
├── .env.example                     # Copy to .env and fill in secrets
├── requirements.txt
└── pyproject.toml
```

---

## Prerequisites

| Tool | Version |
|---|---|
| Python | 3.10+ |
| pip | latest |
| Docker & Docker Compose | optional — for containerised run |
| OpenAI API key | required for AI features |

---

## Quick Start (Local)

```bash
# 1. Clone the repo
git clone https://github.com/rayme11/jobseeker-genie.git
cd jobseeker-genie

# 2. Run the one-time setup script
bash scripts/setup.sh
# ✓ Checks Python 3.10+, creates .venv, installs dependencies,
#   downloads Playwright/Chromium, copies .env.example → .env

# 3. Edit credentials
#    Open .env in your editor and fill in:
#      OPENAI_API_KEY, LINKEDIN_EMAIL, LINKEDIN_PASSWORD, DICE_EMAIL, DICE_PASSWORD

# 4. Start the app
bash scripts/run_local.sh

# The UI is now at http://localhost:8501
```

---

## Running with Docker

```bash
# Copy and edit your credentials
cp .env.example .env
# edit .env

# Build and start
docker compose up --build

# The UI is available at http://localhost:8501

# Stop
docker compose down
```

> **Note:** The Docker container always runs Playwright in headless mode (`PLAYWRIGHT_HEADLESS=true`). Uploaded resumes are persisted in the local `./uploads` volume mount. The SQLite database is persisted in `./data`.

---

## User Workflow

The app follows a **Discover → Review → Apply** pattern to make sure the bot only applies to jobs you actually want.

1. **Resume page** — Upload your PDF, DOCX, or TXT resume. OpenAI extracts a summary and your top skills.
2. **Cover Letter page** _(optional)_ — Pick a template and generate a personalised cover letter. Download as TXT or PDF, or enable auto-attach so the bot fills cover letter fields automatically.
3. **Job Search page** — Describe what you're looking for in plain English (e.g. _"Senior Python engineer, remote, fintech preferred, no relocation"_). Select platforms and hit **Discover Jobs**.
4. **Job Review page** — Inspect every discovered job with its AI match score (0–100). **Approve** what looks good or **Reject** with a reason. Approved jobs move to the Apply Queue.
5. **Job Review → Apply Queue tab** — Click **Apply to All Approved** to let the bot submit applications only for jobs you chose.
6. **Dashboard** — Watch live stats and an activity log as applications are processed.
7. **Settings page** — Manage credentials for each platform, toggle platforms on/off, and configure Playwright options.

---

## Cover Letter System

The cover letter engine lives in `app/ai/cover_letter.py` and `app/templates/cover_letters/`.

**Available templates:**

| Template | Best for |
|---|---|
| `professional` | General corporate roles |
| `technical` | Engineering / developer positions |
| `creative` | Design, marketing, content roles |
| `executive` | Leadership / director-level positions |

**How it works:**
1. Select a template in the **Cover Letter** page.
2. The AI extracts key highlights from your parsed resume (skills, experience, achievements).
3. OpenAI fills the template using those highlights plus the job title and company name.
4. Download the result as **TXT** or **PDF** (`fpdf2`).
5. Enable **Auto-attach** in the settings so the LinkedIn/Dice bot automatically injects the cover letter text into any application form that includes a cover letter field.

---

## Learning Phase & Job Review

Before the bot applies to anything, every discovered job goes through a human review step.

### Discovering jobs

On the **Job Search** page, enter a plain-English intent:

```
Senior backend engineer, Python or Go, fully remote, healthtech or fintech,
IC role, no consulting, no relocation required
```

The app parses this into structured criteria (titles, locations, remote flag, seniority, excluded terms) using OpenAI, then runs the bots on all enabled platforms to collect raw listings. Each listing is scored 0–100 against your intent.

### Reviewing jobs

The **Job Review** page has three tabs:

- **Discovered Jobs** — Each job shows company, title, location, and an AI match score badge (green ≥ 75 / yellow ≥ 50 / red < 50). Expand the AI reasoning to see highlights and concerns. Click **Approve** or **Reject**.
- **Apply Queue** — Approved jobs waiting for submission. Click **Apply to All Approved** to run the bot.
- **Feedback History** — A bar chart of your mismatch signals and the full raw feedback log.

### Rejecting a job

When you reject a job, an inline panel opens with:
- **Mismatch categories** (multi-select) — choose one or more reasons from 13 predefined options such as _Wrong seniority level_, _Contract when seeking FTE_, _Requires relocation_, _Unrelated industry_, etc.
- **Free-text notes** — add any additional context.

---

## Adaptive Learning

Every piece of rejection feedback is stored in SQLite and converted into a **learning signal** that is injected into the AI scoring prompt on subsequent searches.

Over time the scorer learns patterns like:
- You consistently reject roles below senior level → future scores penalise mid-level titles
- You reject anything requiring a security clearance → the scorer will flag this as a concern
- You always approve remote fintech roles → these receive a score boost

Learning signals are visible in the **Feedback History** tab. The current active learning context is shown in a collapsible expander on the Job Review page so you can see exactly what the AI knows about your preferences.

---

## Adding a New Job Platform

The bot system is built on a **plugin registry** (`app/automation/registry.py`). Adding a new platform requires no changes to core code — just three steps:

### Step 1 — Create a bot file

```python
# app/automation/indeed_bot.py
import os
from app.automation.base_bot import BaseBot
from app.automation import registry

class IndeedBot(BaseBot):
    PLATFORM_NAME    = "indeed"
    PLATFORM_LABEL   = "Indeed"
    PLATFORM_URL     = "https://www.indeed.com"
    CREDENTIAL_FIELDS = [
        {"key": "email",    "label": "Email",    "type": "text"},
        {"key": "password", "label": "Password", "type": "password"},
    ]

    def __init__(self, credentials=None):
        super().__init__(credentials)
        self._email    = (credentials or {}).get("email")    or os.environ.get("INDEED_EMAIL", "")
        self._password = (credentials or {}).get("password") or os.environ.get("INDEED_PASSWORD", "")

    def discover_jobs(self, config):
        # ... Playwright scraping logic ...
        return []

    def apply_to_url(self, url, config):
        # ... Playwright apply logic ...
        return False, False   # (applied, cover_letter_used)

registry.register(IndeedBot)
```

### Step 2 — Add to the loader list

```python
# app/automation/registry.py  →  _BOT_MODULES list
_BOT_MODULES = [
    "app.automation.linkedin_bot",
    "app.automation.dice_bot",
    "app.automation.indeed_bot",   # ← add this line
]
```

### Step 3 — Add credentials to `.env`

```dotenv
INDEED_EMAIL=you@example.com
INDEED_PASSWORD=secret
```

The Settings page, Job Search multiselect, and the DB `platforms` table all update automatically — no other changes needed.

---

## Configuration Reference

All settings are environment variables. Copy `.env.example` to `.env` and customise.

| Variable | Default | Description |
|---|---|---|
| `APP_NAME` | `JobSeeker Genie` | Display name |
| `DEBUG` | `false` | Enable debug screenshots and verbose logging |
| `LOG_LEVEL` | `INFO` | Python log level |
| `OPENAI_API_KEY` | _(required)_ | OpenAI API key |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model for AI features |
| `LINKEDIN_EMAIL` | _(required for LinkedIn)_ | LinkedIn account email |
| `LINKEDIN_PASSWORD` | _(required for LinkedIn)_ | LinkedIn account password |
| `DICE_EMAIL` | _(required for Dice)_ | Dice account email |
| `DICE_PASSWORD` | _(required for Dice)_ | Dice account password |
| `PLAYWRIGHT_HEADLESS` | `true` | Run browser headlessly |
| `PLAYWRIGHT_SLOW_MO` | `0` | Milliseconds delay between actions |
| `POLL_INTERVAL_MINUTES` | `60` | Scheduler re-run interval |
| `UPLOAD_DIR` | `uploads` | Directory for saved resume files |

**Additional platforms** follow the naming convention `{PLATFORM_NAME_UPPER}_{FIELD_UPPER}`, e.g. `INDEED_EMAIL`, `GLASSDOOR_PASSWORD`. See `.env.example` for commented examples.

---

## Development Roadmap

### ✅ Phase 1 — Foundation
- Streamlit multi-page UI
- Resume upload + AI parsing (PDF, DOCX, TXT)
- LinkedIn Easy Apply + Dice direct-apply bots
- APScheduler polling, 12-factor config, Docker, test suite

### ✅ Phase 2 — Cover Letters
- Template-based cover letter engine (4 templates)
- AI generation using resume highlights
- TXT + PDF export (`fpdf2`)
- Bot auto-detection and injection of cover letter fields

### ✅ Phase 3 — Learning Phase
- Natural-language job intent parsing
- AI job-match scoring (0–100) with reasoning
- Two-phase discover → review → apply workflow
- Job Review UI with approve / reject
- Mismatch category taxonomy (13 categories)
- SQLite persistence (5 tables, WAL mode)
- Adaptive learning signals injected into AI scorer

### ✅ Phase 4 — Plugin Registry
- `registry.py` — zero-touch extensibility for new platforms
- Dynamic Settings page (expanders per platform)
- Dynamic Job Search multiselect
- Platform enable/disable stored in DB

### 🔜 Phase 5 — More Platforms & Analytics
- Indeed, ZipRecruiter, Glassdoor bots
- Multi-step / multi-page Easy Apply form automation
- Application analytics dashboard (charts, funnel)
- Email notifications on successful applications
- Cloud deployment (AWS / GCP one-command deploy)

---

## 12-Factor Compliance

| Factor | Implementation |
|---|---|
| **Codebase** | Single repo, tracked in Git |
| **Dependencies** | `requirements.txt` + `pyproject.toml` |
| **Config** | All via env vars, loaded with `pydantic-settings` |
| **Backing services** | OpenAI API and SQLite treated as attached resources |
| **Build, release, run** | `Dockerfile` separates build from run |
| **Processes** | Stateless app processes; state in SQLite / session |
| **Port binding** | Streamlit binds to `PORT` (default 8501) |
| **Concurrency** | APScheduler handles background work in the same process |
| **Disposability** | Fast startup; `stop_scheduler()` for graceful shutdown |
| **Dev/prod parity** | Same Docker image in dev and prod |
| **Logs** | Written to stdout/stderr via Python `logging` |
| **Admin processes** | `scripts/setup.sh` for one-off setup tasks |

---

## Testing

```bash
# Activate the virtual environment
source .venv/bin/activate

# Run all tests
pytest

# Run with coverage report
pytest --cov=app --cov-report=term-missing

# Run only config tests
pytest tests/test_config.py -v
```

---

## Contributing

Contributions are welcome! This is an open educational project and everyone is free to fork, expand, and improve it.

1. Fork the repo and create a feature branch.
2. Run `bash scripts/setup.sh` to prepare your environment.
3. Write tests for new features.
4. Use `ruff check .` and `ruff format .` before committing.
5. Open a pull request with a clear description.

---

## Author

**R. Maldonado** — [LinkedIn](https://www.linkedin.com/in/rmaldonado)

---

> **Disclaimer:** This software is provided for **educational and demonstration purposes only**. It is not designed or intended to circumvent, violate, or bypass the Terms of Service or usage policies of LinkedIn, Dice, Indeed, or any other job search platform. Automated applications may violate some platforms' usage policies — review them before enabling the bot. Use responsibly and at your own risk.

