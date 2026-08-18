"""User-defined search criteria.

A `SearchCriteria` is what the user configures in the dashboard: which car,
what price, where, and which keywords matter. The matching engine compares
every scraped Listing against each enabled search.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class SellerFilter(str, Enum):
    PRIVATE_ONLY = "private"
    DEALER_ONLY = "dealer"
    BOTH = "both"


class SearchCriteria(BaseModel):
    """One saved search. All filters are optional — an unset filter passes."""

    id: int | None = None
    name: str = "My search"
    enabled: bool = True

    # Vehicle
    make: str | None = None
    model: str | None = None
    variant: str | None = None
    year_min: int | None = None
    year_max: int | None = None
    transmission: str | None = None  # "automatic" / "manual" / None = any
    fuel_type: str | None = None
    drive_type: str | None = None    # substring match: "4x4", "awd" ...
    colour: str | None = None

    # Price / mileage
    price_min: int | None = None
    price_max: int | None = None
    odometer_max: int | None = None

    # Location
    postcode: str | None = None
    radius_km: int | None = None
    states: list[str] = Field(default_factory=list)  # e.g. ["QLD", "NSW"]

    # Seller
    seller_filter: SellerFilter = SellerFilter.BOTH

    # Keywords (matched against title + description, case-insensitive)
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    # Condition keywords boost the deal score but are not required to match
    condition_keywords: list[str] = Field(
        default_factory=lambda: [
            "full service history",
            "one owner",
            "no accidents",
        ]
    )

    # Which scrapers to use for this search; empty = all enabled scrapers
    sources: list[str] = Field(default_factory=list)

    # Email addresses to notify for THIS search; empty = the default
    # EMAIL_TO list. Lets you send a mate only the searches they care about.
    recipients: list[str] = Field(default_factory=list)

    @field_validator(
        "make", "model", "variant", "transmission", "fuel_type",
        "drive_type", "colour", "postcode", mode="before",
    )
    @classmethod
    def _blank_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("states", "include_keywords", "exclude_keywords",
                     "condition_keywords", "sources", "recipients",
                     mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        """Allow comma/newline separated strings from web forms."""
        if isinstance(v, str):
            parts = [p.strip() for p in v.replace("\n", ",").split(",")]
            return [p for p in parts if p]
        return v

    def describe(self) -> str:
        """Human-readable one-liner, e.g. 'Toyota Hilux SR5 2018-2024'."""
        bits = [b for b in (self.make, self.model, self.variant) if b]
        if self.year_min or self.year_max:
            bits.append(f"{self.year_min or 'any'}-{self.year_max or 'any'}")
        if self.price_min or self.price_max:
            lo = f"${self.price_min:,}" if self.price_min else "$0"
            hi = f"${self.price_max:,}" if self.price_max else "any"
            bits.append(f"{lo}-{hi}")
        if self.odometer_max:
            bits.append(f"<{self.odometer_max:,} km")
        return " ".join(bits) or self.name
