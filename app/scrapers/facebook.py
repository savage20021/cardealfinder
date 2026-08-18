"""Facebook Marketplace adapter (Playwright).

IMPORTANT: Facebook's Terms of Service prohibit automated collection
without written permission, and Marketplace usually requires a logged-in
session. This adapter is therefore DISABLED BY DEFAULT and is best-effort:
it browses the public (logged-out) Marketplace search page and parses
whatever listing tiles are visible. If Facebook shows a login wall, it
returns nothing and logs a warning. Enable it from the dashboard only if
you accept the terms-of-service risk on your own account/IP.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus

from app.models import Listing, SellerType
from app.models.search import SearchCriteria
from app.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)

# Marketplace scopes searches by city slug. Postcode ranges -> nearest
# capital/major city. Verified: /marketplace/brisbane/search/?query=...
# returns 25/25 relevant results, whereas the category endpoint ignores
# the query entirely and serves a generic vehicle feed.
POSTCODE_CITIES: list[tuple[int, int, str]] = [
    (200, 299, "canberra"),
    (800, 899, "darwin"),
    (2000, 2249, "sydney"),
    (2250, 2263, "centralcoast"),
    (2280, 2340, "newcastle"),
    (2500, 2535, "wollongong"),
    (2600, 2620, "canberra"),
    (3000, 3210, "melbourne"),
    (3211, 3220, "geelong"),
    (4000, 4209, "brisbane"),
    (4210, 4287, "goldcoast"),
    (4300, 4305, "ipswich"),
    (4340, 4390, "toowoomba"),
    (4500, 4519, "brisbane"),
    (4550, 4580, "sunshinecoast"),
    (4700, 4750, "rockhampton"),
    (4810, 4820, "townsville"),
    (4860, 4885, "cairns"),
    (5000, 5199, "adelaide"),
    (6000, 6199, "perth"),
    (7000, 7099, "hobart"),
]


# Australian Marketplace prices render as "AU$16,999" — an earlier "A?\$"
# pattern missed the "U", so the price line fell through and became the
# listing title, which broke matching entirely.
PRICE_RE = re.compile(r"^\s*(?:AU|A)?\$\s*[\d,]+", re.IGNORECASE)
LOCATION_RE = re.compile(
    r",\s*(QLD|NSW|VIC|SA|WA|TAS|NT|ACT)\s*$", re.IGNORECASE
)
#: tile badges that are never a title, price or location
TILE_JUNK = {
    "just listed", "pending", "sponsored", "free", "in stock", "sold",
    "new", "price drop", "listed a few seconds ago",
}

# Marketplace's search endpoint covers ALL of Marketplace, not just the
# vehicles category, so a query like "toyota camry" also returns filters,
# alternators, door handles and floor mats. Facebook renders genuine
# vehicle listings as "<year> <make> <model>", whereas parts listings put
# the year mid-title if at all ("Toyota Camry 2002-2006 door handles"), so
# a leading year is the reliable separator.
YEAR_PREFIX_RE = re.compile(r"^\s*(?:19[5-9]\d|20[0-4]\d)\b")
#: a listing this expensive is a car whatever the title looks like
VEHICLE_PRICE_FLOOR = 5_000
#: below this, a "car" on Marketplace is realistically a part
MIN_PLAUSIBLE_CAR_PRICE = 1_000

# Component nouns. These are only disqualifying on a CHEAP listing: a
# real car happily advertises "Apple CarPlay" or "new tyres" as features,
# and treating those as parts deletes genuine listings. Above
# PART_PRICE_CEILING the words are ignored entirely.
PART_PRICE_CEILING = 3_000
PART_WORDS_RE = re.compile(
    r"\b("
    r"rims?|tyres?|tires?|alternator|radiator|starter motor|"
    r"timing belt|door handles?|tail ?lights?|head ?lights?|indicator|"
    r"emblem|badge|seat covers?|floor mats?|oil filter|air filter|"
    r"transmission filter|mirror assembly|stereo|head unit|carplay|"
    r"spark plugs?|brake pads?|clutch kit|exhaust manifold"
    r")\b",
    re.IGNORECASE,
)


def looks_like_vehicle(title: str, price: int | None) -> bool:
    """Whole vehicle, or a part someone listed against the same model?

    Marketplace search isn't category-scoped, so 'toyota camry' returns
    alternators and door handles alongside cars.
    """
    title = title or ""
    # A running car for a few hundred dollars is not a thing; a part is.
    if price is not None and price < MIN_PLAUSIBLE_CAR_PRICE:
        return False
    # Component words only count against a cheap listing — otherwise a
    # $27k Camry advertising Apple CarPlay gets thrown away as a part.
    if (price is not None and price < PART_PRICE_CEILING
            and PART_WORDS_RE.search(title)):
        return False
    if YEAR_PREFIX_RE.match(title):
        return True
    return price is not None and price >= VEHICLE_PRICE_FLOOR


def city_for_postcode(postcode: str | None) -> str | None:
    """Facebook city slug covering a postcode, or None if unknown."""
    if not postcode or not postcode.strip().isdigit():
        return None
    value = int(postcode.strip())
    for low, high, city in POSTCODE_CITIES:
        if low <= value <= high:
            return city
    return None


class FacebookMarketplaceScraper(BaseScraper):
    name = "facebook"
    display_name = "Facebook Marketplace"
    base_url = "https://www.facebook.com"
    requires_browser = True
    enabled_by_default = False
    # Paced far more gently than the other sources: this is the only one
    # backed by a real account, so over-scraping risks the account itself.
    # Overridable via FACEBOOK_* settings — see app/services/source_policy.py.
    min_interval_hours = 4.0
    interval_jitter_minutes = 60
    quiet_hours = (22, 7)

    def build_url(self, criteria: SearchCriteria) -> str:
        query = " ".join(
            filter(None, [criteria.make, criteria.model, criteria.variant])
        ).strip() or "car"
        params = [f"query={quote_plus(query)}"]
        if criteria.price_min:
            params.append(f"minPrice={criteria.price_min}")
        if criteria.price_max:
            params.append(f"maxPrice={criteria.price_max}")
        if criteria.radius_km:
            params.append(f"radius={criteria.radius_km}")
        # Newest first — private bargains often sell within hours.
        params.append("sortBy=creation_time_descend")

        # Scope to a city when we can work one out; the unscoped search
        # endpoint still honours the query but uses Facebook's own guess
        # at your location, which is less predictable.
        city = city_for_postcode(criteria.postcode)
        scope = f"/{city}" if city else ""
        return (
            f"{self.base_url}/marketplace{scope}/search/?" + "&".join(params)
        )

    async def _logged_in(self, page) -> bool:
        """Facebook sets the `c_user` cookie only for authenticated sessions."""
        cookies = await page.context.cookies("https://www.facebook.com")
        return any(c["name"] == "c_user" for c in cookies)

    async def search(self, criteria: SearchCriteria) -> list[Listing]:
        # Persistent profile: log in once via `python scripts/facebook_login.py`
        # and every later scan reuses that session, so searches actually
        # filter by query/price instead of showing the generic feed.
        page = await self.new_persistent_page("facebook")
        listings: list[Listing] = []
        try:
            logged_in = await self._logged_in(page)
            if not logged_in:
                logger.warning(
                    "[facebook] no logged-in session — searches will be "
                    "unfiltered or walled. Run `python scripts/"
                    "facebook_login.py` once to log in."
                )
            await page.goto(self.build_url(criteria),
                            wait_until="domcontentloaded", timeout=60_000)
            # Dismiss the login dialog if it appears over the results.
            try:
                close = page.locator("div[role='dialog'] [aria-label='Close']")
                await close.first.click(timeout=5_000)
            except Exception:
                pass
            try:
                # Generous: Marketplace can be slow to render, and a short
                # timeout reports a false "nothing found" for what is only
                # a slow page.
                await page.wait_for_selector(
                    "a[href*='/marketplace/item/']", timeout=30_000
                )
            except Exception:
                logger.warning(
                    "[facebook] no marketplace items visible — %s",
                    "login wall (run scripts/facebook_login.py)"
                    if not logged_in else "layout may have changed",
                )
                return []
            # Human-like scrolling to load more tiles.
            await self.humanize(page, scrolls=4)
            tiles = await page.eval_on_selector_all(
                "a[href*='/marketplace/item/']",
                """els => els.map(a => ({
                    href: a.href,
                    text: a.innerText,
                    imgs: [...a.querySelectorAll('img')]
                          .map(i => i.src).slice(0, 2),
                }))""",
            )
            seen: set[str] = set()
            skipped_parts = 0
            for t in tiles:
                m = re.search(r"/marketplace/item/(\d+)", t["href"])
                if not m or m.group(1) in seen:
                    continue
                seen.add(m.group(1))
                lines = [l.strip() for l in (t["text"] or "").split("\n")
                         if l.strip()]
                price = title = location = None
                just_listed = False
                for line in lines:
                    lowered = line.lower()
                    if lowered in TILE_JUNK:
                        just_listed = just_listed or lowered == "just listed"
                        continue
                    # Price and location must be claimed before the title,
                    # or a price line ends up being used as the title.
                    if price is None and PRICE_RE.match(line):
                        price = line
                    elif location is None and LOCATION_RE.search(line):
                        location = line
                    elif (title is None and len(line) > 8
                          and not PRICE_RE.match(line)):
                        title = line
                if not title:
                    continue
                parsed_price = self.parse_int(price)
                if not looks_like_vehicle(title, parsed_price):
                    skipped_parts += 1
                    continue
                listings.append(
                    Listing(
                        source=self.name,
                        source_listing_id=m.group(1),
                        url=f"{self.base_url}/marketplace/item/{m.group(1)}",
                        title=title[:300],
                        year=self.parse_year(title),
                        price=self.parse_int(price),
                        location=location,
                        state=self.guess_state(location),
                        seller_type=SellerType.PRIVATE,  # mostly private
                        description=" ".join(lines)[:2000],
                        image_urls=[u for u in t["imgs"] if u],
                        # Facebook's "Just listed" badge is the freshness
                        # signal that matters — private bargains go fast,
                        # and this feeds the deal score's recency bonus.
                        date_listed=(
                            datetime.now(timezone.utc) if just_listed else None
                        ),
                    )
                )
            if skipped_parts:
                # Visible rather than silent: if this ever starts discarding
                # real cars, the number is the clue.
                logger.info(
                    "[facebook] ignored %d non-vehicle listing(s) "
                    "(parts/accessories)", skipped_parts,
                )
        finally:
            # Don't close the persistent context here — BaseScraper.__aexit__
            # owns it (closing persists cookies to the profile dir).
            await page.close()

        # Logged-out Marketplace often IGNORES the search query and serves a
        # generic vehicles feed. If almost nothing mentions the requested
        # make/model, the results are that feed — discard rather than store
        # dozens of irrelevant listings.
        key_terms = [t.lower() for t in (criteria.make, criteria.model) if t]
        if listings and key_terms:
            relevant = sum(
                1 for l in listings
                if any(t in l.title.lower() for t in key_terms)
            )
            if relevant / len(listings) < 0.2:
                logger.warning(
                    "[facebook] results look unfiltered (%d/%d mention "
                    "%s) — Facebook likely requires login for search; "
                    "discarding this batch",
                    relevant, len(listings), "/".join(key_terms),
                )
                return []
        logger.info("[facebook] %d listings for %r", len(listings),
                    criteria.describe())
        return listings
