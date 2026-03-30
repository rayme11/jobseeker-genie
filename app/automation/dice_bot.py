"""
app/automation/dice_bot.py — Dice.com job search & application automation.

Modes:
  discover_jobs()  — collect listings without applying (Learning Phase).
  search_jobs()    — collect + apply to approved listings (Apply Phase).
  apply_to_url()   — navigate to a specific job URL and apply.

Cover letter support:
  When config.cover_letter_enabled=True, the letter is injected into any
  cover letter field detected on the application page before submission.
"""

import logging
import time

from app.automation.base_bot import BaseBot
from app.config import settings as _settings
from app.core.job_searcher import JobResult, JobSearchConfig

logger = logging.getLogger(__name__)

_DICE_BASE = "https://www.dice.com"


class DiceBot(BaseBot):
    """Playwright bot for Dice.com job applications."""

    # ── Plugin attributes ────────────────────────────────────────────────
    PLATFORM_NAME = "dice"
    PLATFORM_LABEL = "Dice"
    PLATFORM_URL = "https://www.dice.com"
    CREDENTIAL_FIELDS = [
        {"key": "email",    "label": "Email",    "type": "text"},
        {"key": "password", "label": "Password", "type": "password"},
    ]

    def login(self) -> None:
        """Log in to Dice using credentials from configuration."""
        email = (
            self._credentials.get("email")
            or _settings.dice_email
        )
        password = (
            self._credentials.get("password")
            or _settings.dice_password
        )

        if not email or not password:
            raise ValueError(
                "Dice credentials not configured. "
                "Set DICE_EMAIL and DICE_PASSWORD in your .env file "
                "or enter them on the Settings page."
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

    def discover_jobs(self, config: JobSearchConfig) -> list[JobResult]:
        """Collect Dice job listings WITHOUT applying — used in the Learning Phase."""
        return self._collect_cards(config, apply=False)

    def search_jobs(self, config: JobSearchConfig) -> list[JobResult]:
        """Collect Dice job listings AND apply to approved ones (Apply Phase)."""
        return self._collect_cards(config, apply=True)

    def _collect_cards(self, config: JobSearchConfig, apply: bool) -> list[JobResult]:
        assert self.page
        results: list[JobResult] = []

        query = config.job_title.replace(" ", "+")
        location = (config.location or "Remote").replace(" ", "+")
        url = (
            f"{_DICE_BASE}/jobs?q={query}&location={location}"
            "&radius=30&radiusUnit=mi&page=1&pageSize=20&filters.postedDate=ONE_DAY"
        )

        logger.info("Dice %s URL: %s", "apply" if apply else "discover", url)
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(2)

        job_cards = self.page.query_selector_all("dhi-search-cards-widget dhi-job-card")
        logger.info("Dice: found %d job cards", len(job_cards))

        for card in job_cards[:20]:
            result = self._process_card(card, config, apply=apply)
            if result:
                results.append(result)

        return results

    def _process_card(
        self, card: object, config: JobSearchConfig, apply: bool
    ) -> JobResult | None:
        assert self.page
        try:
            title_el = card.query_selector("a.card-title-link")  # type: ignore[attr-defined]
            company_el = card.query_selector(".card-company")  # type: ignore[attr-defined]
            location_el = card.query_selector(".card-location")  # type: ignore[attr-defined]

            title = title_el.inner_text().strip() if title_el else "Unknown"
            company = company_el.inner_text().strip() if company_el else "Unknown"
            location = location_el.inner_text().strip() if location_el else config.location
            href = title_el.get_attribute("href") if title_el else ""
            url = f"{_DICE_BASE}{href}" if href and href.startswith("/") else href or self.page.url

            logger.info("%s: %s @ %s", "Applying" if apply else "Found", title, company)

            result = JobResult(
                title=title,
                company=company,
                location=location,
                url=url,
                platform=self.PLATFORM_NAME,
            )

            if apply and url:
                self.page.goto(url, wait_until="domcontentloaded")
                time.sleep(1)
                # Scrape description for the result record
                desc_el = self.page.query_selector(".job-description")
                if desc_el:
                    result.description = desc_el.inner_text().strip()[:2000]
                applied, cl_submitted = self._apply_to_job(config)
                result.applied = applied
                result.cover_letter_submitted = cl_submitted
            elif not apply and url:
                # Discover mode: navigate to detail for description only
                self.page.goto(url, wait_until="domcontentloaded")
                time.sleep(1)
                desc_el = self.page.query_selector(".job-description")
                if desc_el:
                    result.description = desc_el.inner_text().strip()[:2000]
                # Navigate back to the search results
                self.page.go_back()
                time.sleep(1)

            return result

        except Exception as exc:
            logger.warning("Error processing Dice card: %s", exc)
            return None

    def _apply_to_job(self, config: JobSearchConfig) -> tuple[bool, bool]:
        """Click Apply on a Dice job detail page.

        Returns (applied, cover_letter_submitted).
        """
        assert self.page
        cover_letter_submitted = False
        try:
            apply_btn = self.page.query_selector("apply-button-wc button")
            if not apply_btn:
                logger.info("No apply button found on this Dice listing.")
                return False, False

            apply_btn.click()
            time.sleep(2)

            # External application opened in new tab — skip in Phase 1
            if len(self.page.context.pages) > 1:
                new_page = self.page.context.pages[-1]
                new_page.close()
                logger.info("Dice: external link — skipping in Phase 1.")
                return False, False

            # Inject cover letter if field is present
            if config.cover_letter_enabled and config.cover_letter_text:
                cover_letter_submitted = self._try_fill_cover_letter(config.cover_letter_text)

            confirmation = self.page.query_selector(".application-success")
            if confirmation:
                logger.info(
                    "Dice: submitted (cover_letter=%s).", cover_letter_submitted
                )
                return True, cover_letter_submitted

            return False, False

        except Exception as exc:
            logger.warning("Dice apply failed: %s", exc)
            return False, False

    def apply_to_url(self, url: str, config: "JobSearchConfig") -> tuple[bool, bool]:
        """Navigate to a Dice job URL and attempt to apply.

        Returns (applied, cover_letter_submitted).
        """
        assert self.page
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(2)
        return self._apply_to_job(config)


# Self-register when this module is imported
from app.automation import registry  # noqa: E402
registry.register(DiceBot)
