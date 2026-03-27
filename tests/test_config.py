"""
tests/test_config.py — Verify Settings loads correctly from environment variables.
"""

import pytest


def test_settings_defaults():
    """Settings should load with safe default values."""
    from app.config import Settings

    # Create a clean instance with no env file to verify defaults
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.app_name == "JobSeeker Genie"
    assert s.debug is False
    assert s.log_level == "INFO"
    assert s.openai_model == "gpt-4o-mini"
    assert s.poll_interval_minutes == 60
    assert s.playwright_headless is True


def test_log_level_normalized():
    """log_level should always be uppercase."""
    from app.config import Settings

    s = Settings(_env_file=None, log_level="debug")  # type: ignore[call-arg]
    assert s.log_level == "DEBUG"


def test_poll_interval_minimum():
    """poll_interval_minutes must be >= 1."""
    from app.config import Settings
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, poll_interval_minutes=0)  # type: ignore[call-arg]
