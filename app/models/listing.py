"""The normalized Listing model every scraper must produce.

Scrapers pull wildly different HTML/JSON out of each website; this module is
the common denominator. Anything the matching engine, deduplication layer or
notifiers need must live here.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field, field_validator


class SellerType(str, Enum):
    PRIVATE = "private"
    DEALER = "dealer"
    UNKNOWN = "unknown"


class Transmission(str, Enum):
    AUTOMATIC = "automatic"
    MANUAL = "manual"
    UNKNOWN = "unknown"

    @classmethod
    def parse(cls, raw: str | None) -> "Transmission":
        if not raw:
            return cls.UNKNOWN
        raw = raw.lower()
        if "auto" in raw or "cvt" in raw or "dsg" in raw or "tiptronic" in raw:
            return cls.AUTOMATIC
        if "man" in raw:
            return cls.MANUAL
        return cls.UNKNOWN


class FuelType(str, Enum):
    PETROL = "petrol"
    DIESEL = "diesel"
    HYBRID = "hybrid"
    ELECTRIC = "electric"
    LPG = "lpg"
    UNKNOWN = "unknown"

    @classmethod
    def parse(cls, raw: str | None) -> "FuelType":
        if not raw:
            return cls.UNKNOWN
        raw = raw.lower()
        if "diesel" in raw:
            return cls.DIESEL
        if "hybrid" in raw or "phev" in raw:
            return cls.HYBRID
        if "electric" in raw or raw == "ev" or "bev" in raw:
            return cls.ELECTRIC
        if "lpg" in raw or "gas" in raw:
            return cls.LPG
        if "petrol" in raw or "unleaded" in raw or "ulp" in raw:
            return cls.PETROL
        return cls.UNKNOWN


class Listing(BaseModel):
    """A single vehicle listing, normalized across all source websites."""

    # Identity
    source: str  # scraper name, e.g. "gumtree"
    source_listing_id: str  # the website's own id for the listing
    url: str

    # Vehicle
    title: str
    make: str | None = None
    model: str | None = None
    variant: str | None = None
    year: int | None = None
    transmission: Transmission = Transmission.UNKNOWN
    fuel_type: FuelType = FuelType.UNKNOWN
    drive_type: str | None = None  # 4x4 / AWD / FWD / RWD
    colour: str | None = None
    body_type: str | None = None

    # Numbers
    price: int | None = None  # whole AUD; None = "contact seller / POA"
    odometer_km: int | None = None

    # Seller & location
    seller_type: SellerType = SellerType.UNKNOWN
    seller_name: str | None = None
    location: str | None = None  # suburb / town as shown on the site
    state: str | None = None  # QLD, NSW ...
    postcode: str | None = None

    # Content
    description: str = ""
    image_urls: list[str] = Field(default_factory=list)
    date_listed: datetime | None = None

    # Bookkeeping
    scraped_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @field_validator("price", "odometer_km", mode="before")
    @classmethod
    def _coerce_numbers(cls, v: object) -> object:
        """Accept '$24,990', '118,000 km' etc. straight from scrapers."""
        if isinstance(v, str):
            digits = re.sub(r"[^\d]", "", v)
            return int(digits) if digits else None
        return v

    @property
    def uid(self) -> str:
        """Stable unique key across scans: source + the site's listing id."""
        return f"{self.source}:{self.source_listing_id}"

    @property
    def content_hash(self) -> str:
        """Hash of the fields whose change should count as an 'update'."""
        blob = f"{self.title}|{self.price}|{self.odometer_km}|{self.description[:2000]}"
        return hashlib.sha256(blob.encode("utf-8", "ignore")).hexdigest()

    def summary_line(self) -> str:
        bits = [self.title]
        if self.price is not None:
            bits.append(f"${self.price:,}")
        if self.odometer_km is not None:
            bits.append(f"{self.odometer_km:,} km")
        if self.location:
            bits.append(self.location)
        return " — ".join(bits)
