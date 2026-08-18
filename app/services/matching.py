"""Matching engine: does a Listing satisfy a SearchCriteria?

Every *set* filter must pass (AND semantics). Unset filters always pass.
Make/model/variant use fuzzy matching so "Landcruiser" still matches
"Land Cruiser". Returns the list of reasons a listing matched, which is
included in notifications.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from app.config import get_settings
from app.models import Listing, SearchCriteria
from app.models.search import SellerFilter
from app.services import geo


@dataclass
class MatchResult:
    matched: bool
    reasons: list[str] = field(default_factory=list)
    failed: str | None = None  # first filter that rejected, for debugging


def _fuzzy_contains(needle: str, haystack: str, threshold: int) -> bool:
    """True if `needle` appears in `haystack`, allowing typos/spacing."""
    if not haystack:
        return False
    needle, haystack = needle.lower().strip(), haystack.lower()
    if needle in haystack:
        return True
    return fuzz.partial_ratio(needle, haystack) >= threshold


def match_listing(listing: Listing, criteria: SearchCriteria) -> MatchResult:
    settings = get_settings()
    threshold = settings.fuzzy_match_threshold
    reasons: list[str] = []
    # Text corpus for keyword/fuzzy checks
    corpus = " ".join(
        filter(None, [listing.title, listing.description,
                      listing.variant, listing.make, listing.model])
    ).lower()

    def fail(name: str) -> MatchResult:
        return MatchResult(matched=False, failed=name)

    # --- Vehicle -------------------------------------------------------- #
    if criteria.make:
        field_val = listing.make or listing.title
        if not _fuzzy_contains(criteria.make, field_val, threshold):
            return fail("make")
        reasons.append(f"Make: {criteria.make}")

    if criteria.model:
        field_val = listing.model or listing.title
        if not _fuzzy_contains(criteria.model, field_val, threshold):
            return fail("model")
        reasons.append(f"Model: {criteria.model}")

    if criteria.variant:
        if not _fuzzy_contains(criteria.variant, corpus, threshold):
            return fail("variant")
        reasons.append(f"Variant: {criteria.variant}")

    if criteria.year_min is not None or criteria.year_max is not None:
        if listing.year is None:
            return fail("year (unknown)")
        if criteria.year_min is not None and listing.year < criteria.year_min:
            return fail("year_min")
        if criteria.year_max is not None and listing.year > criteria.year_max:
            return fail("year_max")
        reasons.append(f"Year {listing.year} in range")

    if criteria.transmission:
        if listing.transmission.value == "unknown":
            pass  # don't reject listings that omit transmission
        elif listing.transmission.value != criteria.transmission.lower():
            return fail("transmission")
        else:
            reasons.append(f"Transmission: {listing.transmission.value}")

    if criteria.fuel_type:
        if listing.fuel_type.value == "unknown":
            pass
        elif listing.fuel_type.value != criteria.fuel_type.lower():
            return fail("fuel_type")
        else:
            reasons.append(f"Fuel: {listing.fuel_type.value}")

    if criteria.drive_type:
        target = criteria.drive_type.lower()
        listed = (listing.drive_type or "").lower()
        if target not in listed and target not in corpus:
            return fail("drive_type")
        reasons.append(f"Drive: {criteria.drive_type}")

    if criteria.colour:
        listed = (listing.colour or "").lower()
        if criteria.colour.lower() not in listed and \
                criteria.colour.lower() not in corpus:
            return fail("colour")
        reasons.append(f"Colour: {criteria.colour}")

    # --- Price / odometer ------------------------------------------------ #
    if criteria.price_min is not None or criteria.price_max is not None:
        if listing.price is None:
            return fail("price (POA)")
        if criteria.price_min is not None and listing.price < criteria.price_min:
            return fail("price_min")
        if criteria.price_max is not None and listing.price > criteria.price_max:
            return fail("price_max")
        reasons.append(f"Price ${listing.price:,} in range")

    if criteria.odometer_max is not None:
        if listing.odometer_km is None:
            pass  # unknown km: keep, flagged later by scoring
        elif listing.odometer_km > criteria.odometer_max:
            return fail("odometer_max")
        else:
            reasons.append(f"{listing.odometer_km:,} km under limit")

    # --- Location -------------------------------------------------------- #
    if criteria.states:
        wanted = {s.upper() for s in criteria.states}
        if listing.state and listing.state.upper() not in wanted:
            return fail("state")
        if listing.state:
            reasons.append(f"State: {listing.state.upper()}")

    # Resolve missing postcodes from the suburb name (e.g. Facebook
    # Marketplace only shows "Suburb, QLD") before the radius check.
    listing_pc = geo.resolve_postcode(
        listing.postcode, listing.location, listing.state
    )
    if not geo.within_radius(
        listing_pc, criteria.postcode, criteria.radius_km
    ):
        return fail("radius")

    # --- Seller ----------------------------------------------------------- #
    if criteria.seller_filter != SellerFilter.BOTH:
        if listing.seller_type.value == "unknown":
            pass  # not stated — keep it
        elif listing.seller_type.value != criteria.seller_filter.value:
            return fail("seller_type")
        else:
            reasons.append(f"Seller: {listing.seller_type.value}")

    # --- Keywords --------------------------------------------------------- #
    for kw in criteria.exclude_keywords:
        if kw.lower() in corpus:
            return fail(f"excluded keyword '{kw}'")

    for kw in criteria.include_keywords:
        if kw.lower() not in corpus:
            return fail(f"missing keyword '{kw}'")
        reasons.append(f"Has '{kw}'")

    # Condition keywords are optional but reported when present.
    for kw in criteria.condition_keywords:
        if kw.lower() in corpus:
            reasons.append(f"Mentions '{kw}'")

    return MatchResult(matched=True, reasons=reasons)
