"""Scan orchestration: the heart of the application.

One scan =
  for each enabled search:
      for each enabled source:
          scrape -> normalize
  upsert every listing (duplicate / price-drop / update detection)
  match changed listings against the search that produced them
  deal-score the matches
  send notifications for anything new or price-dropped
  write a scan log row

Scrapers run concurrently (each rate-limits itself); the database work
is done in one session at the end so a crash can't half-write a scan.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from app.database import Repository, get_session
from app.database.repository import UpsertResult
from app.models import Listing, SearchCriteria
from app.notifications import build_notifiers
from app.notifications.base import MatchNotification
from app.scrapers import SCRAPER_CLASSES
from app.services import source_policy
from app.services import state as state_service
from app.services.matching import match_listing
from app.services.scoring import score_listing

logger = logging.getLogger(__name__)

# Prevent overlapping scans (manual "Run now" during a scheduled run).
_scan_lock = asyncio.Lock()


@dataclass
class ScanSummary:
    listings_found: int = 0
    new_matches: int = 0
    notifications_sent: int = 0
    #: per-source listing count, or a "skipped (...)" note when paced out
    source_stats: dict[str, int | str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    status: str = "success"


async def _scrape_source(
    source_name: str, searches: list[SearchCriteria]
) -> tuple[str, list[tuple[int, Listing]], str | None]:
    """Run every relevant search on one source.

    Returns (source, [(search_id, listing), ...], error_message)."""
    results: list[tuple[int, Listing]] = []
    try:
        scraper_cls = SCRAPER_CLASSES[source_name]
        async with scraper_cls() as scraper:
            for criteria in searches:
                try:
                    found = await scraper.search(criteria)
                except Exception as exc:  # one search failing isn't fatal
                    logger.exception("[%s] search %r failed", source_name,
                                     criteria.name)
                    return source_name, results, f"{source_name}: {exc}"
                results.extend((criteria.id, l) for l in found)
        return source_name, results, None
    except Exception as exc:
        logger.exception("Scraper %s failed to start", source_name)
        return source_name, results, f"{source_name}: {exc}"


async def run_scan(trigger: str = "scheduled") -> ScanSummary:
    """Execute one full scan. Safe to call from the scheduler or the UI."""
    if _scan_lock.locked():
        logger.warning("Scan already running — skipping %s trigger", trigger)
        return ScanSummary(status="skipped",
                           errors=["A scan was already running"])

    async with _scan_lock:
        summary = ScanSummary()
        runtime = state_service.load_state()

        with get_session() as session:
            repo = Repository(session)
            log_id = repo.start_scan_log(trigger)
            searches = repo.list_searches(enabled_only=True)

        if not searches:
            logger.info("No enabled searches — nothing to scan")
            with get_session() as session:
                Repository(session).finish_scan_log(
                    log_id, "success", 0, 0, {}, ["No enabled searches"]
                )
            return summary

        # Group searches by source so each site is visited once per scan.
        by_source: dict[str, list[SearchCriteria]] = {}
        for criteria in searches:
            sources = criteria.sources or [
                name for name in SCRAPER_CLASSES
                if runtime.source_enabled(name)
            ]
            for source in sources:
                if source in SCRAPER_CLASSES and runtime.source_enabled(source):
                    by_source.setdefault(source, []).append(criteria)

        # Apply per-source pacing (Facebook runs slower and sleeps
        # overnight). A manual scan means "go now", so it bypasses this.
        force = trigger == "manual"
        for source in list(by_source):
            due, why = source_policy.is_source_due(
                source, runtime.next_source_run, force=force
            )
            if not due:
                logger.info("Skipping %s: %s", source, why)
                summary.source_stats[source] = f"skipped ({why})"
                del by_source[source]

        if not by_source:
            if summary.source_stats:
                logger.info("All enabled sources are paced out this scan")
            else:
                summary.errors.append("No sources enabled")
                summary.status = "failed"
        else:
            logger.info("Scanning %d source(s) for %d search(es) [%s]",
                        len(by_source), len(searches), trigger)
            gathered = await asyncio.gather(
                *(_scrape_source(name, crits)
                  for name, crits in by_source.items())
            )

            search_map = {c.id: c for c in searches}
            notifications: list[MatchNotification] = []

            # Deduplicate: several searches may surface the same listing.
            # Upsert each unique listing once, then match it against every
            # search that found it.
            unique: dict[str, tuple[Listing, set[int]]] = {}
            for source_name, results, error in gathered:
                summary.source_stats[source_name] = len(
                    {l.uid for _, l in results}
                )
                if error:
                    summary.errors.append(error)
                for search_id, listing in results:
                    entry = unique.setdefault(listing.uid, (listing, set()))
                    entry[1].add(search_id)
                # Start this source's cooldown from when it actually ran.
                source_policy.schedule_next(
                    source_name, runtime.next_source_run
                )
            state_service.save_state(runtime)
            summary.listings_found = len(unique)

            with get_session() as session:
                repo = Repository(session)
                # Which listing/search pairs have already been judged. An
                # unchanged listing still gets tested against any search it
                # hasn't been compared with, so widening a filter backfills
                # cars already in the database instead of doing nothing.
                judged = repo.existing_match_pairs()
                for listing, search_ids in unique.values():
                    change = repo.upsert_listing(listing)
                    for search_id in search_ids:
                        seen_before = (change.row.id, search_id) in judged
                        if change.change == "unchanged" and seen_before:
                            continue  # nothing new to say about this one
                        match_type = change.change
                        if change.change == "unchanged":
                            # Not a new listing — newly *qualifying*, because
                            # the search changed. Labelled so the alert
                            # doesn't imply it was just posted.
                            match_type = "backfill"
                        notif = _process_match(
                            repo, listing, change, search_map[search_id],
                            match_type,
                        )
                        if notif is not None:
                            notifications.append(notif)
                            summary.new_matches += 1

                # Best listings first — bargains sell within hours.
                notifications.sort(
                    key=lambda n: n.deal_score or 0, reverse=True
                )
                sent = await _send_notifications(notifications, runtime)
                summary.notifications_sent = sent
                if sent:
                    repo.mark_notified(
                        [n.match_id for n in notifications[:sent]]
                    )

        # Always close out the log row — including when every source was
        # paced out — so the dashboard never shows a stuck "running" scan.
        if summary.errors:
            scraped_any = any(
                isinstance(v, int) for v in summary.source_stats.values()
            )
            summary.status = "partial" if scraped_any else "failed"
        with get_session() as session:
            Repository(session).finish_scan_log(
                log_id, summary.status, summary.listings_found,
                summary.new_matches, summary.source_stats, summary.errors,
            )

        logger.info(
            "Scan finished: %d listings, %d new matches, %d notified, "
            "status=%s", summary.listings_found, summary.new_matches,
            summary.notifications_sent, summary.status,
        )
        return summary


def _process_match(
    repo: Repository,
    listing: Listing,
    result: "UpsertResult",
    criteria: SearchCriteria,
    match_type: str,
) -> MatchNotification | None:
    """Match one (already upserted) listing against one search; return a
    notification if it warrants one.

    `match_type` is passed in rather than read off `result` because a
    listing can be unchanged yet newly qualifying ("backfill")."""
    match = match_listing(listing, criteria)
    if not match.matched:
        return None

    score = score_listing(
        listing,
        comparable_prices=repo.comparable_prices(
            listing.make, listing.model, listing.year
        ),
    )
    reasons = match.reasons + score.reasons
    if match_type == "price_drop" and result.old_price:
        reasons.insert(
            0,
            f"Price drop: ${result.old_price:,} → ${listing.price:,}",
        )
    elif match_type == "backfill":
        reasons.insert(0, "Newly matches your updated search")

    match_row = repo.record_match(
        result.row, criteria.id, match_type, score.score, reasons
    )
    if match_row is None:
        return None  # already notified for this listing+search

    return MatchNotification(
        match_id=match_row.id,
        listing=listing,
        search_name=criteria.name or criteria.describe(),
        match_type=match_type,
        deal_score=score.score,
        market_value=score.market_value,
        reasons=reasons,
        recipients=criteria.recipients,
    )


async def _send_notifications(
    notifications: list[MatchNotification],
    runtime: "state_service.RuntimeState",
) -> int:
    if not notifications:
        return 0
    notifiers = build_notifiers(runtime)
    if not notifiers:
        logger.info("%d match(es) found but no notification channel enabled",
                    len(notifications))
        return 0
    delivered = 0
    for notifier in notifiers:
        try:
            await notifier.send(notifications)
            delivered = len(notifications)
        except Exception:
            logger.exception("Notifier %s failed", notifier.name)
    return delivered
