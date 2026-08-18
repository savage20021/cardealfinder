"""Widening a search must surface cars already in the database.

Previously the scan skipped any listing whose details hadn't changed, so
loosening a filter silently did nothing until the listing changed or was
relisted. These tests pin down the fix — and, just as importantly, that it
doesn't re-notify things you've already been told about.
"""

import pytest

from app.database import Repository, get_session
from app.models import SearchCriteria
from app.services.scan import run_scan
from tests.conftest import make_listing


def _seed_search(**kwargs) -> int:
    criteria = SearchCriteria(name="backfill test", sources=["demo"], **kwargs)
    with get_session() as session:
        return Repository(session).save_search(criteria)


def _disable_all_searches() -> None:
    with get_session() as session:
        repo = Repository(session)
        for criteria in repo.list_searches():
            criteria.enabled = False
            repo.save_search(criteria)


def _set_enabled(search_id: int, enabled: bool, **changes) -> None:
    with get_session() as session:
        repo = Repository(session)
        criteria = repo.get_search(search_id)
        criteria.enabled = enabled
        for key, value in changes.items():
            setattr(criteria, key, value)
        repo.save_search(criteria)


@pytest.fixture(autouse=True)
def isolate_searches():
    """Other test modules leave searches behind; keep scans deterministic."""
    _disable_all_searches()
    yield
    _disable_all_searches()


@pytest.mark.asyncio
async def test_widening_a_search_backfills_stored_listings():
    # The demo Hiluxes sit at $39,500-$42,990. Start too cheap to match.
    search_id = _seed_search(make="Toyota", model="Hilux", price_max=20_000)

    first = await run_scan(trigger="test")
    assert first.listings_found > 0
    assert first.new_matches == 0, "nothing should match at $20k"

    # Widen the price ceiling. The demo scraper returns the exact same
    # listings, unchanged — the old code skipped them entirely.
    _set_enabled(search_id, True, price_max=50_000)

    second = await run_scan(trigger="test")
    assert second.new_matches > 0, "widening must surface stored listings"

    with get_session() as session:
        matches = Repository(session).recent_matches(50, search_id=search_id)
    assert matches
    # Labelled as newly-qualifying, not as a brand new listing.
    assert all(m.match_type == "backfill" for m in matches)
    assert any(
        "updated search" in " ".join(m.reasons).lower() for m in matches
    )


@pytest.mark.asyncio
async def test_backfilled_matches_are_not_re_notified():
    search_id = _seed_search(make="Toyota", model="Hilux", price_max=20_000)
    await run_scan(trigger="test")

    _set_enabled(search_id, True, price_max=50_000)
    widened = await run_scan(trigger="test")
    assert widened.new_matches > 0

    # Nothing changed since — a third scan must stay quiet.
    _set_enabled(search_id, True)
    third = await run_scan(trigger="test")
    assert third.new_matches == 0


@pytest.mark.asyncio
async def test_narrowing_a_search_does_not_notify():
    search_id = _seed_search(make="Toyota", model="Hilux", price_max=50_000)
    first = await run_scan(trigger="test")
    assert first.new_matches > 0

    _set_enabled(search_id, True, price_max=20_000)
    second = await run_scan(trigger="test")
    assert second.new_matches == 0


@pytest.mark.asyncio
async def test_unmatched_listings_stay_unmatched_across_scans():
    """A stored listing that still doesn't match must not create noise,
    even though it's now re-evaluated every scan."""
    search_id = _seed_search(make="Ford", model="Ranger", price_max=1_000)
    for _ in range(3):
        summary = await run_scan(trigger="test")
        assert summary.new_matches == 0
        _set_enabled(search_id, True)


def test_existing_match_pairs_round_trip():
    with get_session() as session:
        repo = Repository(session)
        row = repo.upsert_listing(
            make_listing(source_listing_id="pairs-1")
        ).row
        search_id = repo.save_search(
            SearchCriteria(name="pairs", enabled=False)
        )
        assert (row.id, search_id) not in repo.existing_match_pairs()

        repo.record_match(row, search_id, "new", 5.0, ["x"])
        assert (row.id, search_id) in repo.existing_match_pairs()
