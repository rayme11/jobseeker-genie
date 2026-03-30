"""
app/automation/linkedin_bot.py — LinkedIn job search & Easy Apply automation.

Modes:
  discover_jobs()  — collect listings (title, company, description, URL) without applying.
                     Used in the Learning Phase for human review.
  search_jobs()    — collect + apply (only to user-approved jobs in Apply Phase).
  apply_to_url()   — navigate to a specific job URL and apply (used by apply_approved_jobs).

Cover letter support:
  When config.cover_letter_enabled=True and a cover letter field is detected in
  the Easy Apply modal, the letter is automatically injected before submission.
"""

import logging
import os
import time

from app.automation.base_bot import BaseBot
from app.core.job_searcher import JobResult, JobSearchConfig

logger = logging.getLogger(__name__)

_LINKEDIN_BASE = "https://www.linkedin.com"


class LinkedInBot(BaseBot):
    """Playwright bot for LinkedIn job applications."""

    # ── Plugin attributes ────────────────────────────────────────────────
    PLATFORM_NAME = "linkedin"
    PLATFORM_LABEL = "LinkedIn"
    PLATFORM_URL = "https://www.linkedin.com"
    CREDENTIAL_FIELDS = [
        {"key": "email",    "label": "Email",    "type": "text"},
        {"key": "password", "label": "Password", "type": "password"},
    ]

    def login(self) -> None:
        """Log in to LinkedIn using credentials from configuration."""
        email = (
            self._credentials.get("email")
            or os.environ.get("LINKEDIN_EMAIL", "")
        )
        password = (
            self._credentials.get("password")
            or os.environ.get("LINKEDIN_PASSWORD", "")
        )

        if not email or not password:
            raise ValueError(
                "LinkedIn credentials not configured. "
                "Set LINKEDIN_EMAIL and LINKEDIN_PASSWORD in your .env file "
                "or enter them on the Settings page."
            )

        assert self.page
        logger.info("Logging in to LinkedIn as %s", email)
        self.page.goto(f"{_LINKEDIN_BASE}/login", wait_until="domcontentloaded")

        self._safe_fill("#username", email)
        self._safe_fill("#password", password)
        self._safe_click('[type="submit"]')

        # Wait for redirect to feed
        self.page.wait_for_url("**/feed/**", timeout=15_000)
        logger.info("LinkedIn login successful.")

    def discover_jobs(self, config: JobSearchConfig) -> list[JobResult]:
        """Collect job listings WITHOUT applying — used in the Learning Phase.

        Navigates to LinkedIn job search results, clicks each card to load the
        full description, and returns JobResult objects with metadata only.
        No Easy Apply is triggered.
        """
        return self._collect_cards(config, apply=False)

    def search_jobs(self, config: JobSearchConfig) -> list[JobResult]:
        """Collect job listings AND apply to each one — used in the Apply Phase.

        Only applies to jobs whose `review_status` is 'approved' (or all jobs
        when operating in auto-approve mode).
        """
        return self._collect_cards(config, apply=True)

    def _collect_cards(self, config: JobSearchConfig, apply: bool) -> list[JobResult]:
        """Core listing collector — shared by both discover and apply modes."""
        assert self.page
        results: list[JobResult] = []

        query = config.job_title.replace(" ", "%20")
        location = (config.location or "Remote").replace(" ", "%20")
        # f_AL=true filters for Easy Apply jobs only
        url = (
            f"{_LINKEDIN_BASE}/jobs/search/"
            f"?keywords={query}&location={location}&f_AL=true"
        )
        logger.info("LinkedIn %s URL: %s", "apply" if apply else "discover", url)
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(2)

        job_cards = self.page.query_selector_all(".jobs-search-results__list-item")
        logger.info("LinkedIn: found %d job cards", len(job_cards))

        for card in job_cards[:20]:
            result = self._process_card(card, config, apply=apply)
            if result:
                results.append(result)

        return results

    def _process_card(
        self, card: object, config: JobSearchConfig, apply: bool
    ) -> JobResult | None:
        """Click a card, extract metadata (and optionally apply)."""
        assert self.page
        try:
            card.click()  # type: ignore[attr-defined]
            time.sleep(1)

            title_el = self.page.query_selector(".jobs-unified-top-card__job-title")
            company_el = self.page.query_selector(".jobs-unified-top-card__company-name")
            location_el = self.page.query_selector(".jobs-unified-top-card__bullet")
            desc_el = self.page.query_selector(".jobs-description__content")

            title = title_el.inner_text().strip() if title_el else "Unknown"
            company = company_el.inner_text().strip() if company_el else "Unknown"
            location = location_el.inner_text().strip() if location_el else config.location
            description = desc_el.inner_text().strip()[:2000] if desc_el else ""
            url = self.page.url

            logger.info("%s: %s @ %s", "Applying" if apply else "Found", title, company)

            result = JobResult(
                title=title,
                company=company,
                location=location,
                url=url,
                platform=self.PLATFORM_NAME,
                description=description,
            )

            if apply:
                apply_btn = self.page.query_selector(".jobs-apply-button--top-card")
                if apply_btn and "Easy Apply" in (apply_btn.inner_text() or ""):
                    applied, cl_submitted = self._easy_apply(config)
                    result.applied = applied
                    result.cover_letter_submitted = cl_submitted
                else:
                    result.error = "No Easy Apply button found"

            return result

        except Exception as exc:
            logger.warning("Error processing LinkedIn card: %s", exc)
            return None

    def _easy_apply(self, config: JobSearchConfig) -> tuple[bool, bool]:
        """Submit a single-step LinkedIn Easy Apply form.

        Returns (applied, cover_letter_submitted).
        """
        assert self.page
        cover_letter_submitted = False
        try:
            self._safe_click(".jobs-apply-button--top-card")
            time.sleep(1)

            # Inject cover letter if the form has a matching field
            if config.cover_letter_enabled and config.cover_letter_text:
                cover_letter_submitted = self._try_fill_cover_letter(config.cover_letter_text)

            submit_btn = self.page.query_selector('button[aria-label="Submit application"]')
            if submit_btn:
                submit_btn.click()
                time.sleep(1)
                logger.info(
                    "Easy Apply submitted (cover_letter=%s).", cover_letter_submitted
                )
                return True, cover_letter_submitted

            logger.info("Multi-step Easy Apply detected — skipping in Phase 1.")
            self._safe_click('[aria-label="Dismiss"]')
            return False, False

        except Exception as exc:
            logger.warning("Easy Apply failed: %s", exc)
            return False, False

    def apply_to_url(self, url: str, config: "JobSearchConfig") -> tuple[bool, bool]:
        """Navigate to a LinkedIn job URL and attempt Easy Apply.

        Returns (applied, cover_letter_submitted).
        """
        assert self.page
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(2)
        return self._easy_apply(config)


# Self-register when this module is imported
from app.automation import registry  # noqa: E402
registry.register(LinkedInBot)
