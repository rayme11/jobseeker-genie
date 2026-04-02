"""
app/core/job_searcher.py — Orchestrates job searches across all configured platforms.

Two-phase workflow:
  1. discover_jobs() — scrape listings without applying (Learning Phase).
                       Results go to the Job Review page for human approval.
  2. apply_approved_jobs() — apply only to jobs the user has approved.

run_job_search() runs both phases in one call (legacy / auto-approve mode).

Platform extensibility
----------------------
This module is platform-agnostic.  It delegates to whichever bots are
registered in  app.automation.registry.  To add a new job site, create a
new bot module — no changes here are required.
"""

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# Review status values stored on each JobResult
REVIEW_PENDING = "pending"
REVIEW_APPROVED = "approved"
REVIEW_REJECTED = "rejected"

# Default set of platforms to search (must match PLATFORM_NAME on each bot)
DEFAULT_PLATFORMS = ["linkedin", "dice"]


@dataclass
class JobSearchConfig:
    """Holds all parameters for a job search run."""

    job_title: str
    location: str = ""
    keywords: list[str] = field(default_factory=list)
    experience_level: str = "Any"
    # Which platforms to search — any PLATFORM_NAME registered in the registry.
    # Replaces the old use_linkedin / use_dice booleans.
    enabled_platforms: list[str] = field(default_factory=lambda: list(DEFAULT_PLATFORMS))
    # Per-platform credentials: {"linkedin": {"email": "...", "password": "..."}, ...}
    # When empty the bot falls back to environment variables.
    platform_credentials: dict[str, dict[str, str]] = field(default_factory=dict)
    resume_data: dict[str, Any] = field(default_factory=dict)
    # Natural-language search intent (free text entered by the user)
    search_intent: str = ""
    # Cover letter fields
    cover_letter_text: str = ""
    cover_letter_enabled: bool = False
    # Structured answers for job-application screening questions.
    # Persisted via the Settings page and consumed by site-specific bots.
    application_profile: dict[str, Any] = field(default_factory=dict)
    # When enabled, save the LLM Easy Apply plan and pause before acting.
    # Intended for headed Playwright debugging / review sessions.
    review_llm_plan: bool = False

    # ── Backward-compat properties (used by older callers) ───────────────────
    @property
    def use_linkedin(self) -> bool:
        return "linkedin" in self.enabled_platforms

    @property
    def use_dice(self) -> bool:
        return "dice" in self.enabled_platforms


@dataclass
class JobResult:
    """A single job posting found during a search."""

    title: str
    company: str
    location: str
    url: str
    platform: str
    description: str = ""                              # full job description text
    applied: bool = False
    cover_letter_submitted: bool = False
    error: str = ""
    # Learning Phase fields
    review_status: str = REVIEW_PENDING                # pending | approved | rejected
    match_score: int = 0                               # 0-100 AI relevance score
    match_reasoning: str = ""                          # plain-english explanation


def _run_on_platform(
    platform: str,
    config: JobSearchConfig,
    mode: str,          # "discover" | "search"
) -> list[JobResult]:
    """Instantiate the registered bot for *platform* and run discover or search."""
    from app.automation.registry import get_bot_class

    bot_class = get_bot_class(platform)
    if bot_class is None:
        logger.warning("No bot registered for platform '%s' — skipping.", platform)
        return []

    credentials = config.platform_credentials.get(platform)
    with bot_class(credentials=credentials) as bot:
        bot.login()
        if mode == "discover":
            return bot.discover_jobs(config)
        return bot.search_jobs(config)


def discover_jobs(config: JobSearchConfig) -> list[JobResult]:
    """Scrape job listings from all enabled platforms WITHOUT applying.

    Returns a list of JobResult objects populated with title, company,
    location, URL, and description.  No application is submitted.
    Results should be surfaced on the Job Review page for human approval.
    """
    logger.info(
        "Starting discovery — title=%r, location=%r, platforms=%s",
        config.job_title,
        config.location,
        config.enabled_platforms,
    )
    results: list[JobResult] = []
    for platform in config.enabled_platforms:
        logger.info("[%s] Discovering jobs…", platform)
        try:
            jobs = _run_on_platform(platform, config, mode="discover")
            results.extend(jobs)
            logger.info("[%s] Discovery complete — %d job(s) found", platform, len(jobs))
        except Exception as exc:
            logger.error("[%s] Discovery failed: %s", platform, exc, exc_info=True)
    logger.info("Discovery finished — %d total job(s) across all platforms", len(results))
    return results


def apply_approved_jobs(
    results: list[JobResult], config: JobSearchConfig
) -> list[JobResult]:
    """Apply to jobs that have been marked as 'approved' in the review step.

    Mutates each approved JobResult in place, setting applied=True on success.
    Returns the full updated list.
    """
    from app.automation.registry import get_bot_class
    approved = [r for r in results if r.review_status == REVIEW_APPROVED]
    logger.info("Applying to %d approved job(s).", len(approved))

    applied_count = 0
    for idx, job in enumerate(approved, 1):
        platform = job.platform.lower()
        logger.info(
            "[%d/%d] Applying — %r at %r (%s)",
            idx, len(approved), job.title, job.company, platform,
        )
        bot_class = get_bot_class(platform)
        if bot_class is None:
            logger.warning(
                "No bot registered for platform '%s' — skipping apply.", platform
            )
            job.error = f"No bot registered for platform '{platform}'"
            continue

        credentials = config.platform_credentials.get(platform)
        try:
            with bot_class(credentials=credentials) as bot:
                bot.login()
                applied, cl = bot.apply_to_url(job.url, config)
                job.applied = applied
                job.cover_letter_submitted = cl
                if applied:
                    applied_count += 1
                    logger.info(
                        "  ✓ Applied successfully%s",
                        " (cover letter attached)" if cl else "",
                    )
                else:
                    logger.warning("  ✗ Application not confirmed for %r", job.title)
        except Exception as exc:
            logger.error(
                "Failed to apply to %r @ %r: %s", job.title, job.company, exc,
                exc_info=True,
            )
            job.error = str(exc)

    logger.info(
        "Apply run complete — %d/%d application(s) submitted",
        applied_count, len(approved),
    )
    return results


def run_job_search(config: JobSearchConfig) -> list[JobResult]:
    """One-shot: discover then immediately apply to all found jobs.

    Used by the scheduler in auto-approve mode.  For human-in-the-loop
    workflows use discover_jobs() + apply_approved_jobs() instead.
    """
    results: list[JobResult] = []
    for platform in config.enabled_platforms:
        try:
            jobs = _run_on_platform(platform, config, mode="search")
            results.extend(jobs)
            logger.info("%s search: found %d jobs", platform, len(jobs))
        except Exception as exc:
            logger.error("%s search failed: %s", platform, exc)
    return results
