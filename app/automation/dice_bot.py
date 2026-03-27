"""
app/automation/dice_bot.py — Dice.com job search & application automation.

Phase 1 scope:
  - Log in with email/password
  - Search jobs by title + location
  - Collect job listings
  - Attempt one-click Apply where available

Phase 2 will expand to full resume upload and multi-step application forms.
"""

import logging
import time

from app.automation.base_bot import BaseBot
from app.config import settings
from app.core.job_searcher import JobResult, JobSearchConfig

logger = logging.getLogger(__name__)

_DICE_BASE = "https://www.dice.com"


class DiceBot(BaseBot):
    """Playwright bot for Dice.com job applications."""

    def login(self) -> None:
        """Log in to Dice using credentials from configuration."""
        email = settings.dice_email
        password = settings.dice_password

        if not email or not password:
            raise ValueError(
                "Dice credentials not configured. "
                "Set DICE_EMAIL and DICE_PASSWORD in your .env file."
            )

        assert self.page
        logger.info("Logging in to Dice as %s", email)
        self.page.goto(f"{_DICE_BASE}/dashboard/login", wait_until="domcontentloaded")

        self._safe_fill('#email', email)
        self._safe_click('button[type="submit"]')  # Dice uses a two-step login
        time.sleep(1)
        self._safe_fill('#password', password)
        self._safe_click('button[type="submit"]')

        # Wait for redirect to jobs or dashboard
        self.page.wait_for_url("**/dashboard/**", timeout=15_000)
        logger.info("Dice login successful.")

    def search_jobs(self, config: JobSearchConfig) -> list[JobResult]:
        """Search Dice for jobs matching config."""
        assert self.page
        results: list[JobResult] = []

        query = config.job_title.replace(" ", "+")
        location = (config.location or "Remote").replace(" ", "+")
        url = f"{_DICE_BASE}/jobs?q={query}&location={location}&radius=30&radiusUnit=mi&page=1&pageSize=20&filters.postedDate=ONE_DAY"

        logger.info("Dice search URL: %s", url)
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(2)

        job_cards = self.page.query_selector_all("dhi-search-cards-widget dhi-job-card")
        logger.info("Dice: found %d job cards", len(job_cards))

        for card in job_cards[:20]:
            result = self._process_card(card, config)
            if result:
                results.append(result)

        return results

    def _process_card(self, card: object, config: JobSearchConfig) -> JobResult | None:
        """Extract job details from a Dice card and attempt to apply."""
        assert self.page
        try:
            title_el = card.query_selector("a.card-title-link")  # type: ignore[attr-defined]
            company_el = card.query_selector(".card-company")  # type: ignore[attr-defined]

            title = title_el.inner_text().strip() if title_el else "Unknown"
            company = company_el.inner_text().strip() if company_el else "Unknown"
            href = title_el.get_attribute("href") if title_el else ""
            url = f"{_DICE_BASE}{href}" if href and href.startswith("/") else href or self.page.url

            logger.info("Processing: %s @ %s", title, company)

            result = JobResult(
                title=title,
                company=company,
                location=config.location,
                url=url,
                platform="Dice",
            )

            # Navigate to the job detail page to attempt apply
            if url:
                self.page.goto(url, wait_until="domcontentloaded")
                time.sleep(1)
                applied = self._apply_to_job()
                result.applied = applied

            return result

        except Exception as exc:
            logger.warning("Error processing Dice job card: %s", exc)
            return None

    def _apply_to_job(self) -> bool:
        """Attempt to click the Apply button on a Dice job detail page.

        Returns True if the application was submitted, False otherwise.
        """
        assert self.page
        try:
            apply_btn = self.page.query_selector('apply-button-wc button')
            if not apply_btn:
                logger.info("No apply button found on this Dice listing.")
                return False

            apply_btn.click()
            time.sleep(2)

            # If a new tab opened (third-party site), close it and count as skipped
            if len(self.page.context.pages) > 1:
                new_page = self.page.context.pages[-1]
                new_page.close()
                logger.info("Dice: external application link — skipping in Phase 1.")
                return False

            # Check for confirmation message
            confirmation = self.page.query_selector(".application-success")
            if confirmation:
                logger.info("Dice: application submitted successfully.")
                return True

            return False

        except Exception as exc:
            logger.warning("Dice apply failed: %s", exc)
            return False
