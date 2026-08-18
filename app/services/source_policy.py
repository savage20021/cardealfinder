"""Per-source pacing: how often each website may be scraped.

Most sources run on every scan. Facebook is the exception — it's the only
source tied to a logged-in account, so hammering it risks the account
rather than just a temporary block. It therefore gets:

  * a longer minimum interval (default 4h)
  * random jitter so runs aren't clockwork-regular (a strong bot signal)
  * overnight quiet hours, because nobody browses Marketplace at 4am

A manual "Run scan now" bypasses all of it — if you explicitly ask, you
get the scan.

Next-run times are persisted in data/state.json so pacing survives a
restart (otherwise restarting the app would reset the throttle and defeat
the whole point).
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.scrapers import SCRAPER_CLASSES

logger = logging.getLogger(__name__)


@dataclass
class SourcePolicy:
    min_interval_hours: float = 0.0
    jitter_minutes: int = 0
    quiet_hours: tuple[int, int] | None = None


def parse_quiet_hours(raw: str | None) -> tuple[int, int] | None:
    """'22-7' -> (22, 7). Empty/invalid -> None (never quiet)."""
    if not raw or "-" not in raw:
        return None
    start_s, _, end_s = raw.partition("-")
    try:
        start, end = int(start_s.strip()), int(end_s.strip())
    except ValueError:
        logger.warning("Invalid quiet-hours value %r — ignoring", raw)
        return None
    if not (0 <= start <= 23 and 0 <= end <= 23) or start == end:
        return None
    return start, end


def in_quiet_hours(now_local: datetime, window: tuple[int, int] | None) -> bool:
    if window is None:
        return False
    start, end = window
    hour = now_local.hour
    if start < end:  # e.g. 1-5
        return start <= hour < end
    return hour >= start or hour < end  # wraps midnight, e.g. 22-7


def policy_for(name: str) -> SourcePolicy:
    """Effective pacing for a source: adapter defaults, with .env overrides
    for Facebook (the one users realistically want to tune)."""
    cls = SCRAPER_CLASSES.get(name)
    policy = SourcePolicy(
        min_interval_hours=float(getattr(cls, "min_interval_hours", 0.0)),
        jitter_minutes=int(getattr(cls, "interval_jitter_minutes", 0)),
        quiet_hours=getattr(cls, "quiet_hours", None),
    )
    if name == "facebook":
        settings = get_settings()
        policy.min_interval_hours = settings.facebook_min_interval_hours
        policy.jitter_minutes = settings.facebook_jitter_minutes
        policy.quiet_hours = parse_quiet_hours(settings.facebook_quiet_hours)
    return policy


def is_source_due(
    name: str,
    next_runs: dict[str, str],
    now: datetime | None = None,
    force: bool = False,
) -> tuple[bool, str]:
    """Should `name` run in this scan? Returns (due, reason-if-not)."""
    if force:
        return True, ""
    policy = policy_for(name)
    now = now or datetime.now(timezone.utc)
    now_local = now.astimezone()

    if in_quiet_hours(now_local, policy.quiet_hours):
        assert policy.quiet_hours is not None
        return False, (
            f"quiet hours {policy.quiet_hours[0]:02d}:00-"
            f"{policy.quiet_hours[1]:02d}:00"
        )

    if policy.min_interval_hours <= 0:
        return True, ""

    raw_next = next_runs.get(name)
    if not raw_next:
        return True, ""
    try:
        next_run = datetime.fromisoformat(raw_next)
    except ValueError:
        return True, ""
    if next_run.tzinfo is None:
        next_run = next_run.replace(tzinfo=timezone.utc)
    if now >= next_run:
        return True, ""
    mins = int((next_run - now).total_seconds() // 60)
    return False, f"throttled, next run in ~{mins} min"


def schedule_next(
    name: str, next_runs: dict[str, str], now: datetime | None = None
) -> None:
    """Record when `name` may run again (mutates `next_runs` in place)."""
    policy = policy_for(name)
    if policy.min_interval_hours <= 0:
        next_runs.pop(name, None)
        return
    now = now or datetime.now(timezone.utc)
    jitter = random.uniform(-policy.jitter_minutes, policy.jitter_minutes)
    delay = timedelta(hours=policy.min_interval_hours, minutes=jitter)
    # Never schedule backwards, however the jitter lands.
    next_runs[name] = (now + max(delay, timedelta(minutes=15))).isoformat()
