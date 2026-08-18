"""Scraper framework.

Every website gets one adapter subclassing `BaseScraper`. Adapters:

  * declare `name`, `base_url` and whether they need a real browser
  * implement `search(criteria)` returning normalized `Listing` objects
  * use `self.fetch()` for HTTP (rate limited, retried, robots-aware,
    rotating user agents) or `self.new_page()` for Playwright

Adapters must NEVER raise out of `search()` for routine problems (layout
changed, site blocked us) — log and return what was parsed so one broken
site can't kill the whole scan. `ScraperError` is reserved for hard
failures the scan log should surface.
"""

from __future__ import annotations

import abc
import asyncio
import logging
import random
import re
import urllib.robotparser
from datetime import datetime, timedelta, timezone

import httpx

from app.config import get_settings
from app.models import Listing, SearchCriteria

logger = logging.getLogger(__name__)

USER_AGENTS = [
    # A small pool of common desktop browser agents.
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
    "Gecko/20100101 Firefox/128.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
]


class ScraperError(Exception):
    """Hard scraper failure worth surfacing in the scan log."""


class BaseScraper(abc.ABC):
    """Base class for all site adapters."""

    #: unique key, used in Listing.source and the dashboard toggle
    name: str = "base"
    #: human label for the dashboard
    display_name: str = "Base"
    base_url: str = ""
    #: set True for JS-heavy sites that need Playwright
    requires_browser: bool = False
    #: adapters the user must explicitly enable (e.g. ToS-restricted sites)
    enabled_by_default: bool = True
    #: retry blocked/failed plain-HTTP fetches through a real browser
    browser_fallback: bool = False
    #: force a visible (headed) browser regardless of HEADLESS_BROWSER —
    #: headed Chrome is far harder for bot-protection to fingerprint. None
    #: means "follow the HEADLESS_BROWSER setting".
    force_headed: bool | None = None

    # --- Pacing (see app/services/source_policy.py) --------------------- #
    #: minimum hours between runs of this source; 0 = every scan
    min_interval_hours: float = 0.0
    #: random +/- minutes applied to that interval, so runs aren't clockwork
    interval_jitter_minutes: int = 0
    #: local-time window to skip as (start_hour, end_hour); None = always on
    quiet_hours: tuple[int, int] | None = None

    def __init__(self) -> None:
        self.settings = get_settings()
        self._robots: urllib.robotparser.RobotFileParser | None = None
        self._client: httpx.AsyncClient | None = None
        self._browser = None
        self._playwright = None
        self._persistent_context = None

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #

    async def __aenter__(self) -> "BaseScraper":
        self._client = httpx.AsyncClient(
            timeout=self.settings.request_timeout_seconds,
            follow_redirects=True,
            headers={"Accept-Language": "en-AU,en;q=0.9"},
        )
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client is not None:
            await self._client.aclose()
        if self._persistent_context is not None:
            await self._persistent_context.close()
        if self._browser is not None:
            await self._browser.close()
        if self._playwright is not None:
            await self._playwright.stop()

    # ------------------------------------------------------------------ #
    # HTTP helpers
    # ------------------------------------------------------------------ #

    async def _polite_delay(self) -> None:
        delay = random.uniform(
            self.settings.min_delay_seconds, self.settings.max_delay_seconds
        )
        await asyncio.sleep(delay)

    async def _allowed_by_robots(self, url: str) -> bool:
        if not self.settings.respect_robots_txt:
            return True
        if self._robots is None:
            rp = urllib.robotparser.RobotFileParser()
            robots_url = f"{self.base_url.rstrip('/')}/robots.txt"
            try:
                assert self._client is not None
                resp = await self._client.get(robots_url)
                rp.parse(resp.text.splitlines() if resp.status_code == 200
                         else [])
            except httpx.HTTPError:
                rp.parse([])  # unreachable robots.txt -> assume allowed
            self._robots = rp
        return self._robots.can_fetch("*", url)

    async def fetch(self, url: str, **kwargs) -> httpx.Response | None:
        """GET with robots check, polite delay, UA rotation and retries.

        Returns None when robots.txt disallows the URL or all retries fail.
        """
        if not await self._allowed_by_robots(url):
            logger.warning("[%s] robots.txt disallows %s — skipping",
                           self.name, url)
            return None
        assert self._client is not None
        last_error: Exception | None = None
        for attempt in range(1, self.settings.max_retries + 1):
            await self._polite_delay()
            headers = kwargs.pop("headers", {})
            headers.setdefault("User-Agent", random.choice(USER_AGENTS))
            try:
                resp = await self._client.get(url, headers=headers, **kwargs)
                if resp.status_code in (403, 429):
                    logger.warning(
                        "[%s] HTTP %s on %s (attempt %d/%d)",
                        self.name, resp.status_code, url,
                        attempt, self.settings.max_retries,
                    )
                    last_error = ScraperError(f"HTTP {resp.status_code}")
                    await asyncio.sleep(2**attempt)  # back off harder
                    continue
                resp.raise_for_status()
                return resp
            except httpx.HTTPError as exc:
                last_error = exc
                logger.warning("[%s] %s (attempt %d/%d)", self.name, exc,
                               attempt, self.settings.max_retries)
        logger.error("[%s] giving up on %s: %s", self.name, url, last_error)
        return None

    async def fetch_html(
        self, url: str, wait_selector: str | None = None
    ) -> str | None:
        """Page HTML via plain HTTP, falling back to a real browser when the
        site blocks httpx (403/429) and `browser_fallback` is enabled.
        robots.txt is honoured for both paths."""
        if not await self._allowed_by_robots(url):
            logger.warning("[%s] robots.txt disallows %s — skipping",
                           self.name, url)
            return None
        resp = await self.fetch(url)
        if resp is not None:
            return resp.text
        if not self.browser_fallback:
            return None
        logger.info("[%s] falling back to browser for %s", self.name, url)
        page = await self.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded",
                            timeout=60_000)
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector,
                                                 timeout=15_000)
                except Exception:
                    pass  # parse whatever rendered
            return await page.content()
        except Exception as exc:
            logger.warning("[%s] browser fallback failed: %s", self.name, exc)
            return None
        finally:
            await page.context.close()

    # ------------------------------------------------------------------ #
    # Playwright helpers (for JS-heavy sites)
    # ------------------------------------------------------------------ #

    # Chromium flags + JS shims that remove the obvious automation
    # fingerprints (navigator.webdriver, missing plugins, HeadlessChrome UA).
    STEALTH_ARGS = [
        "--disable-blink-features=AutomationControlled",
        "--no-default-browser-check",
        "--no-first-run",
    ]
    STEALTH_INIT_JS = """
        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        Object.defineProperty(navigator, 'languages',
                              {get: () => ['en-AU', 'en']});
        Object.defineProperty(navigator, 'plugins',
                              {get: () => [1, 2, 3, 4, 5]});
        window.chrome = window.chrome || {runtime: {}};
    """

    def _headless(self) -> bool:
        if self.force_headed is True:
            return False
        return self.settings.headless_browser

    async def _ensure_playwright(self):
        if self._playwright is None:
            from playwright.async_api import async_playwright

            self._playwright = await async_playwright().start()
        return self._playwright

    async def _launch_browser(self):
        """Launch Chromium with stealth flags. Prefers the machine's real
        Chrome (harder to fingerprint) and falls back to bundled Chromium."""
        pw = await self._ensure_playwright()
        for channel in ("chrome", None):
            try:
                return await pw.chromium.launch(
                    headless=self._headless(),
                    channel=channel,
                    args=self.STEALTH_ARGS,
                )
            except Exception:
                if channel is None:
                    raise
        raise RuntimeError("unreachable")

    async def new_page(self):
        """Launch (once) a stealth-hardened browser and return a fresh page."""
        if self._browser is None:
            self._browser = await self._launch_browser()
        ua = random.choice(USER_AGENTS)
        context = await self._browser.new_context(
            user_agent=ua.replace("HeadlessChrome", "Chrome"),
            locale="en-AU",
            timezone_id="Australia/Sydney",
            viewport={"width": 1440, "height": 900},
        )
        await context.add_init_script(self.STEALTH_INIT_JS)
        return await context.new_page()

    async def humanize(self, page, scrolls: int = 3) -> None:
        """A little human-like activity so lazy-loaded cards render and
        behavioural bot checks see mouse/scroll movement."""
        try:
            await page.wait_for_load_state("networkidle", timeout=8_000)
        except Exception:
            pass
        for i in range(scrolls):
            await page.mouse.move(
                random.randint(200, 1200), random.randint(150, 800)
            )
            await page.mouse.wheel(0, random.randint(1500, 2600))
            await page.wait_for_timeout(random.randint(700, 1600))

    @staticmethod
    async def looks_blocked(page) -> bool:
        """Detect an interstitial bot-check / access-denied page."""
        markers = (
            "verify you are human", "are you a robot", "access denied",
            "attention required", "px-captcha", "captcha-delivery",
            "unusual traffic", "/cdn-cgi/challenge",
        )
        try:
            html = (await page.content()).lower()
        except Exception:
            return False
        return any(m in html for m in markers)

    async def new_persistent_page(self, profile: str):
        """Page in a persistent browser profile (cookies survive between
        scans). Used for sites where the user logs in once, e.g. Facebook.
        The profile lives in data/browser_profiles/<profile>/ — isolated
        from the user's real browser.

        The context is launched once per scraper instance and reused: a
        profile directory can only be opened by one browser at a time, so
        launching per search (one per saved search) fails on the second
        one with a misleading "Executable doesn't exist" error.
        """
        if self._persistent_context is None:
            self._persistent_context = await self._launch_persistent(profile)
        return await self._persistent_context.new_page()

    async def _launch_persistent(self, profile: str):
        from app.config import BASE_DIR

        pw = await self._ensure_playwright()
        profile_dir = BASE_DIR / "data" / "browser_profiles" / profile
        profile_dir.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None
        for channel in ("chrome", None):
            try:
                context = await pw.chromium.launch_persistent_context(
                    str(profile_dir),
                    headless=self._headless(),
                    channel=channel,
                    args=self.STEALTH_ARGS,
                    locale="en-AU",
                    timezone_id="Australia/Sydney",
                    viewport={"width": 1440, "height": 900},
                )
            except Exception as exc:
                # Log rather than swallow — the fallback's error is often
                # less informative than the first attempt's.
                logger.warning(
                    "[%s] persistent browser launch failed (channel=%s): %s",
                    self.name, channel or "bundled",
                    str(exc).strip().splitlines()[0][:160],
                )
                last_error = exc
                continue
            await context.add_init_script(self.STEALTH_INIT_JS)
            return context
        assert last_error is not None
        raise last_error

    # ------------------------------------------------------------------ #
    # Shared parsing utilities
    # ------------------------------------------------------------------ #

    @staticmethod
    def climb_to_card(link, link_selector: str, max_up: int = 6):
        """Walk up from a listing link to its card container, stopping
        before a parent that also contains *other* listings' links (which
        would bleed neighbouring cards' text into this one)."""
        own_href = link.get("href")
        card = link
        for _ in range(max_up):
            parent = card.parent
            if parent is None or parent.name in ("body", "html", "[document]"):
                break
            other = {
                a.get("href") for a in parent.select(link_selector)
            } - {own_href}
            if other:
                break
            card = parent
        return card

    @staticmethod
    def parse_int(raw: str | None) -> int | None:
        if not raw:
            return None
        digits = re.sub(r"[^\d]", "", raw)
        return int(digits) if digits else None

    @staticmethod
    def parse_year(text: str) -> int | None:
        m = re.search(r"\b(19[5-9]\d|20[0-4]\d)\b", text)
        return int(m.group(1)) if m else None

    @staticmethod
    def parse_relative_date(raw: str | None) -> datetime | None:
        """'18 minutes ago', '2 days ago', 'yesterday' -> datetime."""
        if not raw:
            return None
        raw = raw.lower().strip()
        now = datetime.now(timezone.utc)
        if "just now" in raw or "moments ago" in raw:
            return now
        if "yesterday" in raw:
            return now - timedelta(days=1)
        m = re.search(
            r"(\d+)\s*(minute|min|hour|hr|day|week|month)", raw
        )
        if not m:
            return None
        n = int(m.group(1))
        unit = m.group(2)
        factor = {
            "minute": timedelta(minutes=1), "min": timedelta(minutes=1),
            "hour": timedelta(hours=1), "hr": timedelta(hours=1),
            "day": timedelta(days=1), "week": timedelta(weeks=1),
            "month": timedelta(days=30),
        }[unit]
        return now - n * factor

    @staticmethod
    def guess_state(text: str | None) -> str | None:
        if not text:
            return None
        m = re.search(
            r"\b(QLD|NSW|VIC|SA|WA|TAS|NT|ACT)\b", text, re.IGNORECASE
        )
        return m.group(1).upper() if m else None

    @staticmethod
    def guess_postcode(text: str | None) -> str | None:
        if not text:
            return None
        m = re.search(r"\b([0-9]{4})\b", text)
        return m.group(1) if m else None

    # ------------------------------------------------------------------ #
    # The contract
    # ------------------------------------------------------------------ #

    @abc.abstractmethod
    async def search(self, criteria: SearchCriteria) -> list[Listing]:
        """Run one search on the site and return normalized listings."""
        raise NotImplementedError
