"""Demo scraper: deterministic fake listings for testing the full pipeline
(scan -> dedup -> match -> score -> notify -> dashboard) without touching
any real website. Disable it once real scrapers are configured."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import FuelType, Listing, SellerType, Transmission
from app.models.search import SearchCriteria
from app.scrapers.base import BaseScraper

_FAKE_CARS = [
    dict(
        source_listing_id="demo-hilux-1",
        title="2019 Toyota Hilux SR5 4x4 Dual Cab",
        make="Toyota", model="Hilux", variant="SR5", year=2019,
        price=42_990, odometer_km=88_000,
        transmission=Transmission.AUTOMATIC, fuel_type=FuelType.DIESEL,
        drive_type="4x4", seller_type=SellerType.PRIVATE,
        location="Sydney", state="NSW", postcode="2000",
        description=(
            "One owner, full service history, bullbar and tow bar fitted. "
            "Never off road, always garaged."
        ),
        hours_ago=2,
    ),
    dict(
        source_listing_id="demo-hilux-2",
        title="2021 Toyota Hilux SR Extra Cab",
        make="Toyota", model="Hilux", variant="SR", year=2021,
        price=39_500, odometer_km=65_000,
        transmission=Transmission.MANUAL, fuel_type=FuelType.DIESEL,
        drive_type="4x4", seller_type=SellerType.DEALER,
        location="Melbourne", state="VIC", postcode="3000",
        description="Dealer serviced, canopy included, roadworthy supplied.",
        hours_ago=30,
    ),
    dict(
        source_listing_id="demo-ranger-1",
        title="2018 Ford Ranger XLT 3.2",
        make="Ford", model="Ranger", variant="XLT", year=2018,
        price=31_990, odometer_km=140_000,
        transmission=Transmission.AUTOMATIC, fuel_type=FuelType.DIESEL,
        drive_type="4x4", seller_type=SellerType.PRIVATE,
        location="Newcastle", state="NSW", postcode="2300",
        description="Tow bar, new tyres. Small hail damage on bonnet.",
        hours_ago=5,
    ),
    dict(
        source_listing_id="demo-corolla-1",
        title="2020 Toyota Corolla Ascent Sport Hybrid",
        make="Toyota", model="Corolla", variant="Ascent Sport", year=2020,
        price=24_490, odometer_km=41_000,
        transmission=Transmission.AUTOMATIC, fuel_type=FuelType.HYBRID,
        drive_type="FWD", seller_type=SellerType.DEALER,
        location="Perth", state="WA", postcode="6000",
        description="One owner, full service history, balance of warranty.",
        hours_ago=12,
    ),
]


class DemoScraper(BaseScraper):
    name = "demo"
    display_name = "Demo (fake data)"
    base_url = "https://example.invalid"

    async def search(self, criteria: SearchCriteria) -> list[Listing]:
        now = datetime.now(timezone.utc)
        listings = []
        for car in _FAKE_CARS:
            car = dict(car)
            hours = car.pop("hours_ago")
            listings.append(
                Listing(
                    source=self.name,
                    url=f"https://example.invalid/{car['source_listing_id']}",
                    image_urls=[
                        "https://placehold.co/600x400?text=Demo+Car"
                    ],
                    date_listed=now - timedelta(hours=hours),
                    **car,
                )
            )
        return listings
