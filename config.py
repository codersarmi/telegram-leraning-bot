"""Application configuration loaded from environment variables.

The bot deliberately keeps secrets out of source control. Copy `.env.example`
to `.env` for local development or set the same variables in the hosting
provider's secret/environment-variable panel.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigurationError(RuntimeError):
    """Raised when a required environment variable is missing or malformed."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigurationError(f"Missing required environment variable: {name}")
    return value


def _optional_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings."""

    bot_token: str
    admin_telegram_id: int
    storage_channel_id: int
    supabase_url: str
    supabase_key: str
    passing_score_percent: int = 70
    max_video_bytes: int = 2_000_000_000
    public_url: str = ""
    webhook_secret: str = ""
    port: int = 10000
    log_level: str = "INFO"

    @property
    def use_webhook(self) -> bool:
        return bool(self.public_url and self.webhook_secret)


def load_settings() -> Settings:
    """Load, normalize, and validate the process environment."""

    admin_id = _optional_int("ADMIN_TELEGRAM_ID", 0)
    storage_id = _optional_int("STORAGE_CHANNEL_ID", 0)
    if admin_id <= 0:
        raise ConfigurationError("ADMIN_TELEGRAM_ID must be a positive Telegram user ID")
    if storage_id == 0:
        raise ConfigurationError("STORAGE_CHANNEL_ID must be set to the private storage channel ID")

    passing = _optional_int("PASSING_SCORE_PERCENT", 70)
    if not 0 < passing <= 100:
        raise ConfigurationError("PASSING_SCORE_PERCENT must be between 1 and 100")

    public_url = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    webhook_secret = os.getenv("WEBHOOK_SECRET", "").strip()
    if bool(public_url) != bool(webhook_secret):
        raise ConfigurationError("PUBLIC_URL and WEBHOOK_SECRET must be set together")

    return Settings(
        bot_token=_required("BOT_TOKEN"),
        admin_telegram_id=admin_id,
        storage_channel_id=storage_id,
        supabase_url=_required("SUPABASE_URL"),
        supabase_key=_required("SUPABASE_KEY"),
        passing_score_percent=passing,
        max_video_bytes=_optional_int("MAX_VIDEO_BYTES", 2_000_000_000),
        public_url=public_url,
        webhook_secret=webhook_secret,
        port=_optional_int("PORT", 10000),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
