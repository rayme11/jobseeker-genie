"""
app/core/scheduler.py — Background polling scheduler.

Uses APScheduler to periodically trigger job searches without blocking
the Streamlit UI thread.  A single global scheduler instance is kept alive
for the duration of the Streamlit session.
"""

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from apscheduler.schedulers.background import BackgroundScheduler

if TYPE_CHECKING:
    from app.core.job_searcher import JobSearchConfig

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def start_scheduler(config: "JobSearchConfig", interval_minutes: int = 60) -> None:
    """Start (or restart) the background scheduler.

    Args:
        config: Job search configuration to use for each run.
        interval_minutes: How often to trigger a new search.
    """
    global _scheduler

    stop_scheduler()  # ensure clean state

    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        func=_run_search_job,
        trigger="interval",
        minutes=interval_minutes,
        args=[config],
        id="job_search",
        next_run_time=datetime.now(),  # run immediately on start
        max_instances=1,  # prevent overlapping runs
    )
    _scheduler.start()

    logger.info(
        "Scheduler started — polling every %d minute(s), next run at %s",
        interval_minutes,
        datetime.now() + timedelta(minutes=interval_minutes),
    )


def stop_scheduler() -> None:
    """Gracefully stop the background scheduler if it is running."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped.")
    _scheduler = None


def is_running() -> bool:
    """Return True if the scheduler is currently active."""
    return _scheduler is not None and _scheduler.running


def _run_search_job(config: "JobSearchConfig") -> None:
    """Internal callback executed by APScheduler on each interval tick."""
    from app.core.job_searcher import run_job_search

    logger.info("Scheduler tick — starting job search.")
    try:
        results = run_job_search(config)
        applied = sum(1 for r in results if r.applied)
        errors = sum(1 for r in results if r.error)
        logger.info(
            "Search complete: %d found, %d applied, %d errors",
            len(results),
            applied,
            errors,
        )
    except Exception as exc:
        logger.exception("Unhandled error during scheduled job search: %s", exc)
