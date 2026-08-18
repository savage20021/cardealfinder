"""Runtime state the user edits from the dashboard (as opposed to `.env`
which needs a restart): which scrapers are enabled, scan interval, and
notification channel toggles. Persisted as JSON in data/state.json."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import BASE_DIR, get_settings
from app.scrapers import SCRAPER_CLASSES

STATE_FILE = BASE_DIR / "data" / "state.json"
_lock = threading.Lock()


class RuntimeState(BaseModel):
    enabled_sources: dict[str, bool] = Field(default_factory=dict)
    scan_interval_hours: float | None = None  # None -> use .env value
    email_enabled: bool | None = None         # None -> use .env value
    telegram_enabled: bool | None = None
    #: earliest next run per throttled source (ISO timestamps), so pacing
    #: survives an app restart — see app/services/source_policy.py
    next_source_run: dict[str, str] = Field(default_factory=dict)

    def source_enabled(self, name: str) -> bool:
        if name in self.enabled_sources:
            return self.enabled_sources[name]
        cls = SCRAPER_CLASSES.get(name)
        return bool(cls and cls.enabled_by_default)

    def effective_interval_hours(self) -> float:
        if self.scan_interval_hours is not None:
            return self.scan_interval_hours
        return get_settings().scan_interval_hours

    def email_on(self) -> bool:
        if self.email_enabled is not None:
            return self.email_enabled
        return get_settings().email_enabled

    def telegram_on(self) -> bool:
        if self.telegram_enabled is not None:
            return self.telegram_enabled
        return get_settings().telegram_enabled


def load_state() -> RuntimeState:
    with _lock:
        if STATE_FILE.exists():
            try:
                return RuntimeState(**json.loads(STATE_FILE.read_text()))
            except (json.JSONDecodeError, ValueError):
                pass
        return RuntimeState()


def save_state(state: RuntimeState) -> None:
    with _lock:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        Path(STATE_FILE).write_text(state.model_dump_json(indent=2))
