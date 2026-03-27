# 🧞 JobSeeker Genie

> **Automated job application assistant** — powered by Playwright, OpenAI, and Streamlit.

JobSeeker Genie finds relevant job postings on LinkedIn, Dice, and other platforms, then applies automatically using your uploaded resume. A polished Streamlit interface lets you control every aspect of the process.

---

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Quick Start (Local)](#quick-start-local)
- [Running with Docker](#running-with-docker)
- [Configuration Reference](#configuration-reference)
- [Development Roadmap](#development-roadmap)
- [12-Factor Compliance](#12-factor-compliance)
- [Testing](#testing)
- [Contributing](#contributing)

---

## Features

| Feature | Status | Notes |
|---|---|---|
| Streamlit UI | ✅ Phase 1 | Dashboard, Resume, Job Search, Settings pages |
| Resume upload (PDF / DOCX / TXT) | ✅ Phase 1 | Parsed with `pdfplumber` / `python-docx` |
| AI resume enrichment | ✅ Phase 1 | OpenAI extracts summary + skills |
| Job search configuration | ✅ Phase 1 | Title, location, keywords, experience level |
| LinkedIn Easy Apply bot | ✅ Phase 1 | Single-step Easy Apply forms |
| Dice one-click Apply bot | ✅ Phase 1 | Direct-apply listings |
| Background polling scheduler | ✅ Phase 1 | APScheduler, configurable interval |
| Docker support | ✅ Phase 1 | Dockerfile + docker-compose |
| 12-factor configuration | ✅ Phase 1 | All config via env vars |
| Multi-step form automation | 🔜 Phase 2 | Cover letters, multi-page forms |
| AI job-match scoring | 🔜 Phase 2 | Skip low-match postings automatically |
| More platforms (Indeed, ZipRecruiter) | 🔜 Phase 3 | Pluggable bot architecture |
| Application tracking database | 🔜 Phase 3 | Persist history across sessions |

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                  Streamlit UI (app/main.py)          │
│   Dashboard │ Resume │ Job Search │ Settings         │
└───────────────────────┬─────────────────────────────┘
                        │
          ┌─────────────▼──────────────┐
          │     Core Business Logic     │
          │  resume_parser  scheduler   │
          │  job_searcher               │
          └──────┬──────────┬──────────┘
                 │          │
    ┌────────────▼──┐  ┌────▼────────────┐
    │  AI Module     │  │ Automation Bots  │
    │  openai_client │  │ linkedin_bot     │
    │                │  │ dice_bot         │
    └────────────────┘  └──────────────────┘
                              │
                    ┌─────────▼─────────┐
                    │  Playwright Browser│
                    │  (Chromium)        │
                    └───────────────────┘
```

All configuration flows in from **environment variables** (12-factor). No secrets are ever committed to the repository.

---

## Project Structure

```
jobseeker-genie/
├── app/
│   ├── main.py                  # Streamlit entry point
│   ├── config.py                # Pydantic-settings 12-factor config
│   ├── ai/
│   │   └── openai_client.py     # Resume enrichment, job matching, cover letters
│   ├── automation/
│   │   ├── base_bot.py          # Abstract Playwright base class
│   │   ├── linkedin_bot.py      # LinkedIn Easy Apply automation
│   │   └── dice_bot.py          # Dice.com automation
│   ├── core/
│   │   ├── resume_parser.py     # PDF / DOCX / TXT parsing
│   │   ├── job_searcher.py      # Orchestrates all platform bots
│   │   └── scheduler.py         # APScheduler background polling
│   └── ui/
│       └── pages/
│           ├── dashboard.py     # Live stats + activity log
│           ├── resume.py        # Upload + AI parse
│           ├── jobs.py          # Search config + bot control
│           └── settings.py      # Credentials + Playwright options
├── tests/
│   ├── test_config.py
│   └── test_resume_parser.py
├── scripts/
│   ├── setup.sh                 # One-time local dev setup
│   └── run_local.sh             # Start the app locally
├── Dockerfile
├── docker-compose.yml
├── .env.example                 # Copy to .env and fill in secrets
├── requirements.txt
└── pyproject.toml
```

---

## Prerequisites

| Tool | Version |
|---|---|
| Python | 3.11+ |
| pip | latest |
| Docker & Docker Compose | (optional, for containerised run) |
| OpenAI API key | required for AI features |

---

## Quick Start (Local)

```bash
# 1. Clone the repo
git clone https://github.com/rayme11/jobseeker-genie.git
cd jobseeker-genie

# 2. Run the one-time setup script
bash scripts/setup.sh

# 3. Edit credentials
#    Open .env in your editor and fill in:
#      OPENAI_API_KEY, LINKEDIN_EMAIL, LINKEDIN_PASSWORD, DICE_EMAIL, DICE_PASSWORD

# 4. Start the app
bash scripts/run_local.sh

# The UI is now at http://localhost:8501
```

### Step-by-step walkthrough

1. **Resume page** — Upload your PDF or DOCX resume. The app uses OpenAI to extract a summary and your top skills.
2. **Job Search page** — Enter the job title (e.g. `Software Engineer`), location, and optional keywords. Select the platforms and set the polling interval.
3. **Settings page** — Verify your credentials and choose whether to run Playwright in headless mode.
4. **Job Search page → Start Bot** — Click **▶ Start Bot**. The bot runs immediately and then repeats at the configured interval.
5. **Dashboard** — Watch live stats and an activity log as applications roll in.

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

> **Note:** The Docker container always runs Playwright in headless mode (`PLAYWRIGHT_HEADLESS=true`). Uploaded resumes are persisted in the local `./uploads` volume mount.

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
| `PLAYWRIGHT_SLOW_MO` | `0` | Milliseconds delay between actions (useful for debugging) |
| `POLL_INTERVAL_MINUTES` | `60` | How often the scheduler re-runs the job search |
| `UPLOAD_DIR` | `uploads` | Directory for saved resume files |

---

## Development Roadmap

### ✅ Phase 1 — Foundation (current)
- Streamlit multi-page UI
- Resume upload + AI parsing (PDF, DOCX, TXT)
- LinkedIn Easy Apply (single-step forms)
- Dice direct-apply
- APScheduler polling
- 12-factor config, Docker, test suite

### 🔜 Phase 2 — Smarter Applications
- AI job-match scoring (skip poor matches automatically)  
- Multi-step Easy Apply form automation  
- AI-generated cover letters injected into application forms  
- Resume tailoring suggestions per job posting  
- Persistent application history (SQLite / PostgreSQL)

### 🔜 Phase 3 — More Platforms & Analytics
- Indeed, ZipRecruiter, Glassdoor bots  
- Application analytics dashboard (charts, funnel)  
- Email notifications on successful applications  
- Proxy / anti-bot-detection support  
- Cloud deployment (AWS / GCP one-command deploy)

---

## 12-Factor Compliance

| Factor | Implementation |
|---|---|
| **Codebase** | Single repo, tracked in Git |
| **Dependencies** | `requirements.txt` + `pyproject.toml` |
| **Config** | All via env vars, loaded with `pydantic-settings` |
| **Backing services** | OpenAI API treated as an attached resource |
| **Build, release, run** | `Dockerfile` separates build from run |
| **Processes** | Stateless app processes; state in session / DB |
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

1. Fork the repo and create a feature branch.
2. Run `bash scripts/setup.sh` to prepare your environment.
3. Write tests for new features.
4. Use `ruff check .` and `ruff format .` before committing.
5. Open a pull request with a clear description.

---

> **Disclaimer:** Use responsibly and in compliance with each job platform's Terms of Service. Automated applications may violate some platforms' usage policies — review them before enabling the bot.

