"""Shared parser for the `/car/<id>/<make>/<model>/<state>/<suburb>/<body>`
result-card layout used by CarsGuide and AutoTrader (same underlying
platform). Kept separate so both adapters stay in sync.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from app.models import FuelType, Listing, SellerType, Transmission
from app.scrapers.base import BaseScraper

_CAR_RE = re.compile(
    r"(?:https?://[^/]+)?/car/(\d{5,})"
    r"(?:/([^/?#]+))?(?:/([^/?#]+))?(?:/([^/?#]+))?(?:/([^/?#]+))?"
)

# Card text carries UI chrome that changes between page loads — CarsGuide
# A/B-tests its call-to-action between "Check availability" and "Enquire
# now". Left in the description it flips the listing's content hash on
# every scan, faking a "description updated" for cars that didn't change.
_CHROME_RE = re.compile(
    r"\b(?:Check availability|Enquire now|close icon|Compare|Save this car|"
    r"View details|Contact seller|Book a test drive|See more|Item \d+ of \d+)\b",
    re.IGNORECASE,
)


def _clean_card_text(text: str) -> str:
    return re.sub(r"\s{2,}", " ", _CHROME_RE.sub(" ", text)).strip()


def parse_car_cards(html: str, source: str, base_url: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out: list[Listing] = []
    seen: set[str] = set()
    for link in soup.select("a[href*='/car/']"):
        href = link.get("href") or ""
        m = _CAR_RE.match(href)
        if not m or m.group(1) in seen:
            continue
        listing_id, make, model, state, suburb = m.groups()
        seen.add(listing_id)

        card = BaseScraper.climb_to_card(link, "a[href*='/car/']")
        text = _clean_card_text(card.get_text(" ", strip=True))

        title_m = re.search(
            r"\b(19[5-9]\d|20[0-4]\d)\s+[A-Za-z][^$•|]{5,70}", text
        )
        title = (
            title_m.group(0).strip() if title_m
            else (link.get_text(" ", strip=True) or "").strip()
            or " ".join(filter(None, [make, model])).title()
            or "Unknown vehicle"
        )
        title = re.split(r"\s+(?:Dealer|Private)\s*:", title)[0].strip()
        seller = (
            SellerType.DEALER if re.search(r"Dealer\s*:", text)
            else SellerType.PRIVATE if re.search(r"Private\s*:", text)
            else SellerType.UNKNOWN
        )
        price_m = re.search(r"\$\s?([\d,]{3,})", text)
        km_m = re.search(r"([\d,]{1,3}(?:,\d{3})*)\s*km", text, re.IGNORECASE)
        out.append(
            Listing(
                source=source,
                source_listing_id=listing_id,
                url=href if href.startswith("http") else f"{base_url}{href}",
                title=title[:300],
                make=(make or "").replace("-", " ").title() or None,
                model=(model or "").replace("-", " ").title() or None,
                year=BaseScraper.parse_year(title) or BaseScraper.parse_year(text),
                price=BaseScraper.parse_int(price_m.group(1)) if price_m else None,
                odometer_km=BaseScraper.parse_int(km_m.group(1)) if km_m else None,
                transmission=Transmission.parse(text),
                fuel_type=FuelType.parse(text),
                state=(state or "").upper()
                if state and len(state) <= 3 else BaseScraper.guess_state(text),
                location=(suburb or "").replace("-", " ").title() or None,
                seller_type=seller,
                description=text[:2000],
            )
        )
    return out
