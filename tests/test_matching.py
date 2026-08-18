"""Matching engine tests: every filter type, fuzzy matching, keywords."""

from app.models import SearchCriteria
from app.services.matching import match_listing
from tests.conftest import make_listing


def crit(**kw) -> SearchCriteria:
    return SearchCriteria(name="test", **kw)


def test_empty_criteria_matches_everything():
    assert match_listing(make_listing(), crit()).matched


def test_make_model_exact():
    c = crit(make="Toyota", model="Hilux")
    assert match_listing(make_listing(), c).matched
    assert not match_listing(make_listing(make="Ford", model="Ranger",
                                          title="2019 Ford Ranger XLT"), c).matched


def test_fuzzy_model_name():
    # "Land Cruiser" listed, user typed "Landcruiser"
    listing = make_listing(
        title="2018 Toyota Land Cruiser GXL", model="Land Cruiser"
    )
    assert match_listing(listing, crit(make="Toyota",
                                       model="Landcruiser")).matched


def test_year_range():
    c = crit(year_min=2018, year_max=2024)
    assert match_listing(make_listing(year=2019), c).matched
    assert not match_listing(make_listing(year=2016), c).matched
    assert not match_listing(make_listing(year=2025), c).matched
    assert not match_listing(make_listing(year=None), c).matched


def test_price_range():
    c = crit(price_min=15_000, price_max=30_000)
    assert match_listing(make_listing(price=24_900), c).matched
    assert not match_listing(make_listing(price=42_990), c).matched
    assert not match_listing(make_listing(price=9_000), c).matched
    assert not match_listing(make_listing(price=None), c).matched


def test_odometer_max():
    c = crit(odometer_max=120_000)
    assert match_listing(make_listing(odometer_km=88_000), c).matched
    assert not match_listing(make_listing(odometer_km=150_000), c).matched
    # Unknown km is kept (benefit of the doubt)
    assert match_listing(make_listing(odometer_km=None), c).matched


def test_transmission_and_fuel():
    c = crit(transmission="automatic", fuel_type="diesel")
    assert match_listing(make_listing(), c).matched
    assert not match_listing(make_listing(transmission="manual"), c).matched
    assert not match_listing(make_listing(fuel_type="petrol"), c).matched
    # Unknown values are not rejected
    assert match_listing(
        make_listing(transmission="unknown", fuel_type="unknown"), c
    ).matched


def test_seller_filter():
    private_only = crit(seller_filter="private")
    assert match_listing(make_listing(), private_only).matched
    assert not match_listing(
        make_listing(seller_type="dealer"), private_only
    ).matched


def test_state_filter():
    c = crit(states=["NSW"])
    assert match_listing(make_listing(), c).matched
    assert not match_listing(make_listing(state="VIC"), c).matched
    # Unknown state passes
    assert match_listing(make_listing(state=None), c).matched


def test_include_exclude_keywords():
    c = crit(include_keywords=["bullbar", "tow bar"],
             exclude_keywords=["hail damage"])
    assert match_listing(make_listing(), c).matched
    assert not match_listing(
        make_listing(description="Has bullbar and tow bar but hail damage"),
        c,
    ).matched
    assert not match_listing(
        make_listing(description="Nice clean car"), c
    ).matched


def test_csv_string_keywords_from_web_form():
    c = SearchCriteria(name="t", include_keywords="bullbar, tow bar")
    assert c.include_keywords == ["bullbar", "tow bar"]


def test_reasons_are_reported():
    c = crit(make="Toyota", model="Hilux", price_min=20_000,
             price_max=50_000, include_keywords=["bullbar"])
    result = match_listing(make_listing(), c)
    assert result.matched
    joined = " ".join(result.reasons).lower()
    assert "toyota" in joined and "bullbar" in joined
