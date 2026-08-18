"""AutoTrader Australia adapter (Playwright + shared /car/ parser).

autotrader.com.au runs on the same platform as CarsGuide and serves the
identical `/car/<id>/<make>/<model>/<state>/<suburb>` result cards. Plain
HTTP is blocked (403), but a real browser renders the page fine — so we
load it with Playwright and reuse the shared card parser.
"""

from __future__ import annotations

import logging

from app.models import Listing
from app.models.search import SearchCriteria
from app.scrapers.base import BaseScraper
from app.scrapers.car_cards import parse_car_cards

logger = logging.getLogger(__name__)


class AutoTraderScraper(BaseScraper):
    name = "autotrader"
    display_name = "AutoTrader"
    base_url = "https://www.autotrader.com.au"
    requires_browser = True
    enabled_by_default = False

    def build_url(self, criteria: SearchCriteria) -> str:
        path = "/for-sale"
        if criteria.make:
            path += f"/{criteria.make.lower().replace(' ', '-')}"
            if criteria.model:
                path += f"/{criteria.model.lower().replace(' ', '-')}"
        params = []
        if criteria.price_min or criteria.price_max:
            params.append(
                f"price={criteria.price_min or 0}-{criteria.price_max or ''}"
            )
        if criteria.year_min or criteria.year_max:
            params.append(
                f"year={criteria.year_min or ''}-{criteria.year_max or ''}"
            )
        if criteria.odometer_max:
            params.append(f"odometer=0-{criteria.odometer_max}")
        return f"{self.base_url}{path}" + (
            f"?{'&'.join(params)}" if params else ""
        )

    async def search(self, criteria: SearchCriteria) -> list[Listing]:
        page = await self.new_page()
        try:
            await page.goto(self.build_url(criteria),
                            wait_until="domcontentloaded", timeout=60_000)
            await self.humanize(page)
            if await self.looks_blocked(page):
                logger.warning(
                    "[autotrader] hit a bot-check page. Try "
                    "HEADLESS_BROWSER=false so a visible window can pass it."
                )
                return []
            try:
                await page.wait_for_selector("a[href*='/car/']", timeout=20_000)
            except Exception:
                logger.warning("[autotrader] no listing cards appeared")
                return []
            html = await page.content()
        finally:
            await page.context.close()

        listings = parse_car_cards(html, self.name, self.base_url)
        logger.info("[autotrader] %d listings for %r", len(listings),
                    criteria.describe())
        return listings
