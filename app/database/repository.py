"""Repository: all database reads/writes, including duplicate detection.

Change detection rules (see `upsert_listing`):
  * unseen uid                         -> "new"
  * price dropped >= configured %      -> "price_drop"
  * content hash changed significantly -> "updated"
  * otherwise                          -> "unchanged"  (never re-notified)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database.orm import (
    ListingRow,
    MatchRow,
    PriceHistoryRow,
    ScanLogRow,
    SearchRow,
    utcnow,
)
from app.models import Listing, SearchCriteria


@dataclass
class UpsertResult:
    row: ListingRow
    change: str  # new | price_drop | updated | unchanged
    old_price: int | None = None


def _dump(model) -> dict:
    """Pydantic -> JSON-safe dict (datetimes become ISO strings)."""
    return json.loads(model.model_dump_json())


class Repository:
    """Thin wrapper over a SQLAlchemy session with domain-aware helpers."""

    def __init__(self, session: Session):
        self.session = session

    # ------------------------------------------------------------------ #
    # Searches
    # ------------------------------------------------------------------ #

    def list_searches(self, enabled_only: bool = False) -> list[SearchCriteria]:
        stmt = select(SearchRow).order_by(SearchRow.id)
        if enabled_only:
            stmt = stmt.where(SearchRow.enabled.is_(True))
        out = []
        for row in self.session.scalars(stmt):
            crit = SearchCriteria(**row.criteria)
            crit.id = row.id
            crit.name = row.name
            crit.enabled = row.enabled
            out.append(crit)
        return out

    def get_search(self, search_id: int) -> SearchCriteria | None:
        row = self.session.get(SearchRow, search_id)
        if row is None:
            return None
        crit = SearchCriteria(**row.criteria)
        crit.id = row.id
        crit.name = row.name
        crit.enabled = row.enabled
        return crit

    def save_search(self, criteria: SearchCriteria) -> int:
        """Insert or update; returns the search id."""
        if criteria.id is not None:
            row = self.session.get(SearchRow, criteria.id)
            if row is None:
                raise ValueError(f"Search {criteria.id} not found")
        else:
            row = SearchRow()
            self.session.add(row)
        row.name = criteria.name
        row.enabled = criteria.enabled
        row.criteria = _dump(criteria)
        self.session.flush()
        return row.id

    def delete_search(self, search_id: int) -> bool:
        row = self.session.get(SearchRow, search_id)
        if row is None:
            return False
        self.session.delete(row)
        return True

    # ------------------------------------------------------------------ #
    # Listings + duplicate detection
    # ------------------------------------------------------------------ #

    def upsert_listing(self, listing: Listing) -> UpsertResult:
        settings = get_settings()
        row = self.session.scalar(
            select(ListingRow).where(ListingRow.uid == listing.uid)
        )
        now = utcnow()

        if row is None:
            row = ListingRow(
                uid=listing.uid,
                source=listing.source,
                url=listing.url,
                title=listing.title,
                price=listing.price,
                odometer_km=listing.odometer_km,
                year=listing.year,
                location=listing.location,
                state=listing.state,
                seller_type=listing.seller_type.value,
                content_hash=listing.content_hash,
                data=_dump(listing),
                first_seen=now,
                last_seen=now,
            )
            self.session.add(row)
            self.session.flush()
            self.session.add(
                PriceHistoryRow(listing_id=row.id, price=listing.price)
            )
            self.session.flush()
            return UpsertResult(row=row, change="new")

        # Seen before — figure out what (if anything) changed.
        old_price = row.price
        change = "unchanged"

        if (
            listing.price is not None
            and old_price is not None
            and listing.price < old_price
        ):
            drop_pct = (old_price - listing.price) / old_price * 100
            if drop_pct >= settings.price_drop_notify_percent:
                change = "price_drop"
        if change == "unchanged" and row.content_hash != listing.content_hash:
            change = "updated"

        if listing.price != old_price:
            self.session.add(
                PriceHistoryRow(listing_id=row.id, price=listing.price)
            )

        row.url = listing.url
        row.title = listing.title
        row.price = listing.price
        row.odometer_km = listing.odometer_km
        row.year = listing.year
        row.location = listing.location
        row.state = listing.state
        row.seller_type = listing.seller_type.value
        row.content_hash = listing.content_hash
        row.data = _dump(listing)
        row.last_seen = now
        self.session.flush()
        return UpsertResult(row=row, change=change, old_price=old_price)

    def price_history(self, listing_id: int) -> list[PriceHistoryRow]:
        return list(
            self.session.scalars(
                select(PriceHistoryRow)
                .where(PriceHistoryRow.listing_id == listing_id)
                .order_by(PriceHistoryRow.seen_at)
            )
        )

    def comparable_prices(
        self, make: str | None, model: str | None, year: int | None,
        year_spread: int = 2,
    ) -> list[int]:
        """Prices of previously-seen comparable listings (for deal scoring)."""
        if not make or not model:
            return []
        prices: list[int] = []
        stmt = select(ListingRow).where(ListingRow.price.isnot(None))
        for row in self.session.scalars(stmt):
            d = row.data or {}
            if (d.get("make") or "").lower() != make.lower():
                continue
            if (d.get("model") or "").lower() != model.lower():
                continue
            if year and row.year and abs(row.year - year) > year_spread:
                continue
            prices.append(row.price)
        return prices

    # ------------------------------------------------------------------ #
    # Matches
    # ------------------------------------------------------------------ #

    def record_match(
        self,
        listing_row: ListingRow,
        search_id: int,
        match_type: str,
        deal_score: float | None,
        reasons: list[str],
    ) -> MatchRow | None:
        """Create or refresh a match. Returns the row if it should trigger a
        notification (new match, or re-triggered by price drop), else None."""
        existing = self.session.scalar(
            select(MatchRow).where(
                MatchRow.listing_id == listing_row.id,
                MatchRow.search_id == search_id,
            )
        )
        if existing is None:
            match = MatchRow(
                listing_id=listing_row.id,
                search_id=search_id,
                match_type=match_type,
                deal_score=deal_score,
                reasons=reasons,
            )
            self.session.add(match)
            self.session.flush()
            return match

        # Already matched before: only re-notify on price drops / updates.
        if match_type in ("price_drop", "updated"):
            existing.match_type = match_type
            existing.deal_score = deal_score
            existing.reasons = reasons
            existing.matched_at = utcnow()
            existing.notified_at = None
            return existing if match_type == "price_drop" else None
        return None

    def existing_match_pairs(self) -> set[tuple[int, int]]:
        """Every (listing_id, search_id) that has already been evaluated.

        Loaded once per scan so an unchanged listing can still be tested
        against searches it has never been compared with — which is what
        makes widening a filter backfill instead of silently doing nothing.
        """
        rows = self.session.execute(
            select(MatchRow.listing_id, MatchRow.search_id)
        ).all()
        return {(listing_id, search_id) for listing_id, search_id in rows}

    def mark_notified(self, match_ids: list[int]) -> None:
        now = utcnow()
        for mid in match_ids:
            match = self.session.get(MatchRow, mid)
            if match is not None:
                match.notified_at = now

    def recent_matches(
        self, limit: int = 100, search_id: int | None = None
    ) -> list[MatchRow]:
        stmt = (
            select(MatchRow)
            .options(joinedload(MatchRow.listing), joinedload(MatchRow.search))
            .order_by(desc(MatchRow.matched_at))
            .limit(limit)
        )
        if search_id is not None:
            stmt = stmt.where(MatchRow.search_id == search_id)
        return list(self.session.scalars(stmt))

    def match_count(self, search_id: int | None = None) -> int:
        stmt = select(MatchRow)
        if search_id is not None:
            stmt = stmt.where(MatchRow.search_id == search_id)
        return len(list(self.session.scalars(stmt)))

    def set_favourite(self, match_id: int, favourite: bool) -> None:
        match = self.session.get(MatchRow, match_id)
        if match is not None:
            match.favourite = favourite

    # ------------------------------------------------------------------ #
    # Scan logs
    # ------------------------------------------------------------------ #

    def start_scan_log(self, trigger: str = "scheduled") -> int:
        log = ScanLogRow(trigger=trigger)
        self.session.add(log)
        self.session.flush()
        return log.id

    def finish_scan_log(
        self,
        log_id: int,
        status: str,
        listings_found: int,
        new_matches: int,
        source_stats: dict,
        errors: list[str],
    ) -> None:
        log = self.session.get(ScanLogRow, log_id)
        if log is None:
            return
        log.finished_at = datetime.now(timezone.utc)
        log.status = status
        log.listings_found = listings_found
        log.new_matches = new_matches
        log.source_stats = source_stats
        log.errors = errors

    def recent_scan_logs(self, limit: int = 20) -> list[ScanLogRow]:
        return list(
            self.session.scalars(
                select(ScanLogRow)
                .order_by(desc(ScanLogRow.started_at))
                .limit(limit)
            )
        )

    def last_scan(self) -> ScanLogRow | None:
        return self.session.scalar(
            select(ScanLogRow).order_by(desc(ScanLogRow.started_at)).limit(1)
        )
