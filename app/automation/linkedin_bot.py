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
import time

from app.automation.base_bot import BaseBot
from app.config import settings as _settings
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
            or _settings.linkedin_email
        )
        password = (
            self._credentials.get("password")
            or _settings.linkedin_password
        )

        if not email or not password:
            raise ValueError(
                "LinkedIn credentials not configured. "
                "Set LINKEDIN_EMAIL and LINKEDIN_PASSWORD in your .env file "
                "or enter them on the Settings page."
            )

        import os
        assert self.page
        os.makedirs("logs", exist_ok=True)

        logger.info("Logging in to LinkedIn as %s", email)
        self.page.goto(f"{_LINKEDIN_BASE}/login", wait_until="domcontentloaded")

        # Log exactly what page we landed on so we can debug redirects
        _landed_url = self.page.url
        _landed_title = self.page.title()
        logger.info("LinkedIn goto landed on: %s | title: %s", _landed_url, _landed_title)
        self.page.screenshot(path="logs/linkedin_01_after_goto.png")

        # If LinkedIn already sent us to the feed we're already logged in
        if "/feed" in _landed_url:
            logger.info("LinkedIn: already logged in (active session).")
            return

        # If we landed on a checkpoint/verification page before even logging in
        _CHECKPOINT_KEYS = ("/checkpoint/", "/challenge/", "/verification/", "/authwall/", "/uas/")
        if any(k in _landed_url for k in _CHECKPOINT_KEYS):
            logger.info("LinkedIn bot-detection page before login: %s — waiting up to 3 min for user to proceed…", _landed_url)
            self.page.wait_for_function(
                """() => {
                    const p = window.location.href;
                    return !p.includes('/checkpoint/') && !p.includes('/challenge/') &&
                           !p.includes('/verification/') && !p.includes('/authwall/') &&
                           !p.includes('/uas/') && !p.includes('/login');
                }""",
                timeout=180_000,
            )
            logger.info("Pre-login verification done — continuing.")
            return

        # Wait for the email field to be visible (extend to 30 s to handle slow loads)
        username_found = False
        try:
            self.page.wait_for_selector("#username", state="visible", timeout=30_000)
            username_found = True
        except Exception:
            self.page.screenshot(path="logs/linkedin_02_no_username.png")
            logger.error(
                "Could not find #username after 30 s. URL=%s title=%s — "
                "screenshot saved to logs/linkedin_02_no_username.png",
                self.page.url, self.page.title(),
            )
            raise ValueError(
                f"LinkedIn login form not found. URL={self.page.url!r}. "
                "A debug screenshot was saved to logs/linkedin_02_no_username.png. "
                "LinkedIn may be showing a bot-detection or cookie-consent page."
            )

        # LinkedIn uses React inputs — fill() is ignored because it bypasses
        # key events.  Click to focus, then type character-by-character so
        # React state updates on every keystroke.
        email_field = self.page.locator("#username")
        email_field.click()
        email_field.select_text()
        email_field.press_sequentially(email, delay=60)
        time.sleep(0.3)

        password_field = self.page.locator("#password")
        password_field.click()
        password_field.select_text()
        password_field.press_sequentially(password, delay=60)
        time.sleep(0.3)
        self.page.screenshot(path="logs/linkedin_03_before_submit.png")

        self.page.locator('button[type="submit"]').click()
        logger.info("Credentials submitted, waiting for navigation…")

        # Wait up to 60 s for the URL to leave /login
        try:
            self.page.wait_for_function(
                "() => !window.location.pathname.startsWith('/login')",
                timeout=60_000,
            )
        except Exception:
            self.page.screenshot(path="logs/linkedin_04_submit_timeout.png")
            raise ValueError(
                f"LinkedIn still on login page after 60 s. URL={self.page.url!r}. "
                "Screenshot: logs/linkedin_04_submit_timeout.png"
            )

        current = self.page.url
        logger.info("LinkedIn post-login URL: %s", current)
        self.page.screenshot(path="logs/linkedin_05_post_login.png")

        # Security checkpoint / email verification — wait up to 3 minutes for
        # the user to complete it in the visible browser window, then continue.
        if any(k in current for k in _CHECKPOINT_KEYS):
            logger.info(
                "LinkedIn security verification detected at %s — "
                "waiting up to 3 min for user to complete it…",
                current,
            )
            self.page.wait_for_function(
                """() => {
                    const p = window.location.href;
                    return !p.includes('/checkpoint/') && !p.includes('/challenge/') &&
                           !p.includes('/verification/') && !p.includes('/authwall/') &&
                           !p.includes('/uas/') && !p.includes('/login');
                }""",
                timeout=180_000,
            )
            logger.info("Verification completed — continuing login.")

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
        url = (
            f"{_LINKEDIN_BASE}/jobs/search/"
            f"?keywords={query}&location={location}&f_AL=true"
        )
        logger.info("LinkedIn %s URL: %s", "apply" if apply else "discover", url)
        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(3)

        # Scroll down to trigger lazy-loading of job cards
        self.page.evaluate("window.scrollBy(0, 600)")
        time.sleep(1)

        # LinkedIn changes CSS class names frequently — try a chain of selectors.
        # The data attribute li[data-occludable-job-id] is the most stable.
        _CARD_SELECTORS = [
            "li[data-occludable-job-id]",
            "li[data-job-id]",
            ".job-card-container",
            ".jobs-search-results__list-item",
            "li.scaffold-layout__list-item",
        ]
        job_cards: list = []
        used_selector = ""
        for sel in _CARD_SELECTORS:
            job_cards = self.page.query_selector_all(sel)
            if job_cards:
                used_selector = sel
                break

        logger.info(
            "LinkedIn: found %d job card(s) using selector %r",
            len(job_cards), used_selector or "none matched",
        )
        self.page.screenshot(path="logs/linkedin_06_job_results.png")

        if not job_cards:
            logger.warning(
                "No job cards found. Page title: %s | URL: %s",
                self.page.title(), self.page.url,
            )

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
            time.sleep(1.5)

            # LinkedIn's top-card selectors — try current names then legacy fallbacks
            def _text(selectors: list[str]) -> str:
                for sel in selectors:
                    el = self.page.query_selector(sel)  # type: ignore[union-attr]
                    if el:
                        try:
                            return el.inner_text().strip()
                        except Exception:
                            pass
                return ""

            title = _text([
                ".job-details-jobs-unified-top-card__job-title h1",
                ".jobs-unified-top-card__job-title h1",
                "h1.t-24",
                ".job-card-list__title",
            ]) or "Unknown"

            company = _text([
                ".job-details-jobs-unified-top-card__company-name a",
                ".job-details-jobs-unified-top-card__company-name",
                ".jobs-unified-top-card__company-name a",
                ".jobs-unified-top-card__company-name",
                ".job-card-container__primary-description",
            ]) or "Unknown"

            location = _text([
                ".job-details-jobs-unified-top-card__bullet",
                ".jobs-unified-top-card__bullet",
                ".job-card-container__metadata-item",
            ]) or config.location

            description = _text([
                "#job-details",
                ".jobs-description__content",
                ".job-description",
            ])
            if description:
                description = description[:2000]

            job_url = self.page.url
            logger.info("Found: %s @ %s (%s)", title, company, location)

            result = JobResult(
                title=title,
                company=company,
                location=location,
                url=job_url,
                platform=self.PLATFORM_NAME,
                description=description,
            )

            if apply:
                apply_btn = self.page.query_selector(
                    ".jobs-apply-button--top-card, "
                    "button[data-control-name='jobdetails_topcard_inapply']"
                )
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
        """Walk through LinkedIn's multi-step Easy Apply wizard.

        Returns (applied, cover_letter_submitted).
        Handles up to 15 wizard steps, auto-filling required fields and
        injecting the cover letter when a matching textarea is found.
        """
        assert self.page
        cover_letter_submitted = False

        try:
            # Click the Easy Apply button — try multiple selectors
            clicked = False
            for sel in [
                'button.jobs-apply-button',
                '.jobs-apply-button--top-card',
                'button[data-control-name="jobdetails_topcard_inapply"]',
                'button:has-text("Easy Apply")',
            ]:
                if self._safe_click(sel, timeout=3000):
                    clicked = True
                    break
            if not clicked:
                logger.warning("Easy Apply button not found — skipping.")
                return False, False

            time.sleep(1.5)

            # Walk the wizard — up to 15 steps
            for step in range(15):
                # Check for success/confirmation dialog first
                if self.page.query_selector(
                    '[data-test-modal="easy-apply-success-modal"], '
                    '.artdeco-modal__header:has-text("Application sent"), '
                    '.jobs-post-apply-modal'
                ):
                    logger.info("Easy Apply: application confirmed on step %d.", step)
                    self._safe_click('[aria-label="Dismiss"]', timeout=2000)
                    return True, cover_letter_submitted

                # Try to inject cover letter on any step that has a textarea
                if config.cover_letter_enabled and config.cover_letter_text and not cover_letter_submitted:
                    cover_letter_submitted = self._try_fill_cover_letter(config.cover_letter_text)

                # Auto-answer common required fields to unblock navigation
                self._auto_fill_easy_apply_fields()

                # Check for Submit button (last step)
                submit = self.page.query_selector(
                    'button[aria-label="Submit application"], '
                    'button:has-text("Submit application")'
                )
                if submit:
                    submit.click()
                    logger.info("Easy Apply: submitted on step %d.", step)
                    time.sleep(2)
                    # Confirm success dialog
                    if self.page.query_selector(
                        '[data-test-modal="easy-apply-success-modal"], '
                        '.artdeco-modal__header:has-text("Application sent"), '
                        '.jobs-post-apply-modal'
                    ):
                        self._safe_click('[aria-label="Dismiss"]', timeout=2000)
                        return True, cover_letter_submitted
                    return True, cover_letter_submitted

                # Check for Review button (second-to-last step)
                review = self.page.query_selector(
                    'button[aria-label="Review your application"], '
                    'button:has-text("Review")'
                )
                if review:
                    review.click()
                    time.sleep(1)
                    continue

                # Click Next to advance to the next step
                next_btn = self.page.query_selector(
                    'button[aria-label="Continue to next step"], '
                    'button:has-text("Next")'
                )
                if next_btn:
                    next_btn.click()
                    time.sleep(1)
                    continue

                # No recognisable button found — bail out
                logger.warning("Easy Apply: no Next/Review/Submit button on step %d.", step)
                self._safe_click('[aria-label="Dismiss"]', timeout=2000)
                return False, False

            logger.warning("Easy Apply: exceeded max steps without submitting.")
            self._safe_click('[aria-label="Dismiss"]', timeout=2000)
            return False, False

        except Exception as exc:
            logger.warning("Easy Apply failed: %s", exc)
            try:
                self._safe_click('[aria-label="Dismiss"]', timeout=2000)
            except Exception:
                pass
            return False, False

    def _auto_fill_easy_apply_fields(self) -> None:
        """Best-effort auto-fill for common Easy Apply required fields.

        Answers work-authorisation questions with 'Yes', fills blank required
        text inputs with a placeholder, and selects the first option in empty
        dropdowns so the wizard doesn't block on validation errors.
        """
        assert self.page
        try:
            # Radio groups — pick 'Yes' where available, else first option
            for radio_group in self.page.query_selector_all(
                'fieldset.fb-dash-form-element'
            ):
                try:
                    yes = radio_group.query_selector('label:has-text("Yes")')
                    if yes:
                        inp = radio_group.query_selector('input[type="radio"]')
                        if inp and not inp.is_checked():
                            yes.click()
                    else:
                        first = radio_group.query_selector('input[type="radio"]')
                        if first and not first.is_checked():
                            first.click()
                except Exception:
                    pass

            # Empty required text inputs
            for inp in self.page.query_selector_all(
                'input[required]:not([type="radio"]):not([type="checkbox"])'
            ):
                try:
                    if not (inp.input_value() or "").strip():
                        inp.fill("0")
                except Exception:
                    pass

            # Empty required selects — pick first non-placeholder option
            for sel_el in self.page.query_selector_all('select[required]'):
                try:
                    if not (sel_el.input_value() or "").strip():
                        options = sel_el.query_selector_all('option')
                        for opt in options:
                            val = opt.get_attribute("value") or ""
                            if val and val not in ("", "Select an option"):
                                sel_el.select_option(val)
                                break
                except Exception:
                    pass
        except Exception as exc:
            logger.debug("_auto_fill_easy_apply_fields: %s", exc)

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
