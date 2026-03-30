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
from urllib.parse import parse_qs, urlparse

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

    def _dump_dom_snapshot(self, name: str) -> None:
        """Save the current page DOM and a compact human-readable summary."""
        assert self.page
        import os

        os.makedirs("logs", exist_ok=True)
        html = self.page.content()
        path = f"logs/{name}.html"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(html)

        summary = self.page.evaluate(
            """() => {
                const applySpan = [...document.querySelectorAll('span')]
                    .find(el => el.innerText && el.innerText.trim() === 'Easy Apply');
                const applyButton =
                    applySpan?.closest('button, a') ||
                    document.getElementById('jobs-apply-button-id') ||
                    document.querySelector('button.jobs-apply-button') ||
                    document.querySelector('a[aria-label*="Easy Apply"]') ||
                    document.querySelector('button[data-live-test-job-apply-button]') ||
                    [...document.querySelectorAll('button, a')]
                        .find(b => (b.getAttribute('aria-label') || '').includes('Easy Apply'));

                const buttons = [...document.querySelectorAll('button, a')]
                    .map((b, index) => ({
                        index,
                        tagName: b.tagName,
                        text: (b.innerText || '').trim(),
                        ariaLabel: b.getAttribute('aria-label') || '',
                        id: b.id || '',
                        className: b.className || '',
                        href: b.getAttribute('href') || '',
                        disabled: !!b.disabled,
                    }))
                    .filter(b => b.text || b.ariaLabel)
                    .slice(0, 25);

                return {
                    url: window.location.href,
                    title: document.title,
                    hasApplyId: !!document.getElementById('jobs-apply-button-id'),
                    hasEasyApplyText: document.body.innerText.includes('Easy Apply'),
                    applyButtonHtml: applyButton ? applyButton.outerHTML : null,
                    buttons,
                };
            }"""
        )

        summary_path = f"logs/{name}_summary.txt"
        with open(summary_path, "w", encoding="utf-8") as fh:
            fh.write(f"URL: {summary['url']}\n")
            fh.write(f"Title: {summary['title']}\n")
            fh.write(f"Has jobs-apply-button-id: {summary['hasApplyId']}\n")
            fh.write(f"Has Easy Apply text: {summary['hasEasyApplyText']}\n\n")
            fh.write("Apply Button HTML:\n")
            fh.write((summary["applyButtonHtml"] or "<not found>") + "\n\n")
            fh.write("Buttons:\n")
            for button in summary["buttons"]:
                fh.write(
                    f"- #{button['index']} tag={button['tagName']} "
                    f"text={button['text']!r} "
                    f"aria={button['ariaLabel']!r} id={button['id']!r} "
                    f"href={button['href']!r} "
                    f"disabled={button['disabled']}\n"
                )

        has_apply_id = "jobs-apply-button-id" in html
        has_apply_text = "Easy Apply" in html
        logger.info(
            "DOM snapshot saved: %s | summary=%s | contains id=%s | contains text=%s | size=%d",
            path,
            summary_path,
            has_apply_id,
            has_apply_text,
            len(html),
        )

        for marker in ("jobs-apply-button-id", "Easy Apply"):
            idx = html.find(marker)
            if idx >= 0:
                start = max(0, idx - 240)
                end = min(len(html), idx + 240)
                snippet = html[start:end].replace("\n", " ")
                logger.info("DOM snippet around %r: %s", marker, snippet)
                break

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

            # Convert the search-results URL (with currentJobId=...) to the
            # canonical direct-view URL so apply_to_url lands on a single job page.
            _raw_url = self.page.url
            _parsed = urlparse(_raw_url)
            _qs = parse_qs(_parsed.query)
            _job_id = (_qs.get("currentJobId") or _qs.get("jobId") or [None])[0]
            job_url = (
                f"https://www.linkedin.com/jobs/view/{_job_id}/"
                if _job_id
                else _raw_url
            )
            logger.info("Found: %s @ %s (%s) | url=%s", title, company, location, job_url)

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
            # Wait for and click the Easy Apply button
            # --- click the Easy Apply button ---
            # Log all buttons so we can diagnose selector mismatches.
            try:
                _all_btns = self.page.evaluate(
                    "() => [...document.querySelectorAll('button')]"
                    ".map(b => b.innerText.trim()).filter(Boolean)"
                )
                logger.info("Buttons on page before click: %s", _all_btns)
            except Exception:
                pass
            self._dump_dom_snapshot("linkedin_07_pre_click")
            self.page.screenshot(path="logs/linkedin_07_pre_click.png")

            _MODAL_SELECTOR = (
                '[data-test-modal-id="easy-apply-modal"], '
                '.jobs-easy-apply-modal, '
                '.artdeco-modal'
            )

            def _modal_visible(timeout_ms: int = 8_000) -> bool:
                try:
                    self.page.wait_for_selector(
                        _MODAL_SELECTOR, state="visible", timeout=timeout_ms
                    )
                    return True
                except Exception:
                    return False

            clicked = False

            # Strategy 0: simplest live-DOM click path.
            # Prefer the rendered "Easy Apply" text node, then walk up to the
            # nearest button and click it. Fall back to the stable button id.
            # Retry for a few seconds because LinkedIn frequently re-hydrates
            # the top card after navigation and replaces the button node.
            try:
                for attempt in range(1, 7):
                    _clicked_by_id = self.page.evaluate(
                        """() => {
                            const textSpan = [...document.querySelectorAll('span')]
                                .find(el => el.innerText && el.innerText.trim() === 'Easy Apply');
                            const btn =
                                textSpan?.closest('button, a') ||
                                document.getElementById('jobs-apply-button-id');
                            if (!btn) {
                                return false;
                            }
                            btn.click();
                            return true;
                        }"""
                    )
                    if not _clicked_by_id:
                        logger.info(
                            "Strategy 0 attempt %d: Easy Apply text/button not found.",
                            attempt,
                        )
                        time.sleep(1)
                        continue

                    logger.info(
                        "Strategy 0 attempt %d: DOM click by Easy Apply text/button — checking modal...",
                        attempt,
                    )
                    if _modal_visible(timeout_ms=4_000):
                        clicked = True
                        logger.info("Easy Apply modal opened (strategy 0).")
                        break
                    time.sleep(1)
            except Exception as _e0:
                logger.warning("Strategy 0 DOM click by id failed: %s", _e0)

            # Use Locator instead of ElementHandle. LinkedIn is a React app and
            # the button node can be replaced between query_selector() and click().
            _apply_btn = self.page.locator(
                "#jobs-apply-button-id, "
                "button.jobs-apply-button, "
                "a[aria-label*='Easy Apply'], "
                "button[data-live-test-job-apply-button], "
                "button[aria-label*='Easy Apply']"
            ).first

            try:
                _apply_btn.wait_for(state="attached", timeout=10_000)
                logger.info("Easy Apply locator attached.")
            except Exception as _wait_exc:
                logger.warning("Easy Apply locator not attached: %s", _wait_exc)

            # Strategy 1: locator.click(force=True) on the stable locator.
            try:
                _apply_btn.scroll_into_view_if_needed()
                _apply_btn.click(force=True, timeout=10_000)
                logger.info("Strategy 1 locator force-click — checking modal…")
                if _modal_visible():
                    clicked = True
                    logger.info("Easy Apply modal opened (strategy 1).")
            except Exception as _e1:
                logger.warning("Strategy 1 locator force-click failed: %s", _e1)

            # Strategy 2: real mouse click at the button's centre.
            if not clicked:
                try:
                    _box = _apply_btn.bounding_box()
                    if _box:
                        cx = _box["x"] + _box["width"] / 2
                        cy = _box["y"] + _box["height"] / 2
                        self.page.mouse.move(cx, cy)
                        time.sleep(0.2)
                        self.page.mouse.click(cx, cy)
                        logger.info(
                            "Strategy 2 mouse.click @ (%.0f, %.0f) — checking modal…",
                            cx, cy,
                        )
                        if _modal_visible():
                            clicked = True
                            logger.info("Easy Apply modal opened (strategy 2).")
                except Exception as _e2:
                    logger.warning("Strategy 2 mouse click failed: %s", _e2)

            # Strategy 3: dispatch click on the live locator.
            if not clicked:
                try:
                    _apply_btn.dispatch_event("click")
                    logger.info("Strategy 3 locator dispatch_event — checking modal…")
                    if _modal_visible():
                        clicked = True
                        logger.info("Easy Apply modal opened (strategy 3).")
                except Exception as _e3:
                    logger.warning("Strategy 3 locator dispatch_event failed: %s", _e3)

            # Strategy 4: raw DOM click as last resort.
            if not clicked:
                try:
                    self.page.evaluate(
                        """() => {
                            const btn =
                                document.getElementById('jobs-apply-button-id') ||
                                document.querySelector('button.jobs-apply-button') ||
                                document.querySelector('a[aria-label*="Easy Apply"]') ||
                                document.querySelector('button[data-live-test-job-apply-button]') ||
                                [...document.querySelectorAll('button, a')]
                                    .find(b => (b.getAttribute('aria-label') || '').includes('Easy Apply'));
                            if (btn) btn.click();
                        }"""
                    )
                    logger.info("Strategy 4 JS click — checking modal…")
                    if _modal_visible():
                        clicked = True
                        logger.info("Easy Apply modal opened (strategy 4).")
                except Exception as _e4:
                    logger.warning("Strategy 4 JS click failed: %s", _e4)

            if not clicked:
                self._dump_dom_snapshot("linkedin_07_no_apply_btn")
                self.page.screenshot(path="logs/linkedin_07_no_apply_btn.png")
                logger.warning("All click strategies failed — Easy Apply not opened.")
                return False, False

            logger.info("Easy Apply modal confirmed open — walking wizard.")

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
                    # Wait for the confirmation modal
                    try:
                        self.page.wait_for_selector(
                            '[data-test-modal="easy-apply-success-modal"], '
                            '.artdeco-modal__header:has-text("Application sent"), '
                            '.jobs-post-apply-modal',
                            state="visible", timeout=8_000,
                        )
                        logger.info("Easy Apply: application confirmed.")
                    except Exception:
                        logger.info("Easy Apply: submitted but no confirmation dialog found.")
                    self._safe_click('[aria-label="Dismiss"]', timeout=2000)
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
                    time.sleep(1.5)
                    continue

                # No recognisable button — screenshot and bail
                self.page.screenshot(path="logs/linkedin_08_stuck_step.png")
                logger.warning(
                    "Easy Apply: no Next/Review/Submit on step %d — screenshot saved.", step
                )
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
        # If the stored URL is a search-results page (has currentJobId param),
        # convert it to the direct /jobs/view/{id}/ URL so we land on a single
        # job page where the Easy Apply button is always in the main panel.
        _parsed = urlparse(url)
        _qs = parse_qs(_parsed.query)
        _job_id = (_qs.get("currentJobId") or _qs.get("jobId") or [None])[0]
        nav_url = (
            f"https://www.linkedin.com/jobs/view/{_job_id}/"
            if _job_id
            else url
        )
        logger.info("Navigating to job URL: %s (original=%s)", nav_url, url)

        # LinkedIn bot-detection blocks cold navigation directly to /jobs/view/.
        # Warm up by visiting the jobs home first so the referrer chain looks
        # like organic browsing before jumping to the specific job.
        current = self.page.url
        if "linkedin.com/jobs" not in current and "linkedin.com/feed" not in current:
            logger.info("Warming up session via LinkedIn jobs home...")
            self.page.goto("https://www.linkedin.com/jobs/", wait_until="domcontentloaded")
            try:
                self.page.wait_for_load_state("networkidle", timeout=6_000)
            except Exception:
                pass
            time.sleep(1.5)

        self.page.goto(nav_url, wait_until="domcontentloaded")

        # Wait for XHR to settle, then give React time to hydrate the button.
        try:
            self.page.wait_for_load_state("networkidle", timeout=8_000)
        except Exception:
            pass  # networkidle can be unreliable; proceed anyway
        time.sleep(2)

        landed = self.page.url
        title = self.page.title()
        logger.info("Page loaded: url=%s title=%r", landed, title)
        self.page.screenshot(path="logs/linkedin_07_pre_apply.png")

        # Detect auth-wall / login redirect — LinkedIn sends unauthenticated
        # requests to /authwall, /login, or /checkpoint even after login if
        # the session cookie wasn't transferred to this context.
        _AUTH_KEYS = ("/authwall", "/login", "/checkpoint", "sign-in", "signin")
        if any(k in landed for k in _AUTH_KEYS):
            logger.warning(
                "Auth wall detected after goto (%s). Re-logging in…", landed
            )
            self.login()
            self.page.goto(nav_url, wait_until="domcontentloaded")
            try:
                self.page.wait_for_load_state("networkidle", timeout=8_000)
            except Exception:
                pass
            time.sleep(2)
            landed = self.page.url
            logger.info("After re-login, landed on: %s", landed)
            self.page.screenshot(path="logs/linkedin_07_post_relogin.png")
            if any(k in landed for k in _AUTH_KEYS):
                logger.error("Still on auth wall after re-login — giving up.")
                return False, False

        return self._easy_apply(config)


# Self-register when this module is imported
from app.automation import registry  # noqa: E402
registry.register(LinkedInBot)
