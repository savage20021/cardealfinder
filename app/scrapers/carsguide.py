"""CarsGuide adapter (httpx + BeautifulSoup).

CarsGuide's buy-a-car search is server rendered and exposes schema.org
JSON-LD for listings on most result pages, which is far more stable than
CSS classes — we prefer that and fall back to card parsing.
"""

from __future__ import annotations

import json
import logging
import re

from bs4 import BeautifulSoup

from app.models import FuelType, Listing, SellerType, Transmission
from app.models.search import SearchCriteria
from app.scrapers.base import BaseScraper
from app.scrapers.car_cards import parse_car_cards

logger = logging.getLogger(__name__)


class CarsGuideScraper(BaseScraper):
    name = "carsguide"
    display_name = "CarsGuide"
    base_url = "https://www.carsguide.com.au"
    # Plain HTTP works today; if CarsGuide ever starts blocking it, retry
    # through a real browser rather than losing the primary source.
    browser_fallback = True

    def build_url(self, criteria: SearchCriteria, page: int = 1) -> str:
        parts = ["/buy-a-car"]
        if criteria.make:
            parts.append(f"/{criteria.make.lower().replace(' ', '-')}")
            if criteria.model:
                parts.append(f"/{criteria.model.lower().replace(' ', '-')}")
        params = []
        if criteria.price_min:
            params.append(f"priceFrom={criteria.price_min}")
        if criteria.price_max:
            params.append(f"priceTo={criteria.price_max}")
        if criteria.year_min:
            params.append(f"yearFrom={criteria.year_min}")
        if criteria.year_max:
            params.append(f"yearTo={criteria.year_max}")
        if criteria.odometer_max:
            params.append(f"kilometresTo={criteria.odometer_max}")
        if page > 1:
            params.append(f"page={page}")
        query = "&".join(params)
        return f"{self.base_url}{''.join(parts)}" + (f"?{query}" if query else "")

    async def search(self, criteria: SearchCriteria) -> list[Listing]:
        listings: list[Listing] = []
        seen: set[str] = set()
        for page in range(1, self.settings.max_pages_per_site + 1):
            html = await self.fetch_html(
                self.build_url(criteria, page),
                wait_selector="a[href*='/car/']",
            )
            if html is None:
                break
            found = self._parse_json_ld(html) or self._parse_cards(html)
            new = [l for l in found if l.source_listing_id not in seen]
            if not new:
                break
            seen.update(l.source_listing_id for l in new)
            listings.extend(new)
        logger.info("[carsguide] %d listings for %r", len(listings),
                    criteria.describe())
        return listings

    # ------------------------------------------------------------------ #

    def _parse_json_ld(self, html: str) -> list[Listing]:
        soup = BeautifulSoup(html, "lxml")
        out: list[Listing] = []
        for script in soup.select("script[type='application/ld+json']"):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            items = data if isinstance(data, list) else [data]
            for item in items:
                # Result pages wrap vehicles in an ItemList
                if item.get("@type") == "ItemList":
                    items.extend(
                        e.get("item", e)
                        for e in item.get("itemListElement", [])
                    )
                    continue
                if item.get("@type") not in ("Vehicle", "Car", "Product"):
                    continue
                listing = self._from_json_ld(item)
                if listing is not None:
                    out.append(listing)
        return out

    def _from_json_ld(self, item: dict) -> Listing | None:
        url = item.get("url") or item.get("@id") or ""
        if not url:
            return None
        m = re.search(r"(\d{6,})", url)
        listing_id = m.group(1) if m else url.rstrip("/").rsplit("/", 1)[-1]
        offers = item.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        odo = item.get("mileageFromOdometer") or {}
        price = offers.get("price")
        name = item.get("name") or "Unknown vehicle"
        images = item.get("image") or []
        if isinstance(images, str):
            images = [images]
        return Listing(
            source=self.name,
            source_listing_id=str(listing_id),
            url=url if url.startswith("http") else f"{self.base_url}{url}",
            title=str(name)[:300],
            make=(item.get("brand") or {}).get("name")
            if isinstance(item.get("brand"), dict) else item.get("brand"),
            model=item.get("model"),
            year=self.parse_year(str(item.get("vehicleModelDate") or name)),
            price=self.parse_int(str(price)) if price else None,
            odometer_km=self.parse_int(str(odo.get("value")))
            if isinstance(odo, dict) else None,
            transmission=Transmission.parse(
                str(item.get("vehicleTransmission") or "")
            ),
            fuel_type=FuelType.parse(str(item.get("fuelType") or "")),
            colour=item.get("color"),
            description=str(item.get("description") or "")[:2000],
            image_urls=[i for i in images if isinstance(i, str)][:5],
            seller_type=SellerType.UNKNOWN,
        )

    def _parse_cards(self, html: str) -> list[Listing]:
        """Parse detail-page links. CarsGuide URLs carry structure:
        /car/<id>/<make>/<model>/<state>/<suburb>/<body-type>"""
        return parse_car_cards(html, self.name, self.base_url)
