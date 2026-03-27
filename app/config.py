"""
app/config.py — Central configuration following 12-Factor App principles.

All configuration is read from environment variables (or a .env file).
No secrets are ever hard-coded.  Default values are safe for development.
"""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ──────────────────────────────────────────────────────────────────
    app_name: str = Field(default="JobSeeker Genie")
    debug: bool = Field(default=False)
    log_level: str = Field(default="INFO")

    # ── OpenAI ───────────────────────────────────────────────────────────────
    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-4o-mini")

    # ── LinkedIn ─────────────────────────────────────────────────────────────
    linkedin_email: str = Field(default="")
    linkedin_password: str = Field(default="")

    # ── Dice ─────────────────────────────────────────────────────────────────
    dice_email: str = Field(default="")
    dice_password: str = Field(default="")

    # ── Playwright ───────────────────────────────────────────────────────────
    playwright_headless: bool = Field(default=True)
    playwright_slow_mo: int = Field(default=0)

    # ── Polling ──────────────────────────────────────────────────────────────
    poll_interval_minutes: int = Field(default=60, ge=1)

    # ── Storage ──────────────────────────────────────────────────────────────
    upload_dir: str = Field(default="uploads")

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, v: str) -> str:
        return v.upper()


# Singleton — import this wherever settings are needed
settings = Settings()
