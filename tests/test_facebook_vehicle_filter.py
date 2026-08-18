"""Facebook's search endpoint covers all of Marketplace, so a query for
"toyota camry" also returns oil filters, alternators and door handles.

Every string here was taken from real scraped data.
"""

import pytest

from app.scrapers.facebook import looks_like_vehicle

# (title, price) pairs seen in real Facebook results
REAL_VEHICLES = [
    ("2020 Toyota Corolla", 17_999),
    ("2017 Toyota Camry", 17_000),
    ("2007 Toyota Hilux", 8_600),
    ("2021 Toyota corolla mzea12r ascent sport automatic hatchback", 20_990),
    ("2018 Toyota corolla fielder hybrid", 17_500),
    ("2024 Toyota Corolla", 26_000),
]

REAL_PARTS = [
    ("Cooper Oil Filter suits Toyota Camry/Rav4/Tarago/Aurion/Kluger", 8),
    ("Toyota Camry 2002-2006 all 4 door handles", 35),
    ("Toyota Camry timing belt kit includes water pump", 380),
    ("Toyota Camry alternator", 100),
    ("Toyota Rare TRD Emblem", 100),
    ("TOYOTA CAMRY AC. RD. SXV20R HOLDEN MCV20R", 10),
    ("10-inch Android stereo for Toyota Hilux 2005", 500),
    ('9"Android for 2005-2014 TOYOTA FORTUNER/VIGO', 300),
    ("Toyota Camry Genuine Right Hand Rear Inner Side Tail Light", 75),
    ('18" Cavalli\'s Alloy Wheels & Tyres – 5x120.65 (5x4.75")', 750),
    ("Transgold Automatic Transmission Filter Kit Suits Toyota/Daihatsu", 7),
    ("Alternator", 200),
    ("Toyota Prado Roof Rails", 100),
]


@pytest.mark.parametrize("title,price", REAL_VEHICLES)
def test_real_vehicles_are_kept(title, price):
    assert looks_like_vehicle(title, price), title


@pytest.mark.parametrize("title,price", REAL_PARTS)
def test_parts_and_accessories_are_dropped(title, price):
    assert not looks_like_vehicle(title, price), title


def test_expensive_listing_kept_even_without_a_year_prefix():
    """'22 Toyota Yaris' at $27,000 is a car written badly, not a part."""
    assert looks_like_vehicle("22 Toyota Yaris", 27_000)


# Parts that DO start with a year — these slipped through the first
# version of the filter, which trusted a leading year on its own.
YEAR_PREFIXED_PARTS = [
    ("2026 Toyota Hilux N90 rims and tyres", 800),
    ("2012 Toyota Camry (spain version) Wireless Apple CarPlay", 450),
    ("2015 Toyota Corolla tail light", 90),
    ("2018 Toyota Hilux seat covers", 120),
]


@pytest.mark.parametrize("title,price", YEAR_PREFIXED_PARTS)
def test_year_prefixed_parts_are_still_dropped(title, price):
    assert not looks_like_vehicle(title, price), title


def test_implausibly_cheap_listings_are_dropped():
    """A running car for a few hundred dollars isn't a car."""
    assert not looks_like_vehicle("2005 Toyota Corolla", 450)
    assert looks_like_vehicle("2005 Toyota Corolla", 4_500)


REAL_CARS_ADVERTISING_FEATURES = [
    # Both of these were wrongly deleted by an over-eager blocklist.
    ('2020 Toyota camry hybrid "apple carplay"', 26_999),
    ("2022 Toyota corolla fielder hybrid, sensors, wireless carplay",
     24_388),
    ("2019 Toyota Corolla with new tyres and brake pads", 21_500),
    ("2018 Toyota Hilux SR5 new rims and tyres", 39_990),
    ("2021 Toyota Camry premium stereo upgrade", 28_000),
]


@pytest.mark.parametrize("title,price", REAL_CARS_ADVERTISING_FEATURES)
def test_cars_advertising_features_are_not_mistaken_for_parts(title, price):
    """A car listing may advertise CarPlay, a stereo or new tyres — the
    component words must only count against cheap listings."""
    assert looks_like_vehicle(title, price), title


def test_same_words_still_reject_a_cheap_listing():
    assert not looks_like_vehicle("Toyota Camry apple carplay unit", 450)
    assert not looks_like_vehicle("Hilux rims and tyres", 2_500)


def test_ute_accessories_the_user_wants_are_not_blocked():
    """bullbar / canopy / tow bar are selling points on a real ute and
    must not be mistaken for parts listings."""
    assert looks_like_vehicle("2019 Toyota Hilux SR5 with bullbar", 38_000)
    assert looks_like_vehicle("2020 Toyota Hilux canopy and tow bar", 42_000)
    assert looks_like_vehicle("2018 Toyota Hilux roof rack", 33_000)


def test_year_mid_title_does_not_qualify_a_part():
    """The trap: parts often quote a model-year RANGE."""
    assert not looks_like_vehicle("Toyota Camry 2002-2006 door handles", 35)
    assert not looks_like_vehicle("Fits 2005-2014 Toyota Hilux mirror", 60)


def test_missing_price_falls_back_to_the_year_rule():
    assert looks_like_vehicle("2015 Toyota Corolla", None)
    assert not looks_like_vehicle("Toyota Corolla alternator", None)
