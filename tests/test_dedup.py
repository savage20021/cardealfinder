"""Duplicate / change detection tests against a real (temp) database."""

from tests.conftest import make_listing


def test_first_sight_is_new(repo):
    result = repo.upsert_listing(make_listing(source_listing_id="dedup-1"))
    assert result.change == "new"


def test_same_listing_again_is_unchanged(repo):
    listing = make_listing(source_listing_id="dedup-2")
    repo.upsert_listing(listing)
    assert repo.upsert_listing(listing).change == "unchanged"


def test_price_drop_detected(repo):
    listing = make_listing(source_listing_id="dedup-3", price=30_000)
    repo.upsert_listing(listing)
    dropped = make_listing(source_listing_id="dedup-3", price=27_000)
    result = repo.upsert_listing(dropped)
    assert result.change == "price_drop"
    assert result.old_price == 30_000


def test_tiny_price_drop_ignored(repo):
    listing = make_listing(source_listing_id="dedup-4", price=30_000)
    repo.upsert_listing(listing)
    # 0.3% drop is below the notify threshold; description unchanged
    result = repo.upsert_listing(
        make_listing(source_listing_id="dedup-4", price=29_900)
    )
    assert result.change == "updated"  # hash changed via price, not a "drop"


def test_description_change_is_update(repo):
    listing = make_listing(source_listing_id="dedup-5")
    repo.upsert_listing(listing)
    changed = make_listing(
        source_listing_id="dedup-5",
        description="Price reduced! Now with new tyres and roadworthy.",
    )
    assert repo.upsert_listing(changed).change == "updated"


def test_price_history_recorded(repo):
    listing = make_listing(source_listing_id="dedup-6", price=30_000)
    row = repo.upsert_listing(listing).row
    repo.upsert_listing(
        make_listing(source_listing_id="dedup-6", price=28_000)
    )
    history = repo.price_history(row.id)
    assert [h.price for h in history] == [30_000, 28_000]


def test_match_notify_once(repo):
    row = repo.upsert_listing(
        make_listing(source_listing_id="dedup-7")
    ).row
    from app.models import SearchCriteria

    # enabled=False so the e2e scan test never picks this search up
    search_id = repo.save_search(SearchCriteria(name="hilux", enabled=False))
    first = repo.record_match(row, search_id, "new", 7.5, ["match"])
    assert first is not None
    # Second "new" for the same pair must not re-notify
    again = repo.record_match(row, search_id, "new", 7.5, ["match"])
    assert again is None
    # But a price drop re-triggers
    drop = repo.record_match(row, search_id, "price_drop", 8.0, ["drop"])
    assert drop is not None
