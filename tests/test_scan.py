"""End-to-end pipeline test using the demo scraper (no network)."""

import pytest

from app.database import Repository, get_session
from app.models import SearchCriteria
from app.services.scan import run_scan


@pytest.mark.asyncio
async def test_full_scan_pipeline():
    with get_session() as session:
        repo = Repository(session)
        search_id = repo.save_search(
            SearchCriteria(
                name="e2e hilux",
                make="Toyota",
                model="Hilux",
                price_min=15_000,
                price_max=45_000,
                sources=["demo"],  # never touch real websites in tests
            )
        )

    summary = await run_scan(trigger="test")
    assert summary.listings_found > 0
    assert summary.source_stats.get("demo", 0) > 0
    assert summary.new_matches >= 2  # both demo Hiluxes fit the criteria

    with get_session() as session:
        repo = Repository(session)
        matches = repo.recent_matches(50, search_id=search_id)
        assert len(matches) >= 2
        # Ranked scoring must have run
        assert all(m.deal_score is not None for m in matches)

    # Second scan: same listings -> duplicates -> no new matches
    summary2 = await run_scan(trigger="test")
    assert summary2.new_matches == 0
