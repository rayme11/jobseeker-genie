"""
app/db/repository.py — All database read/write operations.

Every function opens and closes its own connection so it is safe to call
from multiple Streamlit reruns without connection leaks.

Public API
----------
save_search_intent(raw_text, parsed)            -> int   (intent_id)
save_job(job_result, intent_id=None)            -> int   (job_id)
update_job_review(job_id, status, score, reason)-> None
mark_job_applied(job_id, cl_submitted=False)    -> None
mark_job_expired(job_id)                        -> None
save_feedback(job_id, categories, free_text,
              sentiment='negative')             -> int   (feedback_id)
get_all_jobs(limit=200)                         -> list[dict]
get_job(job_id)                                 -> dict | None
get_feedback_for_job(job_id)                    -> list[dict]
get_rejection_patterns()                        -> list[dict]  # aggregated for LLM prompt
get_learning_context()                          -> str          # plain-text for LLM injection
refresh_learning_signals()                      -> None         # recompute from raw feedback
"""

import json
import logging
from typing import Any

from app.db.database import get_connection

logger = logging.getLogger(__name__)


# ── Search intents ────────────────────────────────────────────────────────────

def save_search_intent(raw_text: str, parsed: dict[str, Any]) -> int:
    """Persist a parsed search intent and return its row id."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO search_intents (raw_text, parsed_json) VALUES (?, ?)",
            (raw_text.strip(), json.dumps(parsed)),
        )
        conn.commit()
        return cur.lastrowid  # type: ignore[return-value]
    finally:
        conn.close()


def get_latest_intent() -> dict[str, Any] | None:
    """Return the most recently saved parsed intent dict, or None."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT parsed_json FROM search_intents ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row and row["parsed_json"]:
            return json.loads(row["parsed_json"])
        return None
    finally:
        conn.close()


# ── Jobs ─────────────────────────────────────────────────────────────────────

def save_job(job: Any, intent_id: int | None = None) -> int:
    """
    Persist a JobResult (dataclass) and return its row id.

    Uses url+platform as a natural dedup key; if a matching row already
    exists the existing row id is returned without inserting a duplicate.
    """
    conn = get_connection()
    try:
        # Dedup check
        existing = conn.execute(
            "SELECT id FROM jobs WHERE url = ? AND platform = ?",
            (job.url, job.platform),
        ).fetchone()
        if existing:
            return existing["id"]

        cur = conn.execute(
            """
            INSERT INTO jobs
              (title, company, location, url, platform, description,
               applied, cover_letter_submitted, review_status,
               match_score, match_reasoning, search_intent_id, error)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                job.title,
                job.company,
                job.location,
                job.url,
                job.platform,
                job.description,
                int(job.applied),
                int(job.cover_letter_submitted),
                job.review_status,
                job.match_score,
                job.match_reasoning,
                intent_id,
                job.error,
            ),
        )
        conn.commit()
        return cur.lastrowid  # type: ignore[return-value]
    finally:
        conn.close()


def update_job_review(
    job_id: int,
    status: str,
    score: int | None = None,
    reasoning: str | None = None,
) -> None:
    """Update the review status (and optionally the AI score) for a stored job."""
    conn = get_connection()
    try:
        fields = ["review_status = ?"]
        params: list[Any] = [status]
        if score is not None:
            fields.append("match_score = ?")
            params.append(score)
        if reasoning is not None:
            fields.append("match_reasoning = ?")
            params.append(reasoning)
        params.append(job_id)
        conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", params)  # nosec B608 — fields are hardcoded literals, not user input
        conn.commit()
    finally:
        conn.close()


def mark_job_applied(job_id: int, cl_submitted: bool = False) -> None:
    """Mark a job as applied in the database."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE jobs SET applied = 1, cover_letter_submitted = ?, "
            "applied_at = datetime('now') WHERE id = ?",
            (int(cl_submitted), job_id),
        )
        conn.commit()
    finally:
        conn.close()


def mark_job_expired(job_id: int) -> None:
    """Mark a job as expired / no longer accepting applications."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE jobs SET expired = 1, expired_at = datetime('now') WHERE id = ?",
            (job_id,),
        )
        conn.commit()
    finally:
        conn.close()


def get_all_jobs(limit: int = 200) -> list[dict[str, Any]]:
    """Return the most recent jobs as plain dicts (most recent first)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_job(job_id: int) -> dict[str, Any] | None:
    """Return a single job by id, or None."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ── Feedback ──────────────────────────────────────────────────────────────────

def save_feedback(
    job_id: int,
    categories: list[str],
    free_text: str,
    sentiment: str = "negative",
) -> int:
    """Save user mismatch feedback and trigger a learning signals refresh."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO feedback (job_id, categories, free_text, sentiment) VALUES (?,?,?,?)",
            (job_id, json.dumps(categories), free_text.strip(), sentiment),
        )
        conn.commit()
        feedback_id = cur.lastrowid
    finally:
        conn.close()

    # Recompute learning signals after each new piece of feedback
    try:
        refresh_learning_signals()
    except Exception as exc:
        logger.warning("Learning signal refresh failed: %s", exc)

    return feedback_id  # type: ignore[return-value]


def get_feedback_for_job(job_id: int) -> list[dict[str, Any]]:
    """Return all feedback rows for a specific job."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM feedback WHERE job_id = ? ORDER BY id DESC", (job_id,)
        ).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            d["categories"] = json.loads(d.get("categories") or "[]")
            results.append(d)
        return results
    finally:
        conn.close()


def get_all_feedback(limit: int = 500) -> list[dict[str, Any]]:
    """Return recent feedback joined with job info for the history view."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT f.id, f.job_id, f.categories, f.free_text, f.sentiment, f.created_at,
                   j.title, j.company, j.platform
            FROM feedback f
            JOIN jobs j ON j.id = f.job_id
            ORDER BY f.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            d["categories"] = json.loads(d.get("categories") or "[]")
            results.append(d)
        return results
    finally:
        conn.close()


# ── Learning signals ──────────────────────────────────────────────────────────

# Pre-defined rejection categories users can select in the UI.
MISMATCH_CATEGORIES = [
    "Wrong seniority level",
    "Different job function / role type",
    "Location not acceptable",
    "Requires relocation",
    "Industry not relevant",
    "Company size / culture concern",
    "Required skills don't match my background",
    "Tech stack mismatch",
    "Compensation likely too low",
    "Contract / freelance only",
    "Duplicate listing",
    "Misleading job title",
    "Other",
]


def refresh_learning_signals() -> None:
    """
    Recompute aggregated learning signals from raw feedback rows.

    For each category that appears in feedback, upsert a learning_signal row
    with an updated frequency count.  This is kept simple (no ML) but gives
    the LLM enough context to improve future scoring.
    """
    conn = get_connection()
    try:
        rows = conn.execute("SELECT id, job_id, categories FROM feedback").fetchall()
    finally:
        conn.close()

    # Tally category frequencies
    from collections import Counter
    category_counter: Counter = Counter()
    category_job_ids: dict[str, list[int]] = {}

    for row in rows:
        cats = json.loads(row["categories"] or "[]")
        for cat in cats:
            category_counter[cat] += 1
            category_job_ids.setdefault(cat, []).append(row["job_id"])

    conn = get_connection()
    try:
        for cat, freq in category_counter.items():
            existing = conn.execute(
                "SELECT id FROM learning_signals WHERE signal_type='rejection_pattern' AND description=?",
                (cat,),
            ).fetchone()
            job_ids_json = json.dumps(list(set(category_job_ids[cat]))[-20:])
            if existing:
                conn.execute(
                    "UPDATE learning_signals SET frequency=?, example_job_ids=?, "
                    "last_updated=datetime('now') WHERE id=?",
                    (freq, job_ids_json, existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO learning_signals "
                    "(signal_type, description, frequency, example_job_ids) VALUES (?,?,?,?)",
                    ("rejection_pattern", cat, freq, job_ids_json),
                )
        conn.commit()
    finally:
        conn.close()


def get_rejection_patterns() -> list[dict[str, Any]]:
    """Return rejection patterns ordered by frequency (most common first)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT description, frequency FROM learning_signals "
            "WHERE signal_type='rejection_pattern' ORDER BY frequency DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_learning_context() -> str:
    """
    Build a plain-text block summarising past rejection patterns for LLM injection.

    This string is injected into the job scoring prompt so the model knows which
    patterns have been repeatedly flagged — making scoring smarter over time.
    """
    patterns = get_rejection_patterns()
    if not patterns:
        return ""

    lines = ["Past feedback patterns (learn from these when scoring):"]
    for p in patterns[:10]:          # top-10 most frequent
        lines.append(f"  - {p['description']} (flagged {p['frequency']} time(s))")
    return "\n".join(lines)


# ── Platform persistence ──────────────────────────────────────────────────────

def sync_platforms(registered: list[dict]) -> None:
    """Upsert registered platforms into the DB so new bots are stored on first run.

    Args:
        registered: list of dicts from registry.registered_platforms()
                    Each has keys: name, label.
    """
    conn = get_connection()
    try:
        for p in registered:
            existing = conn.execute(
                "SELECT name FROM platforms WHERE name = ?", (p["name"],)
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO platforms (name, label, enabled) VALUES (?, ?, 1)",
                    (p["name"], p["label"]),
                )
        conn.commit()
    finally:
        conn.close()


def get_enabled_platforms() -> list[str]:
    """Return the list of platform name slugs that are currently enabled in the DB."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT name FROM platforms WHERE enabled = 1 ORDER BY label"
        ).fetchall()
        return [r["name"] for r in rows]
    finally:
        conn.close()


def set_platform_enabled(platform_name: str, enabled: bool) -> None:
    """Enable or disable a platform by name slug."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE platforms SET enabled = ?, updated_at = datetime('now') WHERE name = ?",
            (int(enabled), platform_name),
        )
        conn.commit()
    finally:
        conn.close()


def get_all_platforms() -> list[dict[str, Any]]:
    """Return all platform rows as dicts (for the settings UI)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT name, label, enabled, notes, updated_at FROM platforms ORDER BY label"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ── App settings persistence ────────────────────────────────────────────────

def get_application_profile() -> dict[str, Any]:
    """Return the saved application profile JSON, or an empty dict."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT value_json FROM app_settings WHERE key = ?",
            ("application_profile",),
        ).fetchone()
        if row and row["value_json"]:
            return json.loads(row["value_json"])
        return {}
    finally:
        conn.close()


def save_application_profile(profile: dict[str, Any]) -> None:
    """Upsert the application profile JSON blob."""
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = datetime('now')
            """,
            ("application_profile", json.dumps(profile)),
        )
        conn.commit()
    finally:
        conn.close()


# ── Learning Events ──────────────────────────────────────────────────────────

def record_learning_event(
    event_type: str,
    *,
    category: str | None = None,
    element_label: str | None = None,
    detail: str | None = None,
    source: str = "bot",
    platform: str | None = None,
    job_id: int | None = None,
) -> None:
    """Insert a single learning event row."""
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO learning_events
                (event_type, category, element_label, detail, source, platform, job_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (event_type, category, element_label, detail, source, platform, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_learning_stats() -> dict[str, Any]:
    """Return aggregate stats for the learning dashboard."""
    conn = get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM learning_events").fetchone()[0]

        by_type = {}
        for row in conn.execute(
            "SELECT event_type, COUNT(*) AS cnt FROM learning_events GROUP BY event_type ORDER BY cnt DESC"
        ):
            by_type[row["event_type"]] = row["cnt"]

        by_category = {}
        for row in conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM learning_events WHERE category IS NOT NULL GROUP BY category ORDER BY cnt DESC"
        ):
            by_category[row["category"]] = row["cnt"]

        by_platform = {}
        for row in conn.execute(
            "SELECT platform, COUNT(*) AS cnt FROM learning_events WHERE platform IS NOT NULL GROUP BY platform ORDER BY cnt DESC"
        ):
            by_platform[row["platform"]] = row["cnt"]

        by_source = {}
        for row in conn.execute(
            "SELECT source, COUNT(*) AS cnt FROM learning_events GROUP BY source ORDER BY cnt DESC"
        ):
            by_source[row["source"]] = row["cnt"]

        recent = []
        for row in conn.execute(
            "SELECT * FROM learning_events ORDER BY id DESC LIMIT 50"
        ):
            recent.append(dict(row))

        unique_labels = conn.execute(
            "SELECT COUNT(DISTINCT element_label) FROM learning_events WHERE element_label IS NOT NULL"
        ).fetchone()[0]

        return {
            "total_events": total,
            "by_type": by_type,
            "by_category": by_category,
            "by_platform": by_platform,
            "by_source": by_source,
            "unique_labels": unique_labels,
            "recent": recent,
        }
    finally:
        conn.close()

