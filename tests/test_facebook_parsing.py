"""Facebook tile parsing and URL building.

The AU$ price format broke this once already: 'AU$16,999' didn't match the
price pattern, so it was used as the listing TITLE and every match failed.
"""

from app.models import SearchCriteria
from app.scrapers.facebook import (
    LOCATION_RE,
    PRICE_RE,
    FacebookMarketplaceScraper,
    city_for_postcode,
)


# --- price / location recognition ------------------------------------- #

def test_australian_price_formats_are_recognised():
    for raw in ["AU$16,999", "A$16,999", "$16,999", "AU$3,700", "AU$ 15,500"]:
        assert PRICE_RE.match(raw), raw


def test_titles_are_not_mistaken_for_prices():
    for raw in ["2019 Toyota Corolla", "Toyota Corolla Ascent Sport",
                "Brisbane, QLD"]:
        assert not PRICE_RE.match(raw), raw


def test_location_recognition():
    assert LOCATION_RE.search("Brisbane, QLD")
    assert LOCATION_RE.search("Gold Coast, QLD")
    assert not LOCATION_RE.search("2019 Toyota Corolla")


# --- postcode -> facebook city ---------------------------------------- #

def test_city_for_postcode():
    assert city_for_postcode("4000") == "brisbane"
    assert city_for_postcode("2000") == "sydney"
    assert city_for_postcode("4217") == "goldcoast"
    assert city_for_postcode("2000") == "sydney"
    assert city_for_postcode("3000") == "melbourne"
    assert city_for_postcode("6000") == "perth"


def test_city_for_postcode_handles_unknown_input():
    assert city_for_postcode(None) is None
    assert city_for_postcode("") is None
    assert city_for_postcode("abcd") is None
    assert city_for_postcode("9999") is None


# --- URL building ------------------------------------------------------ #

def _url(**kwargs) -> str:
    criteria = SearchCriteria(name="t", make="Toyota", model="Corolla",
                              **kwargs)
    return FacebookMarketplaceScraper().build_url(criteria)


def test_uses_the_search_endpoint_not_the_category_feed():
    """The category endpoint ignores ?query= and serves a generic feed."""
    url = _url(postcode="4000")
    assert "/marketplace/brisbane/search/" in url
    assert "/category/" not in url


def test_query_and_filters_are_included():
    url = _url(postcode="4000", price_min=15000, price_max=30000,
               radius_km=150)
    assert "query=Toyota+Corolla" in url
    assert "minPrice=15000" in url
    assert "maxPrice=30000" in url
    assert "radius=150" in url
    assert "sortBy=creation_time_descend" in url  # newest first


def test_falls_back_to_unscoped_search_without_a_postcode():
    url = _url()
    assert "/marketplace/search/" in url
