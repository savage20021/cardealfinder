"""Deal score tests."""

from tests.conftest import make_listing

from app.services.scoring import score_listing


def test_score_in_range():
    score = score_listing(make_listing())
    assert 0.0 <= score.score <= 10.0


def test_below_market_boosts_score():
    listing = make_listing(price=24_900)
    comparables = [27_500, 28_000, 27_000, 29_000]
    scored = score_listing(listing, comparable_prices=comparables)
    baseline = score_listing(listing, comparable_prices=None)
    assert scored.score > baseline.score
    assert scored.market_value == 27_750
    assert any("below" in r.lower() for r in scored.reasons)


def test_condition_keywords_boost():
    plain = score_listing(make_listing(description="A car."))
    good = score_listing(make_listing(
        description="One owner, full service history, no accidents."
    ))
    assert good.score > plain.score


def test_negative_keywords_hurt():
    plain = score_listing(make_listing(description="A car."))
    bad = score_listing(make_listing(
        description="Repairable write off, hail damage, not running."
    ))
    assert bad.score < plain.score


def test_low_kms_for_age_boost():
    high = score_listing(make_listing(year=2019, odometer_km=200_000,
                                      description="x"))
    low = score_listing(make_listing(year=2019, odometer_km=40_000,
                                     description="x"))
    assert low.score > high.score
