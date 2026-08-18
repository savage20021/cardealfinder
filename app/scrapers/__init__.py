"""Scraper registry.

Adding a new website = drop a module in this package with a BaseScraper
subclass and add it to SCRAPER_CLASSES. Everything else (scan loop,
dashboard toggles, notifications) picks it up automatically.

Removed adapters (Aug 2026): Gumtree and Carsales both block automated
access outright (Cloudflare-class and DataDome CAPTCHA respectively), and
carsgalore.com.au no longer resolves. They were deleted rather than left
permanently returning zero. Git history has them if a site ever reopens.
"""

from __future__ import annotations

from app.scrapers.autotrader import AutoTraderScraper
from app.scrapers.base import BaseScraper, ScraperError
from app.scrapers.carsguide import CarsGuideScraper
from app.scrapers.demo import DemoScraper
from app.scrapers.facebook import FacebookMarketplaceScraper

SCRAPER_CLASSES: dict[str, type[BaseScraper]] = {
    cls.name: cls
    for cls in (
        CarsGuideScraper,
        AutoTraderScraper,
        FacebookMarketplaceScraper,
        DemoScraper,
    )
}

__all__ = ["BaseScraper", "ScraperError", "SCRAPER_CLASSES", "get_scraper"]


def get_scraper(name: str) -> BaseScraper:
    try:
        return SCRAPER_CLASSES[name]()
    except KeyError:
        raise ScraperError(f"Unknown scraper: {name!r}") from None
