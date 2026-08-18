"""Application configuration loaded from environment variables / .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """All runtime configuration. Every field can be set via environment
    variable (upper-cased field name) or a `.env` file in the project root."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- General ---
    app_name: str = "Car Deal Finder"
    debug: bool = False
    log_level: str = "INFO"
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'cardealfinder.db'}"

    # --- Web ---
    host: str = "127.0.0.1"
    port: int = 8321

    # --- Scheduler ---
    scan_interval_hours: float = 24.0  # 1, 6, 12, 24 ... (0 disables)
    scan_cron: str | None = None  # optional cron expression, overrides interval

    # --- Scraping behaviour ---
    request_timeout_seconds: float = 30.0
    min_delay_seconds: float = 2.0   # random delay range between requests
    max_delay_seconds: float = 6.0
    max_retries: int = 3
    max_pages_per_site: int = 3      # pagination depth per scan
    respect_robots_txt: bool = True
    headless_browser: bool = True

    # --- Facebook pacing ---------------------------------------------- #
    # Facebook is the only source tied to a login, so it's the only one
    # where scraping too eagerly can cost you an account. It runs on its own
    # slower, jittered schedule and sleeps overnight; the other sites stay
    # on the main scan interval. Manual "Run scan now" ignores both.
    facebook_min_interval_hours: float = 4.0
    facebook_jitter_minutes: int = 60
    # Local-time window to skip, "start-end" (24h). Empty disables.
    facebook_quiet_hours: str = "22-7"

    # --- Notifications: Email ---
    email_enabled: bool = False
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""  # comma-separated recipients

    # --- Notifications: Telegram ---
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- Matching ---
    fuzzy_match_threshold: int = 82  # rapidfuzz partial ratio 0-100
    price_drop_notify_percent: float = 3.0  # notify when price drops by >= this %


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor so every module shares one instance."""
    return Settings()
