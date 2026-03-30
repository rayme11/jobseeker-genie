"""
app/automation/registry.py — Plugin registry for job-site bots.

Adding a new job site requires ONLY:
  1. Create  app/automation/<site>_bot.py  that subclasses BaseBot
  2. Set the four class attributes:
       PLATFORM_NAME       = "indeed"          # lowercase slug, used as dict key
       PLATFORM_LABEL      = "Indeed"          # human-readable display name
       PLATFORM_URL        = "https://indeed.com"
       CREDENTIAL_FIELDS   = [
           {"key": "email",    "label": "Email",    "type": "text"},
           {"key": "password", "label": "Password", "type": "password"},
       ]
  3. Call  registry.register(YourBotClass)  at the bottom of the file
  4. Add the module to the _BOT_MODULES list below

No changes to job_searcher.py, settings.py, or jobs.py are required.
"""

from __future__ import annotations

import importlib
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.automation.base_bot import BaseBot

logger = logging.getLogger(__name__)

# ── Internal registry dict ────────────────────────────────────────────────────
_REGISTRY: dict[str, type[BaseBot]] = {}

# ── List of all known bot modules.  Add your new module path here. ────────────
_BOT_MODULES = [
    "app.automation.linkedin_bot",
    "app.automation.dice_bot",
    # "app.automation.indeed_bot",      # uncomment when ready
    # "app.automation.glassdoor_bot",
    # "app.automation.ziprecruiter_bot",
]

_loaded = False


# ── Public API ────────────────────────────────────────────────────────────────

def register(bot_class: type[BaseBot]) -> type[BaseBot]:
    """Register a bot class under its PLATFORM_NAME.

    Can be used as a plain function call or as a class decorator::

        @registry.register
        class IndeedBot(BaseBot):
            PLATFORM_NAME = "indeed"
            ...
    """
    name = bot_class.PLATFORM_NAME
    if not name:
        raise ValueError(f"{bot_class.__name__} must define a non-empty PLATFORM_NAME.")
    _REGISTRY[name] = bot_class
    logger.debug("Registered bot: %s → %s", name, bot_class.__name__)
    return bot_class


def get_bot_class(platform_name: str) -> type[BaseBot] | None:
    """Return the bot class registered for platform_name, or None."""
    _ensure_loaded()
    return _REGISTRY.get(platform_name.lower())


def registered_platforms() -> list[dict]:
    """Return metadata dicts for every registered platform, sorted by label.

    Each dict has keys: name, label, url, credential_fields.
    """
    _ensure_loaded()
    return sorted(
        [
            {
                "name": cls.PLATFORM_NAME,
                "label": cls.PLATFORM_LABEL,
                "url": cls.PLATFORM_URL,
                "credential_fields": cls.CREDENTIAL_FIELDS,
            }
            for cls in _REGISTRY.values()
        ],
        key=lambda p: p["label"],
    )


def platform_labels() -> list[str]:
    """Convenience: return a sorted list of PLATFORM_LABEL strings."""
    return [p["label"] for p in registered_platforms()]


# ── Lazy loader ───────────────────────────────────────────────────────────────

def _ensure_loaded() -> None:
    """Import all bot modules so they self-register.

    Only runs once per process thanks to the _loaded guard.
    Called lazily inside get_bot_class() / registered_platforms() to avoid
    circular-import issues at module initialisation time.
    """
    global _loaded
    if _loaded:
        return
    _loaded = True
    logger.info("Loading bot modules: %s", _BOT_MODULES)
    for module_path in _BOT_MODULES:
        try:
            importlib.import_module(module_path)
            logger.debug("  Loaded: %s", module_path)
        except ImportError as exc:
            logger.warning("Could not load bot module %s: %s", module_path, exc)
    logger.info(
        "Registry ready \u2014 %d platform(s): %s",
        len(_REGISTRY),
        list(_REGISTRY.keys()),
    )
