"""
app/automation/linkedin_bot.py — LinkedIn job search & Easy Apply automation.

Phase 1 scope:
  - Log in with email/password
  - Search jobs by title + location
  - Collect job listings (title, company, URL)
  - Attempt Easy Apply where available (basic form only)

Phase 2 will add multi-step form handling, cover letters, and resume uploads.
"""

import logging
import time

from app.automation.base_bot import BaseBot
from app.config import settings
from app.core.job_searcher import JobResult, JobSearchConfig

logger = logging.getLogger(__name__)

_LINKEDIN_BASE = "https://www.linkedin.com"


class LinkedInBot(BaseBot):
    """Playwright bot for LinkedIn job applications."""

    def login(self) -> None:
        """Log in to LinkedIn using credentials from configuration."""
        email = settings.linkedin_email
        password = settings.linkedin_password

        if not email or not password:
            raise ValueError(
                "LinkedIn credentials not configured. "
                "Set LINKEDIN_EMAIL and LINKEDIN_PASSWORD in your .env file."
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

    def search_jobs(self, config: JobSearchConfig) -> list[JobResult]:
        """Search LinkedIn for jobs matching config and attempt Easy Apply."""
        assert self.page
        results: list[JobResult] = []

        query = config.job_title.replace(" ", "%20")
        location = (config.location or "Remote").replace(" ", "%20")
        # f_AL=true filters for Easy Apply jobs only
        url = (
            f"{_LINKEDIN_BASE}/jobs/search/"
            f"?keywords={query}&location={location}&f_AL=true"
        )
        logger.info("LinkedIn search URL: %s", url)
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(2)  # brief pause for dynamic content

        # Collect job cards from the sidebar list
        job_cards = self.page.query_selector_all(".jobs-search-results__list-item")
        logger.info("LinkedIn: found %d job cards", len(job_cards))

        for card in job_cards[:20]:  # cap at 20 per cycle in Phase 1
            result = self._process_card(card, config)
            if result:
                results.append(result)

        return results

    def _process_card(self, card: object, config: JobSearchConfig) -> JobResult | None:
        """Click a job card, extract details, and attempt Easy Apply."""
        assert self.page
        try:
            # Click the card to load the detail pane
            card.click()  # type: ignore[attr-defined]
            time.sleep(1)

            title_el = self.page.query_selector(".jobs-unified-top-card__job-title")
            company_el = self.page.query_selector(".jobs-unified-top-card__company-name")
            title = title_el.inner_text().strip() if title_el else "Unknown"
            company = company_el.inner_text().strip() if company_el else "Unknown"
            url = self.page.url

            logger.info("Processing: %s @ %s", title, company)

            result = JobResult(
                title=title,
                company=company,
                location=config.location,
                url=url,
                platform="LinkedIn",
            )

            # Attempt Easy Apply
            apply_btn = self.page.query_selector(".jobs-apply-button--top-card")
            if apply_btn and "Easy Apply" in (apply_btn.inner_text() or ""):
                applied = self._easy_apply()
                result.applied = applied
            else:
                result.error = "No Easy Apply button found"

            return result

        except Exception as exc:
            logger.warning("Error processing LinkedIn job card: %s", exc)
            return None

    def _easy_apply(self) -> bool:
        """Complete a basic single-step Easy Apply form.

        Returns True if application was submitted, False otherwise.
        Phase 1: handles single-page forms only.
        """
        assert self.page
        try:
            # Click the Easy Apply button to open the modal
            self._safe_click(".jobs-apply-button--top-card")
            time.sleep(1)

            # Submit the form if no additional questions are required
            submit_btn = self.page.query_selector('button[aria-label="Submit application"]')
            if submit_btn:
                submit_btn.click()
                time.sleep(1)
                logger.info("Easy Apply submitted successfully.")
                return True

            # If there are additional steps, skip for now (Phase 2 will handle these)
            logger.info("Multi-step Easy Apply detected — skipping in Phase 1.")
            # Close the modal
            self._safe_click('[aria-label="Dismiss"]')
            return False

        except Exception as exc:
            logger.warning("Easy Apply failed: %s", exc)
            return False
