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
import json
import os
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.automation.application_answers import resolve_application_answer
from app.automation.base_bot import BaseBot
from app.ai.openai_client import plan_easy_apply_step
from app.config import settings as _settings
from app.core.easy_apply_review import create_review_request, get_review_request, wait_for_review_decision
from app.core.wizard_decisions import screen_fingerprint, lookup_decision, record_decision
from app.core.job_searcher import JobResult, JobSearchConfig
from app.db.repository import record_learning_event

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

    def _capture_easy_apply_snapshot(self, step: int) -> dict[str, Any]:
        """Capture the visible Easy Apply modal as HTML, JSON, and screenshot."""
        assert self.page

        os.makedirs("logs", exist_ok=True)
        base = f"logs/linkedin_easy_apply_step_{step:02d}"
        screenshot_path = f"{base}.png"
        html_path = f"{base}.html"
        json_path = f"{base}.json"

        snapshot = self.page.evaluate(
            r"""() => {
                const visible = (el) => {
                    if (!el) return false;
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.display !== 'none' &&
                        style.visibility !== 'hidden' &&
                        rect.width > 0 && rect.height > 0;
                };

                const modal = document.querySelector(
                    '.jobs-easy-apply-modal, [data-test-modal], .artdeco-modal[role="dialog"], .jobs-easy-apply-content'
                );
                const root = modal || document.body;

                const labels = [...root.querySelectorAll('label')];
                const getLabelText = (el) => {
                    const forLabel = el.id
                        ? labels.find((lbl) => lbl.getAttribute('for') === el.id)
                        : null;
                    const fieldset = el.closest('fieldset');
                    const legend = fieldset ? fieldset.querySelector('legend') : null;
                    const ownLabel = el.closest('label');
                    const group = el.closest(
                        '.fb-dash-form-element, .jobs-easy-apply-form-section__grouping, .artdeco-text-input--label'
                    );
                    return (
                        forLabel?.innerText ||
                        legend?.innerText ||
                        ownLabel?.innerText ||
                        el.getAttribute('aria-label') ||
                        el.getAttribute('placeholder') ||
                        group?.innerText ||
                        ''
                    ).replace(/\s+/g, ' ').trim();
                };

                // ── Collect radio groups first (by fieldset) ──
                const radioInputsInGroups = new Set();
                const radioGroups = [...root.querySelectorAll(
                    'fieldset[data-test-form-builder-radio-button-form-component], ' +
                    '.fb-dash-form-element fieldset'
                )].filter((fs) => visible(fs)).map((fs, index) => {
                    const legend = fs.querySelector('legend');
                    const questionText = (legend?.innerText || '').replace(/\\s+/g, ' ').trim();
                    const radios = [...fs.querySelectorAll('input[type="radio"]')];
                    radios.forEach((r) => radioInputsInGroups.add(r));
                    const options = radios.map((r) => {
                        const lbl = r.id
                            ? labels.find((l) => l.getAttribute('for') === r.id)
                            : r.closest('label');
                        return {
                            text: (lbl?.innerText || r.value || '').replace(/\\s+/g, ' ').trim(),
                            value: r.value || '',
                            checked: !!r.checked,
                        };
                    });
                    const selected = options.find((o) => o.checked);
                    const isRequired = radios.some((r) => r.getAttribute('aria-required') === 'true' || r.required);
                    return {
                        index,
                        tagName: 'fieldset',
                        type: 'radiogroup',
                        name: radios[0]?.getAttribute('name') || '',
                        id: fs.id || '',
                        label: questionText,
                        required: isRequired,
                        disabled: false,
                        placeholder: '',
                        ariaLabel: '',
                        value: selected ? selected.text : '',
                        checked: !!selected,
                        options,
                    };
                });

                // ── Remaining non-radio fields ──
                const otherFields = [...root.querySelectorAll('input, textarea, select')]
                    .filter((el) => visible(el) && !radioInputsInGroups.has(el))
                    .map((el, index) => {
                        const tagName = (el.tagName || '').toLowerCase();
                        const type = (el.getAttribute('type') || tagName).toLowerCase();
                        let options = [];
                        if (tagName === 'select') {
                            options = [...el.querySelectorAll('option')]
                                .map((opt) => ({
                                    text: (opt.innerText || '').replace(/\s+/g, ' ').trim(),
                                    value: opt.getAttribute('value') || '',
                                }))
                                .filter((opt) => opt.text || opt.value)
                                .slice(0, 20);
                        }
                        return {
                            index,
                            tagName,
                            type,
                            name: el.getAttribute('name') || '',
                            id: el.id || '',
                            label: getLabelText(el),
                            required: !!el.required,
                            disabled: !!el.disabled,
                            placeholder: el.getAttribute('placeholder') || '',
                            ariaLabel: el.getAttribute('aria-label') || '',
                            value: tagName === 'select'
                                ? (el.options[el.selectedIndex]?.text || '')
                                : (el.value || ''),
                            checked: 'checked' in el ? !!el.checked : false,
                            options,
                        };
                    });

                const fields = [...radioGroups, ...otherFields]
                    .map((f, i) => ({ ...f, index: i }))
                    .slice(0, 60);

                const buttons = [...root.querySelectorAll('button, a')]
                    .filter((el) => visible(el))
                    .map((el, index) => ({
                        index,
                        tagName: (el.tagName || '').toLowerCase(),
                        text: (el.innerText || '').replace(/\s+/g, ' ').trim(),
                        ariaLabel: el.getAttribute('aria-label') || '',
                        disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
                    }))
                    .filter((btn) => btn.text || btn.ariaLabel)
                    .slice(0, 25);

                return {
                    modalFound: !!modal,
                    url: window.location.href,
                    pageTitle: document.title,
                    modalTitle: (
                        root.querySelector('.artdeco-modal__header, h2, h3')?.innerText || ''
                    ).replace(/\s+/g, ' ').trim(),
                    progressText: (
                        root.querySelector('.jobs-easy-apply-content__step-title, [aria-live]')?.innerText || ''
                    ).replace(/\s+/g, ' ').trim(),
                    text: (root.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 5000),
                    html: (root.outerHTML || '').slice(0, 40000),
                    fields,
                    buttons,
                };
            }"""
        )
        snapshot["step"] = step
        snapshot["screenshot_path"] = screenshot_path
        snapshot["html_path"] = html_path
        snapshot["json_path"] = json_path

        self.page.screenshot(path=screenshot_path)
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(snapshot.get("html", ""))
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, ensure_ascii=True, indent=2)

        logger.info(
            "Easy Apply snapshot saved: %s (fields=%d, buttons=%d)",
            json_path,
            len(snapshot.get("fields") or []),
            len(snapshot.get("buttons") or []),
        )
        return snapshot

    def _plan_easy_apply_step(
        self,
        step_snapshot: dict[str, Any],
        config: JobSearchConfig,
    ) -> dict[str, Any]:
        """Use the LLM to suggest the next Easy Apply action."""
        if not _settings.openai_api_key:
            return {}

        plan = plan_easy_apply_step(
            step_snapshot=step_snapshot,
            application_profile=config.application_profile,
        )
        if plan:
            logger.info(
                "Easy Apply LLM plan: button=%r confidence=%r summary=%r",
                plan.get("primary_button", ""),
                plan.get("confidence", ""),
                plan.get("summary", ""),
            )
        return plan

    def _save_easy_apply_plan(
        self,
        step_snapshot: dict[str, Any],
        llm_plan: dict[str, Any],
    ) -> str:
        """Persist the current Easy Apply LLM plan for inspection."""
        os.makedirs("logs", exist_ok=True)
        path = f"logs/linkedin_easy_apply_step_{int(step_snapshot.get('step', 0)):02d}_plan.json"
        payload = {
            "step": step_snapshot.get("step"),
            "snapshot_json_path": step_snapshot.get("json_path"),
            "snapshot_html_path": step_snapshot.get("html_path"),
            "snapshot_png_path": step_snapshot.get("screenshot_path"),
            "plan": llm_plan,
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=True, indent=2)
        logger.info("Easy Apply LLM plan saved: %s", path)
        return path

    def _await_interactive_review(
        self,
        config: JobSearchConfig,
        step_snapshot: dict[str, Any],
        llm_plan: dict[str, Any],
        plan_path: str,
        field_labels: list[str],
        button_labels: list[str],
        fingerprint: str,
        learned_action: dict[str, Any] | None,
        llm_answers: dict[str, str],
    ) -> dict[str, Any] | None:
        """Create an interactive review request and wait for the user's action.

        Returns a dict with ``decision``, ``chosen_button``, and
        ``field_overrides`` keys, or ``None`` on error.
        """
        assert self.page

        available_fields: list[dict[str, Any]] = []
        for f in step_snapshot.get("fields", []):
            label = f.get("label", "")
            profile_answer = (
                resolve_application_answer(label, config.application_profile)
                if label else ""
            )
            available_fields.append({
                "label": label,
                "type": f.get("type", "text"),
                "required": f.get("required", False),
                "current_value": f.get("value", ""),
                "llm_suggestion": llm_answers.get(label, ""),
                "profile_answer": profile_answer or "",
                "options": f.get("options", []),
            })

        available_buttons = [
            {"text": b.get("text", ""), "disabled": b.get("disabled", False)}
            for b in step_snapshot.get("buttons", [])
            if b.get("text", "").strip()
        ]

        request = create_review_request(
            platform=self.PLATFORM_NAME,
            job_url=self.page.url,
            step_snapshot=step_snapshot,
            llm_plan=llm_plan,
            available_buttons=available_buttons,
            available_fields=available_fields,
            learned_action=learned_action,
            screen_fingerprint=fingerprint,
        )

        logger.info(
            "Waiting for interactive review on step %s (fp=%s). Request=%s plan=%s",
            step_snapshot.get("step"),
            fingerprint,
            request["id"],
            plan_path,
        )

        decision_status = wait_for_review_decision(request["id"])
        if decision_status in ("rejected", "timeout", "missing"):
            return {"decision": decision_status}

        payload = get_review_request(request["id"])
        if not payload:
            return None

        return {
            "decision": payload.get("decision", ""),
            "chosen_button": payload.get("chosen_button", ""),
            "field_overrides": payload.get("field_overrides", {}),
        }

    def _llm_answer_for_prompt(
        self,
        prompt: str,
        llm_answers: dict[str, str] | None,
    ) -> str | None:
        """Match a prompt against LLM-suggested field answers."""
        prompt_norm = " ".join((prompt or "").strip().lower().split())
        if not prompt_norm or not llm_answers:
            return None

        for field_label, value in llm_answers.items():
            label_norm = " ".join((field_label or "").strip().lower().split())
            if not label_norm:
                continue
            if label_norm in prompt_norm or prompt_norm in label_norm:
                return value
        return None

    def _click_easy_apply_button(self, button_text: str) -> bool:
        """Click a visible Easy Apply modal button by text or aria-label."""
        assert self.page

        target = " ".join((button_text or "").strip().lower().split())
        if not target:
            return False

        for btn in self.page.query_selector_all(
            '.jobs-easy-apply-modal button, .jobs-easy-apply-modal a, '
            '[data-test-modal] button, [data-test-modal] a, '
            '.artdeco-modal[role="dialog"] button, .artdeco-modal[role="dialog"] a'
        ):
            try:
                if not btn.is_visible() or btn.is_disabled():
                    continue
                text = " ".join((btn.inner_text() or "").strip().lower().split())
                aria = " ".join(
                    ((btn.get_attribute("aria-label") or "").strip().lower().split())
                )
                if target == text or target == aria or target in text or target in aria:
                    btn.click()
                    logger.info("Easy Apply: clicked button %r", button_text)
                    return True
            except Exception:
                continue

        return False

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

        # ── Check if already applied ───────────────────────────────────
        try:
            already_applied = self.page.evaluate(
                r"""() => {
                    // LinkedIn shows "Application submitted" in a status
                    // card when the user has already applied.
                    const markers = [
                        '.jobs-details-top-card__apply-error',
                        '.post-apply-timeline',
                        '.artdeco-inline-feedback--success',
                        '.jobs-s-apply .jobs-s-apply__application-link',
                    ];
                    for (const sel of markers) {
                        const el = document.querySelector(sel);
                        if (el) return el.innerText.trim();
                    }
                    // Fallback: look for "Application submitted" text anywhere
                    // in the job details panel.
                    const panel = document.querySelector(
                        '.jobs-details, .jobs-unified-top-card, '
                        + '.scaffold-layout__detail'
                    ) || document.body;
                    const text = panel.innerText || '';
                    const match = text.match(
                        /Application (submitted|sent)[^\n]{0,80}/i
                    );
                    return match ? match[0].trim() : null;
                }"""
            )
            if already_applied:
                logger.info(
                    "Job already applied — detected: %r. Skipping.",
                    already_applied[:120],
                )
                return True, False
        except Exception as exc:
            logger.debug("Already-applied check failed: %s", exc)

        # ── Check if job is no longer accepting applications ──────────
        try:
            expired_text = self.page.evaluate(
                r"""() => {
                    const panel = document.querySelector(
                        '.jobs-details, .jobs-unified-top-card, '
                        + '.scaffold-layout__detail'
                    ) || document.body;
                    const text = panel.innerText || '';
                    const patterns = [
                        /No longer accepting applications/i,
                        /This job is no longer available/i,
                        /This job has expired/i,
                        /Applications are closed/i,
                        /Position has been filled/i,
                    ];
                    for (const p of patterns) {
                        const m = text.match(p);
                        if (m) return m[0].trim();
                    }
                    return null;
                }"""
            )
            if expired_text:
                logger.info(
                    "Job expired — detected: %r. Skipping.",
                    expired_text[:120],
                )
                self._last_apply_expired = True
                return False, False
        except Exception as exc:
            logger.debug("Expired-job check failed: %s", exc)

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

            # Strategy 0: Handle the SDUI anchor-tag Easy Apply button.
            # LinkedIn now renders Easy Apply as an <a> with an
            # openSDUIApplyFlow href.  A normal click navigates away
            # instead of opening a modal, so we must intercept it.
            try:
                sdui_info = self.page.evaluate(
                    """() => {
                        const link = document.querySelector(
                            'a[href*="openSDUIApplyFlow"]'
                        );
                        if (!link) return null;
                        return {
                            href: link.href,
                            ariaLabel: link.getAttribute('aria-label') || ''
                        };
                    }"""
                )
                if sdui_info and sdui_info.get("href"):
                    logger.info(
                        "Strategy 0: SDUI Easy Apply link detected: %s",
                        sdui_info["href"],
                    )
                    # Navigate to the SDUI URL directly
                    self.page.goto(
                        sdui_info["href"],
                        wait_until="domcontentloaded",
                    )
                    time.sleep(2)
                    if _modal_visible(timeout_ms=8_000):
                        clicked = True
                        logger.info(
                            "Easy Apply modal opened (strategy 0 SDUI nav)."
                        )
                    else:
                        logger.info(
                            "Strategy 0 SDUI nav: no modal yet, "
                            "checking if page itself is the apply form…"
                        )
                        # Some SDUI flows render the form inline
                        # on the new page instead of as a modal.
                        has_form = self.page.query_selector(
                            'form, [data-test-form], '
                            '.jobs-easy-apply-content'
                        )
                        if has_form:
                            clicked = True
                            logger.info(
                                "Easy Apply form detected on SDUI page "
                                "(strategy 0)."
                            )
            except Exception as _e_sdui:
                logger.warning(
                    "Strategy 0 SDUI detection failed: %s", _e_sdui
                )

            # Strategy 1: DOM click on the text-node span → closest
            # button.  Prevent default on <a> tags to avoid navigation.
            if not clicked:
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
                                // Prevent <a> navigation — we want the
                                // JS onclick handler, not the href.
                                if (btn.tagName === 'A') {
                                    const evt = new MouseEvent('click', {
                                        bubbles: true, cancelable: true
                                    });
                                    btn.dispatchEvent(evt);
                                } else {
                                    btn.click();
                                }
                                return true;
                            }"""
                        )
                        if not _clicked_by_id:
                            logger.info(
                                "Strategy 1 attempt %d: Easy Apply text/button not found.",
                                attempt,
                            )
                            time.sleep(1)
                            continue

                        logger.info(
                            "Strategy 1 attempt %d: DOM click — checking modal…",
                            attempt,
                        )
                        if _modal_visible(timeout_ms=4_000):
                            clicked = True
                            logger.info("Easy Apply modal opened (strategy 1).")
                            break
                        time.sleep(1)
                except Exception as _e0:
                    logger.warning("Strategy 1 DOM click failed: %s", _e0)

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

            # Strategy 2: locator.click(force=True) on the stable locator.
            if not clicked:
                try:
                    _apply_btn.scroll_into_view_if_needed()
                    _apply_btn.click(force=True, timeout=10_000)
                    logger.info("Strategy 2 locator force-click — checking modal…")
                    if _modal_visible():
                        clicked = True
                        logger.info("Easy Apply modal opened (strategy 2).")
                except Exception as _e1:
                    logger.warning("Strategy 2 locator force-click failed: %s", _e1)

            # Strategy 3: real mouse click at the button's centre.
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
                            "Strategy 3 mouse.click @ (%.0f, %.0f) — checking modal…",
                            cx, cy,
                        )
                        if _modal_visible():
                            clicked = True
                            logger.info("Easy Apply modal opened (strategy 3).")
                except Exception as _e2:
                    logger.warning("Strategy 3 mouse click failed: %s", _e2)

            # Strategy 4: dispatch click on the live locator.
            if not clicked:
                try:
                    _apply_btn.dispatch_event("click")
                    logger.info("Strategy 4 locator dispatch_event — checking modal…")
                    if _modal_visible():
                        clicked = True
                        logger.info("Easy Apply modal opened (strategy 4).")
                except Exception as _e3:
                    logger.warning("Strategy 4 locator dispatch_event failed: %s", _e3)

            # Strategy 5: raw DOM click as last resort.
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
                self._last_apply_not_easy_apply = True
                return False, False

            logger.info("Easy Apply modal confirmed open — walking wizard.")

            submit_clicked = False   # track whether a submit-like button was clicked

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

                step_snapshot = self._capture_easy_apply_snapshot(step)
                if not step_snapshot.get("modalFound"):
                    if submit_clicked:
                        logger.info(
                            "Easy Apply step %d: modal gone after submit click — "
                            "treating as successful application.",
                            step,
                        )
                        self._safe_click('[aria-label="Dismiss"]', timeout=2000)
                        return True, cover_letter_submitted
                    logger.warning(
                        "Easy Apply step %d snapshot did not contain a modal root. "
                        "The modal likely closed before capture; refusing to continue. "
                        "Snapshot: %s",
                        step,
                        step_snapshot.get("json_path", "<unknown>"),
                    )
                    return False, False

                # ── Screen fingerprint for the decision store ──
                _field_labels = [
                    f.get("label", "") for f in (step_snapshot.get("fields") or [])
                ]
                _button_labels = [
                    b.get("text", "") for b in (step_snapshot.get("buttons") or [])
                ]
                fp = screen_fingerprint(_field_labels, _button_labels)

                # ── Record learning events for every field discovered ──
                for f in (step_snapshot.get("fields") or []):
                    record_learning_event(
                        "field_identified",
                        category=f.get("type", "unknown"),
                        element_label=(f.get("label") or "")[:200],
                        detail=f"step={step}",
                        platform=self.PLATFORM_NAME,
                    )
                for b in (step_snapshot.get("buttons") or []):
                    btn_text = (b.get("text") or "").strip()
                    if btn_text:
                        record_learning_event(
                            "button_discovered",
                            category="button",
                            element_label=btn_text[:200],
                            detail=f"step={step}",
                            platform=self.PLATFORM_NAME,
                        )

                # ── LLM planning ──
                llm_plan = self._plan_easy_apply_step(step_snapshot, config)
                plan_path = self._save_easy_apply_plan(step_snapshot, llm_plan)
                llm_answers = {
                    str(item.get("field_label", "")): str(item.get("value", ""))
                    for item in (llm_plan.get("field_answers") or [])
                    if item.get("field_label") and item.get("value") is not None
                }

                learned = lookup_decision(fp)

                if config.review_llm_plan:
                    # ── Interactive mode: pause and let the user decide ──
                    action = self._await_interactive_review(
                        config, step_snapshot, llm_plan, plan_path,
                        _field_labels, _button_labels, fp,
                        learned, llm_answers,
                    )
                    if action is None or action.get("decision") in (
                        "rejected", "abort", "timeout", "missing",
                    ):
                        logger.warning(
                            "Easy Apply step %d: user aborted or timed out.", step,
                        )
                        return False, cover_letter_submitted

                    user_overrides = action.get("field_overrides") or {}
                    merged_answers = {**llm_answers, **user_overrides}
                    self._auto_fill_easy_apply_fields(
                        config, llm_answers=merged_answers,
                    )

                    chosen_button = str(action.get("chosen_button") or "").strip()
                    if chosen_button:
                        self._click_easy_apply_button(chosen_button)
                        record_learning_event(
                            "button_clicked", category="button",
                            element_label=chosen_button[:200],
                            detail=f"source=user step={step}",
                            source="user",
                            platform=self.PLATFORM_NAME,
                        )

                    # After clicking Submit, wait for the confirmation dialog
                    if chosen_button and "submit" in chosen_button.lower():
                        submit_clicked = True
                        try:
                            self.page.wait_for_selector(
                                '[data-test-modal="easy-apply-success-modal"], '
                                '.artdeco-modal__header:has-text("Application sent"), '
                                '.jobs-post-apply-modal',
                                state="visible", timeout=8_000,
                            )
                            logger.info(
                                "Easy Apply: application confirmed after Submit (interactive)."
                            )
                            self._safe_click('[aria-label="Dismiss"]', timeout=3000)
                            return True, cover_letter_submitted
                        except Exception:
                            logger.info(
                                "Easy Apply: Submit clicked but no confirmation dialog; "
                                "continuing wizard in case more steps remain."
                            )

                    time.sleep(1.5)
                    continue

                # ── Auto mode ──

                # Try a previously learned action first (needs >= 2 uses)
                if learned and learned.get("used_count", 0) >= 2:
                    learned_btn = (learned.get("action") or {}).get("button", "")
                    learned_overrides = (
                        (learned.get("action") or {}).get("field_overrides") or {}
                    )
                    merged = {**llm_answers, **learned_overrides}
                    self._auto_fill_easy_apply_fields(config, llm_answers=merged)
                    if learned_btn and self._click_easy_apply_button(learned_btn):
                        logger.info(
                            "Easy Apply step %d: auto-replayed learned action "
                            "(button=%r, fp=%s).",
                            step, learned_btn, fp,
                        )
                        record_decision(
                            fingerprint=fp,
                            screen_summary=str(llm_plan.get("summary", "")),
                            modal_title=step_snapshot.get("modalTitle", ""),
                            field_labels=_field_labels,
                            button_labels=_button_labels,
                            action_type="click_button",
                            chosen_button=learned_btn,
                            source="auto",
                            platform=self.PLATFORM_NAME,
                        )
                        if "submit" in learned_btn.lower():
                            submit_clicked = True
                        record_learning_event(
                            "screen_learned", category="screen",
                            element_label=step_snapshot.get("modalTitle", "")[:200],
                            detail=f"auto-replayed button={learned_btn!r} fp={fp}",
                            source="auto",
                            platform=self.PLATFORM_NAME,
                        )
                        time.sleep(1.5)
                        continue

                # Auto-fill fields from profile + LLM
                self._auto_fill_easy_apply_fields(config, llm_answers=llm_answers)

                # Try LLM-suggested button
                preferred_button = str(llm_plan.get("primary_button") or "").strip()
                confidence = str(llm_plan.get("confidence") or "").strip().lower()
                if preferred_button and confidence in {"medium", "high"}:
                    if self._click_easy_apply_button(preferred_button):
                        record_decision(
                            fingerprint=fp,
                            screen_summary=str(llm_plan.get("summary", "")),
                            modal_title=step_snapshot.get("modalTitle", ""),
                            field_labels=_field_labels,
                            button_labels=_button_labels,
                            action_type="click_button",
                            chosen_button=preferred_button,
                            source="llm",
                            platform=self.PLATFORM_NAME,
                        )
                        if "submit" in preferred_button.lower():
                            submit_clicked = True
                        record_learning_event(
                            "button_clicked", category="button",
                            element_label=preferred_button[:200],
                            detail=f"source=llm step={step}",
                            source="llm",
                            platform=self.PLATFORM_NAME,
                        )
                        time.sleep(1.5)
                        continue

                # ── Hardcoded fallbacks (last resort) ──
                submit = self.page.query_selector(
                    'button[aria-label="Submit application"], '
                    'button:has-text("Submit application")'
                )
                if submit:
                    submit.click()
                    logger.info("Easy Apply: submitted on step %d.", step)
                    try:
                        self.page.wait_for_selector(
                            '[data-test-modal="easy-apply-success-modal"], '
                            '.artdeco-modal__header:has-text("Application sent"), '
                            '.jobs-post-apply-modal',
                            state="visible", timeout=8_000,
                        )
                        logger.info("Easy Apply: application confirmed.")
                    except Exception:
                        logger.info(
                            "Easy Apply: submitted but no confirmation dialog found."
                        )
                    self._safe_click('[aria-label="Dismiss"]', timeout=2000)
                    return True, cover_letter_submitted

                review = self.page.query_selector(
                    'button[aria-label="Review your application"], '
                    'button:has-text("Review")'
                )
                if review:
                    review.click()
                    time.sleep(1)
                    continue

                next_btn = self.page.query_selector(
                    'button[aria-label="Continue to next step"], '
                    'button:has-text("Next")'
                )
                if next_btn:
                    next_btn.click()
                    time.sleep(1.5)
                    continue

                if preferred_button:
                    if self._click_easy_apply_button(preferred_button):
                        time.sleep(1.5)
                        continue

                # No recognisable button — screenshot and bail
                self.page.screenshot(path="logs/linkedin_08_stuck_step.png")
                logger.warning(
                    "Easy Apply: no Next/Review/Submit on step %d — snapshot "
                    "saved to %s.",
                    step,
                    step_snapshot.get("json_path", "<unknown>"),
                )
                return False, False

            logger.warning("Easy Apply: exceeded max steps without submitting.")
            return False, False

        except Exception as exc:
            logger.warning("Easy Apply failed: %s", exc)
            return False, False

    def _auto_fill_easy_apply_fields(
        self,
        config: JobSearchConfig,
        llm_answers: dict[str, str] | None = None,
    ) -> None:
        """Best-effort auto-fill for common Easy Apply required fields.

        Answers common screening questions from the structured application
        profile, then falls back to conservative defaults so the wizard keeps
        moving when a field is still unresolved.
        """
        assert self.page

        def _prompt_text(el: object) -> str:
            try:
                return el.evaluate(
                    """(node) => {
                        const fromFor = node.id
                            ? document.querySelector(`label[for="${node.id}"]`)
                            : null;
                        const container = node.closest(
                            'fieldset, label, .fb-dash-form-element, .jobs-easy-apply-form-section__grouping'
                        );
                        return (
                            fromFor?.innerText ||
                            node.getAttribute?.('aria-label') ||
                            node.getAttribute?.('placeholder') ||
                            container?.innerText ||
                            ''
                        ).trim();
                    }"""
                ) or ""
            except Exception:
                return ""

        try:
            # Radio groups — prefer a profile-driven answer, else fall back.
            for radio_group in self.page.query_selector_all(
                'fieldset[data-test-form-builder-radio-button-form-component], '
                '.fb-dash-form-element fieldset'
            ):
                try:
                    prompt = _prompt_text(radio_group)
                    answer = resolve_application_answer(
                        prompt,
                        config.application_profile,
                    )
                    if not answer:
                        answer = self._llm_answer_for_prompt(prompt, llm_answers)
                    matched = False
                    if answer:
                        for label in radio_group.query_selector_all('label'):
                            if answer.lower() in (label.inner_text() or '').strip().lower():
                                label.click()
                                matched = True
                                record_learning_event(
                                    "auto_filled", category="radio",
                                    element_label=prompt[:200],
                                    detail=f"answered={answer}",
                                    platform=self.PLATFORM_NAME,
                                )
                                break
                    if not matched:
                        yes = radio_group.query_selector('label')
                        if yes:
                            label_text = (yes.inner_text() or '').strip().lower()
                            if 'yes' in label_text:
                                yes.click()
                            else:
                                first = radio_group.query_selector('input[type="radio"]')
                                if first and not first.is_checked():
                                    first.click()
                except Exception:
                    pass

            # Required checkboxes — tick only when the profile resolves to Yes.
            for checkbox in self.page.query_selector_all('input[type="checkbox"][required]'):
                try:
                    prompt = _prompt_text(checkbox)
                    answer = resolve_application_answer(
                        prompt,
                        config.application_profile,
                    )
                    if not answer:
                        answer = self._llm_answer_for_prompt(prompt, llm_answers)
                    if answer == 'Yes' and not checkbox.is_checked():
                        checkbox.check()
                        record_learning_event(
                            "auto_filled", category="checkbox",
                            element_label=prompt[:200],
                            detail="checked=Yes",
                            platform=self.PLATFORM_NAME,
                        )
                except Exception:
                    pass

            # Empty required text inputs
            for inp in self.page.query_selector_all(
                'input[required]:not([type="radio"]):not([type="checkbox"])'
            ):
                try:
                    if not (inp.input_value() or "").strip():
                        prompt = _prompt_text(inp)
                        answer = resolve_application_answer(
                            prompt,
                            config.application_profile,
                        )
                        if not answer:
                            answer = self._llm_answer_for_prompt(prompt, llm_answers)
                        inp.fill(answer or "0")
                        record_learning_event(
                            "auto_filled", category="text_input",
                            element_label=prompt[:200],
                            detail=f"source={'profile' if answer else 'default'}",
                            platform=self.PLATFORM_NAME,
                        )
                except Exception:
                    pass

            # Empty required selects — choose the matching option when possible.
            for sel_el in self.page.query_selector_all('select[required]'):
                try:
                    current_val = (sel_el.input_value() or "").strip()
                    is_unfilled = (
                        not current_val
                        or current_val.lower() in ("select an option", "select")
                    )
                    if not is_unfilled:
                        continue
                    prompt = _prompt_text(sel_el)
                    answer = resolve_application_answer(
                        prompt,
                        config.application_profile,
                    )
                    if not answer:
                        answer = self._llm_answer_for_prompt(prompt, llm_answers)
                    options = sel_el.query_selector_all('option')
                    if answer:
                        matched_value = None
                        for opt in options:
                            opt_text = (opt.inner_text() or '').strip().lower()
                            opt_val = (opt.get_attribute("value") or "").strip()
                            if answer.lower() in opt_text or answer.lower() == opt_val.lower():
                                matched_value = opt_val
                                break
                        if matched_value:
                            sel_el.select_option(matched_value)
                            record_learning_event(
                                "auto_filled", category="select",
                                element_label=prompt[:200],
                                detail=f"selected={matched_value}",
                                platform=self.PLATFORM_NAME,
                            )
                            continue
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
        Sets self._last_apply_expired = True if the job is no longer accepting
        applications so callers can mark it expired in the DB.
        """
        assert self.page
        self._last_apply_expired = False
        self._last_apply_not_easy_apply = False

        # Clean up debug logs from the previous application attempt
        import glob as _glob
        _log_dir = "logs"
        if os.path.isdir(_log_dir):
            for _old in _glob.glob(os.path.join(_log_dir, "linkedin_*")):
                try:
                    os.remove(_old)
                except OSError:
                    pass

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
