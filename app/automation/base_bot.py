"""
app/automation/base_bot.py — Abstract base class for all site-specific bots.

All bots share:
  - A Playwright browser/page lifecycle (context manager)
  - A common login() interface
  - search_jobs() / discover_jobs() interfaces returning JobResult objects
  - apply_to_url() for applying to a single pre-navigated job URL
  - Safe screenshot & logging helpers

Plugin contract
---------------
Every concrete bot must define four class attributes:

  PLATFORM_NAME      : str        # lowercase slug  e.g. "indeed"
  PLATFORM_LABEL     : str        # display name    e.g. "Indeed"
  PLATFORM_URL       : str        # home URL        e.g. "https://indeed.com"
  CREDENTIAL_FIELDS  : list[dict] # [{"key": "email", "label": "Email", "type": "text"}, ...]

And call  registry.register(YourBotClass)  at the bottom of the module.
"""

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from app.config import settings

if TYPE_CHECKING:
    from app.core.job_searcher import JobResult, JobSearchConfig

logger = logging.getLogger(__name__)


class BaseBot(ABC):
    """Base class for all Playwright-driven job site bots."""

    # ── Plugin contract (must be set by every subclass) ───────────────────────
    PLATFORM_NAME: str = ""          # lowercase slug used as registry key
    PLATFORM_LABEL: str = ""         # human-readable display name
    PLATFORM_URL: str = ""           # site home URL
    CREDENTIAL_FIELDS: list[dict] = []  # [{"key": str, "label": str, "type": "text"|"password"}]

    def __init__(self, credentials: dict[str, str] | None = None) -> None:
        """Create a bot instance.

        Args:
            credentials: Optional dict of credential values keyed by the
                         field "key" from CREDENTIAL_FIELDS, e.g.
                         {"email": "user@example.com", "password": "secret"}.
                         When None, each bot falls back to environment variables
                         in the pattern  {PLATFORM_NAME.upper()}_{KEY.upper()}.
        """
        self._credentials: dict[str, str] = credentials or {}
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self.page: Page | None = None

    # ── Context manager ───────────────────────────────────────────────────────

    def __enter__(self) -> "BaseBot":
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=settings.playwright_headless,
            slow_mo=settings.playwright_slow_mo,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        self._context = self._browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
        )
        self.page = self._context.new_page()
        logger.info(
            "%s browser started (headless=%s, slow_mo=%dms)",
            self.__class__.__name__,
            settings.playwright_headless,
            settings.playwright_slow_mo,
        )
        return self

    def __exit__(self, *_: Any) -> None:
        if self._context:
            self._context.close()
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()
        logger.info("%s browser closed.", self.__class__.__name__)

    # ── Abstract interface ────────────────────────────────────────────────────

    @abstractmethod
    def login(self) -> None:
        """Log in to the job site. Raise on failure."""

    @abstractmethod
    def search_jobs(self, config: "JobSearchConfig") -> list["JobResult"]:
        """Search for jobs matching config and attempt to apply.

        Returns a list of JobResult objects (applied or not).
        """

    @abstractmethod
    def discover_jobs(self, config: "JobSearchConfig") -> list["JobResult"]:
        """Scrape job listings WITHOUT applying.

        Navigates search results, collects title/company/location/description/URL
        and returns a list of JobResult objects with review_status=PENDING.
        No application form is submitted.
        """

    @abstractmethod
    def apply_to_url(
        self, url: str, config: "JobSearchConfig"
    ) -> tuple[bool, bool]:
        """Navigate to a job URL and apply.

        Returns:
            (applied: bool, cover_letter_submitted: bool)
        """

    # ── Shared helpers ────────────────────────────────────────────────────────

    def _safe_click(self, selector: str, timeout: int = 5000) -> bool:
        """Click a selector, returning False instead of raising on timeout."""
        try:
            assert self.page
            self.page.click(selector, timeout=timeout)
            return True
        except Exception as exc:
            logger.debug("Click failed for '%s': %s", selector, exc)
            return False

    def _safe_fill(self, selector: str, value: str, timeout: int = 5000) -> bool:
        """Fill a form field, returning False instead of raising on timeout."""
        try:
            assert self.page
            self.page.fill(selector, value, timeout=timeout)
            return True
        except Exception as exc:
            logger.debug("Fill failed for '%s': %s", selector, exc)
            return False

    def _screenshot(self, name: str = "screenshot") -> None:
        """Save a debug screenshot (only when DEBUG=True)."""
        if settings.debug and self.page:
            path = f"logs/{name}.png"
            self.page.screenshot(path=path)
            logger.debug("Screenshot saved: %s", path)

    def _try_fill_cover_letter(self, cover_letter_text: str) -> bool:
        """
        Attempt to find and fill a cover letter textarea on the current page.

        Tries a prioritised list of CSS selectors that commonly appear on job
        application forms (LinkedIn Easy Apply, Dice, Greenhouse, Lever, etc.).
        Returns True if a field was found and filled, False otherwise.
        """
        if not cover_letter_text or not self.page:
            return False

        # Selectors ordered from most-specific to least-specific
        selectors = [
            "textarea[name*='cover']",
            "textarea[id*='cover']",
            "textarea[placeholder*='cover letter' i]",
            "textarea[aria-label*='cover letter' i]",
            "textarea[name*='letter']",
            "textarea[id*='letter']",
            "[data-testid*='cover-letter'] textarea",
            "[data-test*='cover-letter'] textarea",
            ".cover-letter textarea",
            "#cover-letter textarea",
            # Greenhouse / Lever generic message boxes
            "textarea[name='job_application[cover_letter_text]']",
            "textarea[id='cover_letter']",
        ]

        for selector in selectors:
            try:
                el = self.page.query_selector(selector)
                if el and el.is_visible():
                    el.fill(cover_letter_text)
                    logger.info("Cover letter filled using selector: %s", selector)
                    return True
            except Exception:
                continue

        logger.debug("No cover letter field found on this page.")
        return False
