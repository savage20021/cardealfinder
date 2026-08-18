"""Deal scoring: rank matched listings from best to worst.

The score is a 0-10 heuristic built from signals we can compute locally:

  * price vs. the median of comparable listings we've already seen
  * kilometres relative to the ~15,000 km/year Australian average
  * freshness (newly listed cars get a boost — bargains sell in hours)
  * condition keywords (one owner, full service history, no accidents)
  * private seller (private bargains are usually better value)

Each signal contributes to `reasons`, so notifications explain the score.
`score_listing` is deliberately a pure function of its inputs so a future
AI scorer (e.g. a Claude API call estimating market value) can replace or
blend with it behind the same interface.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.models import Listing, SellerType

AVERAGE_KM_PER_YEAR = 15_000

CONDITION_SIGNALS: dict[str, tuple[float, str]] = {
    "full service history": (0.6, "Full service history"),
    "fsh": (0.6, "Full service history"),
    "one owner": (0.5, "One owner"),
    "1 owner": (0.5, "One owner"),
    "no accidents": (0.4, "No accidents"),
    "never off road": (0.2, "Never off-road"),
    "books": (0.2, "Has service books"),
    "rwc": (0.2, "Comes with roadworthy"),
    "roadworthy": (0.2, "Comes with roadworthy"),
    "new tyres": (0.2, "New tyres"),
}

NEGATIVE_SIGNALS: dict[str, tuple[float, str]] = {
    "hail": (-1.5, "Mentions hail damage"),
    "write off": (-2.5, "Possible write-off"),
    "wovr": (-2.5, "On written-off vehicle register"),
    "salvage": (-2.0, "Salvage listing"),
    "no rego": (-0.4, "Unregistered"),
    "needs work": (-1.0, "Needs work"),
    "not running": (-2.0, "Not running"),
    "engine light": (-1.0, "Engine light mentioned"),
}


@dataclass
class DealScore:
    score: float  # 0.0 - 10.0
    market_value: int | None = None  # median of comparables, if known
    reasons: list[str] = field(default_factory=list)


def score_listing(
    listing: Listing,
    comparable_prices: list[int] | None = None,
    now: datetime | None = None,
) -> DealScore:
    now = now or datetime.now(timezone.utc)
    score = 5.0
    reasons: list[str] = []
    text = f"{listing.title} {listing.description}".lower()

    # --- Price vs market -------------------------------------------------- #
    market_value: int | None = None
    comparables = [p for p in (comparable_prices or []) if p and p > 500]
    if listing.price and len(comparables) >= 3:
        market_value = int(statistics.median(comparables))
        delta = market_value - listing.price
        pct = delta / market_value * 100
        if pct >= 20:
            score += 2.5
            reasons.append(
                f"~${delta:,} below estimated market (${market_value:,})"
            )
        elif pct >= 10:
            score += 1.5
            reasons.append(
                f"~${delta:,} below estimated market (${market_value:,})"
            )
        elif pct >= 3:
            score += 0.7
            reasons.append(f"Slightly below market (${market_value:,})")
        elif pct <= -15:
            score -= 1.5
            reasons.append(f"Priced above market (${market_value:,})")

    # --- Kilometres for age ----------------------------------------------- #
    if listing.odometer_km is not None and listing.year:
        age = max(1, now.year - listing.year)
        expected = age * AVERAGE_KM_PER_YEAR
        ratio = listing.odometer_km / expected
        if ratio <= 0.6:
            score += 1.2
            reasons.append(
                f"Low kms for age ({listing.odometer_km:,} km vs "
                f"~{expected:,} expected)"
            )
        elif ratio <= 0.85:
            score += 0.6
            reasons.append("Below-average kilometres for age")
        elif ratio >= 1.5:
            score -= 1.0
            reasons.append("High kilometres for age")

    # --- Freshness --------------------------------------------------------- #
    if listing.date_listed is not None:
        listed = listing.date_listed
        if listed.tzinfo is None:
            listed = listed.replace(tzinfo=timezone.utc)
        age_hours = (now - listed).total_seconds() / 3600
        if age_hours <= 3:
            score += 1.0
            reasons.append(f"Listed {int(max(age_hours * 60, 1))} minutes ago"
                           if age_hours < 1 else
                           f"Listed {age_hours:.0f} hours ago")
        elif age_hours <= 24:
            score += 0.5
            reasons.append("Listed within the last day")

    # --- Condition keywords ------------------------------------------------ #
    seen_labels: set[str] = set()
    for kw, (delta, label) in CONDITION_SIGNALS.items():
        if kw in text and label not in seen_labels:
            score += delta
            reasons.append(label)
            seen_labels.add(label)
    for kw, (delta, label) in NEGATIVE_SIGNALS.items():
        if kw in text and label not in seen_labels:
            score += delta
            reasons.append(label)
            seen_labels.add(label)

    # --- Seller ------------------------------------------------------------ #
    if listing.seller_type == SellerType.PRIVATE:
        score += 0.3
        reasons.append("Private sale")

    return DealScore(
        score=round(min(10.0, max(0.0, score)), 1),
        market_value=market_value,
        reasons=reasons,
    )
