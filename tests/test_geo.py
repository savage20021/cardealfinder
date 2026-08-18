"""Geo tests — skipped automatically if the postcode dataset isn't
downloaded (run `python scripts/download_postcodes.py`)."""

import pytest

from app.services import geo

needs_dataset = pytest.mark.skipif(
    not geo.POSTCODES_CSV.exists(),
    reason="postcode dataset not downloaded",
)


@needs_dataset
def test_distance_between_postcodes():
    dist = geo.distance_between_postcodes("2300", "2000")  # Newcastle-Sydney
    assert dist is not None
    assert 90 < dist < 140


@needs_dataset
def test_within_radius():
    assert geo.within_radius("2150", "2000", 100)       # Parramatta, ~20 km
    assert not geo.within_radius("2300", "2000", 100)   # Newcastle, ~115 km


def test_within_radius_benefit_of_the_doubt():
    # Unknown/missing postcodes must never reject a listing.
    assert geo.within_radius(None, "2000", 100)
    assert geo.within_radius("2150", None, 100)
    assert geo.within_radius("0000", "2000", 100)


@needs_dataset
def test_resolve_postcode_from_suburb():
    # Facebook Marketplace style: "Suburb, STATE" and no postcode
    assert geo.resolve_postcode(None, "Parramatta, NSW", "NSW") is not None
    assert geo.resolve_postcode(None, "Newcastle", "NSW").startswith("2")
    # Explicit postcode always wins
    assert geo.resolve_postcode("2000", "Parramatta", "NSW") == "2000"
    # Unresolvable stays None
    assert geo.resolve_postcode(None, "Nowhereville Fake", None) is None
