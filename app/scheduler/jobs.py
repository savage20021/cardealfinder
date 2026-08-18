"""Scheduling: run scans on an interval (1 / 6 / 12 / 24 hours) or a cron
expression. Runs inside the FastAPI event loop via AsyncIOScheduler."""

from __future__ import annotations

import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import get_settings
from app.services import state as state_service
from app.services.scan import run_scan

logger = logging.getLogger(__name__)

JOB_ID = "scheduled-scan"
_scheduler: AsyncIOScheduler | None = None


async def _scan_job() -> None:
    logger.info("Scheduled scan starting")
    await run_scan(trigger="scheduled")


def _build_trigger() -> IntervalTrigger | CronTrigger | None:
    settings = get_settings()
    if settings.scan_cron:
        try:
            return CronTrigger.from_crontab(settings.scan_cron)
        except ValueError:
            logger.error("Invalid SCAN_CRON %r — falling back to interval",
                         settings.scan_cron)
    hours = state_service.load_state().effective_interval_hours()
    if hours <= 0:
        return None  # scheduling disabled
    return IntervalTrigger(hours=hours)


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = AsyncIOScheduler(timezone="Australia/Sydney")
    trigger = _build_trigger()
    if trigger is not None:
        _scheduler.add_job(
            _scan_job, trigger, id=JOB_ID,
            max_instances=1, coalesce=True, misfire_grace_time=3600,
        )
        logger.info("Scheduled scans enabled: %s", trigger)
    else:
        logger.info("Scheduled scans disabled (interval <= 0)")
    _scheduler.start()


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def reschedule() -> None:
    """Apply a changed interval without restarting the app."""
    if _scheduler is None:
        return
    if _scheduler.get_job(JOB_ID):
        _scheduler.remove_job(JOB_ID)
    trigger = _build_trigger()
    if trigger is not None:
        _scheduler.add_job(
            _scan_job, trigger, id=JOB_ID,
            max_instances=1, coalesce=True, misfire_grace_time=3600,
        )
        logger.info("Rescheduled scans: %s", trigger)


def get_next_run_time() -> datetime | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job(JOB_ID)
    return job.next_run_time if job else None
