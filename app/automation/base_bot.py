"""
app/automation/base_bot.py — Abstract base class for all site-specific bots.

All bots share:
  - A Playwright browser/page lifecycle (context manager)
  - A common login() interface
  - A search_jobs() interface that returns JobResult objects
  - Safe screenshot & logging helpers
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

    def __init__(self) -> None:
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
        logger.debug("%s browser started (headless=%s)", self.__class__.__name__, settings.playwright_headless)
        return self

    def __exit__(self, *_: Any) -> None:
        if self._context:
            self._context.close()
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()
        logger.debug("%s browser closed.", self.__class__.__name__)

    # ── Abstract interface ────────────────────────────────────────────────────

    @abstractmethod
    def login(self) -> None:
        """Log in to the job site. Raise on failure."""

    @abstractmethod
    def search_jobs(self, config: "JobSearchConfig") -> list["JobResult"]:
        """Search for jobs matching config and attempt to apply.

        Returns a list of JobResult objects (applied or not).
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
