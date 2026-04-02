"""
app/db/database.py — SQLite schema bootstrap.

The database file lives at  <project_root>/data/jobseeker.db
and is created automatically on first use.

Schema (all tables created here in plain SQL — no extra ORM dependency):

  jobs             — every job discovered or applied to
  feedback         — user explanations for why a job did/didn't match
  search_intents   — saved NL intent strings + their parsed JSON
  learning_signals — aggregated rejection patterns used to improve scoring
"""

import sqlite3
from pathlib import Path

# ── Path resolution ──────────────────────────────────────────────────────────
# Walk up from this file to find the project root (contains pyproject.toml / README.md).
_here = Path(__file__).resolve()
_project_root = _here.parent.parent.parent          # db/ → app/ → project root
DB_DIR = _project_root / "data"
DB_PATH = DB_DIR / "jobseeker.db"

# ── DDL ──────────────────────────────────────────────────────────────────────
_CREATE_JOBS = """
CREATE TABLE IF NOT EXISTS jobs (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    title                 TEXT    NOT NULL,
    company               TEXT    NOT NULL,
    location              TEXT,
    url                   TEXT,
    platform              TEXT,
    description           TEXT,
    applied               INTEGER DEFAULT 0,
    cover_letter_submitted INTEGER DEFAULT 0,
    expired               INTEGER DEFAULT 0,
    expired_at            TEXT,
    review_status         TEXT    DEFAULT 'pending',
    match_score           INTEGER DEFAULT 0,
    match_reasoning       TEXT,
    search_intent_id      INTEGER,                   -- FK → search_intents.id
    error                 TEXT,
    discovered_at         TEXT    DEFAULT (datetime('now')),
    applied_at            TEXT
);
"""

_CREATE_FEEDBACK = """
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL,                    -- FK → jobs.id
    categories  TEXT,                                -- JSON list of category strings
    free_text   TEXT,                                -- user's own words
    sentiment   TEXT    DEFAULT 'negative',          -- negative | positive | neutral
    created_at  TEXT    DEFAULT (datetime('now')),
    FOREIGN KEY(job_id) REFERENCES jobs(id)
);
"""

_CREATE_SEARCH_INTENTS = """
CREATE TABLE IF NOT EXISTS search_intents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_text    TEXT    NOT NULL,
    parsed_json TEXT,                                -- JSON blob from parse_intent()
    created_at  TEXT    DEFAULT (datetime('now'))
);
"""

_CREATE_LEARNING_SIGNALS = """
CREATE TABLE IF NOT EXISTS learning_signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_type     TEXT    NOT NULL,                -- 'rejection_pattern' | 'approval_pattern'
    description     TEXT    NOT NULL,                -- plain-text summary
    frequency       INTEGER DEFAULT 1,               -- how many times observed
    example_job_ids TEXT,                            -- JSON list of job ids
    last_updated    TEXT    DEFAULT (datetime('now'))
);
"""

_CREATE_PLATFORMS = """
CREATE TABLE IF NOT EXISTS platforms (
    name        TEXT PRIMARY KEY,    -- PLATFORM_NAME slug, e.g. 'linkedin'
    label       TEXT NOT NULL,       -- PLATFORM_LABEL, e.g. 'LinkedIn'
    enabled     INTEGER DEFAULT 1,   -- 1=enabled, 0=disabled
    notes       TEXT,                -- free-text notes (e.g. account type, tier)
    updated_at  TEXT DEFAULT (datetime('now'))
);
"""

_CREATE_APP_SETTINGS = """
CREATE TABLE IF NOT EXISTS app_settings (
    key         TEXT PRIMARY KEY,
    value_json  TEXT,
    updated_at  TEXT DEFAULT (datetime('now'))
);
"""

_CREATE_LEARNING_EVENTS = """
CREATE TABLE IF NOT EXISTS learning_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type      TEXT    NOT NULL,                -- field_identified | button_clicked | screen_learned | answer_resolved | auto_filled
    category        TEXT,                            -- text_input | select | radio | checkbox | button | screen
    element_label   TEXT,                            -- the label / button text recognised
    detail          TEXT,                            -- extra context (e.g. matched profile key)
    source          TEXT    DEFAULT 'bot',           -- bot | user | llm
    platform        TEXT,                            -- linkedin | dice | ...
    job_id          INTEGER,                         -- FK → jobs.id (nullable)
    created_at      TEXT    DEFAULT (datetime('now'))
);
"""

# ── Connection helper ─────────────────────────────────────────────────────────

def get_connection() -> sqlite3.Connection:
    """Return a connection to the local SQLite database, creating it if needed."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")         # safe for concurrent Streamlit reruns
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    """Create all tables if they don't exist yet.  Safe to call on every startup."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.executescript(
            _CREATE_JOBS
            + _CREATE_FEEDBACK
            + _CREATE_SEARCH_INTENTS
            + _CREATE_LEARNING_SIGNALS
            + _CREATE_PLATFORMS
            + _CREATE_APP_SETTINGS
            + _CREATE_LEARNING_EVENTS
        )
        # Migrate: add expired columns if missing (added after initial schema).
        cols = {row[1] for row in cur.execute("PRAGMA table_info(jobs)").fetchall()}
        if "expired" not in cols:
            cur.execute("ALTER TABLE jobs ADD COLUMN expired INTEGER DEFAULT 0")
        if "expired_at" not in cols:
            cur.execute("ALTER TABLE jobs ADD COLUMN expired_at TEXT")
        conn.commit()
    finally:
        conn.close()


# Run schema bootstrap on import so callers don't need to remember to call init_db().
init_db()
