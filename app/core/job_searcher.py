"""
app/core/job_searcher.py — Orchestrates job searches across all configured platforms.

Each platform bot is imported lazily so missing Playwright installs won't crash
the whole app at startup.
"""

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class JobSearchConfig:
    """Holds all parameters for a job search run."""

    job_title: str
    location: str = ""
    keywords: list[str] = field(default_factory=list)
    experience_level: str = "Any"
    use_linkedin: bool = True
    use_dice: bool = True
    resume_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class JobResult:
    """A single job posting found during a search."""

    title: str
    company: str
    location: str
    url: str
    platform: str
    applied: bool = False
    error: str = ""


def run_job_search(config: JobSearchConfig) -> list[JobResult]:
    """Run a full job search cycle across all enabled platforms.

    Args:
        config: Search parameters.

    Returns:
        List of JobResult objects discovered and acted upon.
    """
    results: list[JobResult] = []

    if config.use_linkedin:
        try:
            from app.automation.linkedin_bot import LinkedInBot

            with LinkedInBot() as bot:
                bot.login()
                jobs = bot.search_jobs(config)
                results.extend(jobs)
                logger.info("LinkedIn: found %d jobs", len(jobs))
        except Exception as exc:
            logger.error("LinkedIn search failed: %s", exc)

    if config.use_dice:
        try:
            from app.automation.dice_bot import DiceBot

            with DiceBot() as bot:
                bot.login()
                jobs = bot.search_jobs(config)
                results.extend(jobs)
                logger.info("Dice: found %d jobs", len(jobs))
        except Exception as exc:
            logger.error("Dice search failed: %s", exc)

    return results
