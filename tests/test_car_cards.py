"""Tests for the shared CarsGuide/AutoTrader /car/ card parser."""

from app.models import SellerType
from app.scrapers.car_cards import parse_car_cards

SAMPLE_HTML = """
<html><body>
  <div class="card">
    <a href="/car/10000001/toyota/hilux/vic/geelong/dual-cab">
      2019 Toyota Hilux SR5 (4X4)
    </a>
    <span>Dealer: Used Geelong, VIC</span>
    <span>$42,990</span>
    <span>88,000 km</span>
    <span>Automatic Diesel</span>
  </div>
  <div class="card">
    <a href="/car/10000002/toyota/hilux/nsw/newcastle/single-cab">
      2016 Toyota Hilux Workmate
    </a>
    <span>Private: Newcastle, NSW</span>
    <span>$23,990</span>
    <span>145,600 km</span>
  </div>
</body></html>
"""


def test_parses_both_cards():
    listings = parse_car_cards(
        SAMPLE_HTML, "carsguide", "https://www.carsguide.com.au"
    )
    assert len(listings) == 2


def test_fields_extracted_per_card():
    a, b = parse_car_cards(SAMPLE_HTML, "autotrader",
                           "https://www.autotrader.com.au")
    assert a.source == "autotrader"
    assert a.source_listing_id == "10000001"
    assert a.make == "Toyota" and a.model == "Hilux"
    assert a.year == 2019
    assert a.price == 42990
    assert a.odometer_km == 88000
    assert a.state == "VIC"
    assert a.location == "Geelong"
    assert a.seller_type == SellerType.DEALER
    assert a.url.startswith("https://www.autotrader.com.au/car/")

    # Prices/kms must NOT bleed between neighbouring cards
    assert b.price == 23990
    assert b.odometer_km == 145600
    assert b.seller_type == SellerType.PRIVATE
    assert b.state == "NSW"


def test_rotating_cta_text_does_not_change_content_hash():
    """CarsGuide A/B-tests its button between 'Check availability' and
    'Enquire now'. That must not look like the listing was updated."""
    variant_a = SAMPLE_HTML.replace("<span>Automatic Diesel</span>",
                                    "<span>Check availability</span>")
    variant_b = SAMPLE_HTML.replace("<span>Automatic Diesel</span>",
                                    "<span>Enquire now</span>")
    a = parse_car_cards(variant_a, "carsguide", "https://x.invalid")[0]
    b = parse_car_cards(variant_b, "carsguide", "https://x.invalid")[0]
    assert a.content_hash == b.content_hash


def test_real_change_still_changes_content_hash():
    changed = SAMPLE_HTML.replace("$42,990", "$39,990")
    a = parse_car_cards(SAMPLE_HTML, "carsguide", "https://x.invalid")[0]
    b = parse_car_cards(changed, "carsguide", "https://x.invalid")[0]
    assert a.content_hash != b.content_hash


def test_no_duplicate_ids():
    doubled = SAMPLE_HTML + SAMPLE_HTML
    listings = parse_car_cards(doubled, "carsguide",
                               "https://www.carsguide.com.au")
    assert len(listings) == 2  # same ids deduped
