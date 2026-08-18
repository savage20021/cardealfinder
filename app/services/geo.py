"""Optional postcode-distance support.

Primary radius filtering is delegated to each website's own search URL
(every supported site accepts a location + radius parameter). This module
adds a *post-filter* so listings whose postcode we can geolocate are also
checked locally — useful for sites with unreliable radius search.

It needs `data/au_postcodes.csv` with columns: postcode,lat,long.
Run `python scripts/download_postcodes.py` to fetch a public-domain dataset.
Without the file, distance checks simply pass (never reject a listing).
"""

from __future__ import annotations

import csv
import logging
import math
import re
from functools import lru_cache
from pathlib import Path

from app.config import BASE_DIR

logger = logging.getLogger(__name__)

POSTCODES_CSV = BASE_DIR / "data" / "au_postcodes.csv"


@lru_cache(maxsize=1)
def _load_postcodes() -> dict[str, tuple[float, float]]:
    if not POSTCODES_CSV.exists():
        logger.info(
            "No postcode dataset at %s — radius post-filtering disabled "
            "(site-side radius search still applies).", POSTCODES_CSV
        )
        return {}
    table: dict[str, tuple[float, float]] = {}
    with open(POSTCODES_CSV, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            try:
                pc = row["postcode"].strip().zfill(4)
                lat = float(row.get("lat") or row.get("latitude") or 0)
                lon = float(row.get("long") or row.get("longitude") or 0)
            except (KeyError, ValueError):
                continue
            if lat and lon and pc not in table:
                table[pc] = (lat, lon)
    logger.info("Loaded %d postcodes for radius filtering", len(table))
    return table


@lru_cache(maxsize=1)
def _load_suburbs() -> dict[str, str]:
    """Map suburb names to postcodes: 'sydney|NSW' and (if unambiguous
    within a state-first pass) plain 'sydney' both resolve."""
    if not POSTCODES_CSV.exists():
        return {}
    table: dict[str, str] = {}
    with open(POSTCODES_CSV, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            locality = (row.get("locality") or "").strip().lower()
            state = (row.get("state") or "").strip().upper()
            pc = (row.get("postcode") or "").strip().zfill(4)
            if not locality or not pc:
                continue
            table.setdefault(f"{locality}|{state}", pc)
            table.setdefault(locality, pc)
    return table


def resolve_postcode(
    postcode: str | None,
    location_text: str | None,
    state: str | None,
) -> str | None:
    """Best-effort postcode for a listing.

    Sites like Facebook Marketplace only show 'Suburb, QLD' — resolve the
    suburb name against the postcode dataset when no postcode was scraped.
    """
    if postcode:
        return postcode
    if not location_text:
        return None
    suburbs = _load_suburbs()
    if not suburbs:
        return None
    # "Sydney City, NSW" -> "sydney city"; also try dropping suffixes
    name = location_text.split(",")[0].strip().lower()
    name = re.sub(r"\b(qld|nsw|vic|sa|wa|tas|nt|act)\b\.?$", "", name).strip()
    candidates = [name]
    if name.endswith(" city"):
        candidates.append(name.removesuffix(" city"))
    for cand in candidates:
        if state and (pc := suburbs.get(f"{cand}|{state.upper()}")):
            return pc
        if pc := suburbs.get(cand):
            return pc
    return None


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def distance_between_postcodes(pc_a: str, pc_b: str) -> float | None:
    """Distance in km, or None if either postcode is unknown."""
    table = _load_postcodes()
    a = table.get(pc_a.strip().zfill(4))
    b = table.get(pc_b.strip().zfill(4))
    if a is None or b is None:
        return None
    return haversine_km(a, b)


def within_radius(
    listing_postcode: str | None, search_postcode: str | None,
    radius_km: int | None,
) -> bool:
    """True unless we can positively prove the listing is out of range."""
    if not listing_postcode or not search_postcode or not radius_km:
        return True
    dist = distance_between_postcodes(listing_postcode, search_postcode)
    if dist is None:
        return True  # unknown postcode — give it the benefit of the doubt
    return dist <= radius_km
