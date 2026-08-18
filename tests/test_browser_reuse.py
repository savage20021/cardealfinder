"""A profile directory can only be opened by one browser at a time.

Launching a persistent context per saved search worked fine with one
search and broke the moment a second was added, with a misleading
"Executable doesn't exist" error. The context must be launched once and
reused for every search in a scan.
"""

import pytest

from app.scrapers.facebook import FacebookMarketplaceScraper


class FakeContext:
    def __init__(self):
        self.pages_created = 0
        self.init_scripts = 0
        self.closed = False

    async def new_page(self):
        self.pages_created += 1
        return f"page-{self.pages_created}"

    async def add_init_script(self, script):
        self.init_scripts += 1

    async def close(self):
        self.closed = True


class FakeChromium:
    def __init__(self):
        self.launches = 0
        self.contexts: list[FakeContext] = []

    async def launch_persistent_context(self, profile_dir, **kwargs):
        self.launches += 1
        # Mimic the real failure: a second concurrent open of the same
        # profile directory is refused.
        if any(not c.closed for c in self.contexts):
            raise RuntimeError(
                "Executable doesn't exist / profile already in use"
            )
        context = FakeContext()
        self.contexts.append(context)
        return context


class FakePlaywright:
    def __init__(self):
        self.chromium = FakeChromium()


@pytest.fixture
def scraper(monkeypatch):
    s = FacebookMarketplaceScraper()
    fake = FakePlaywright()

    async def _ensure():
        return fake

    monkeypatch.setattr(s, "_ensure_playwright", _ensure)
    return s, fake


@pytest.mark.asyncio
async def test_context_launched_once_and_reused(scraper):
    s, fake = scraper
    pages = [await s.new_persistent_page("facebook") for _ in range(3)]

    assert fake.chromium.launches == 1, "should launch one browser per scan"
    assert len(pages) == 3, "each search still gets its own page"
    assert len(set(pages)) == 3
    assert fake.chromium.contexts[0].pages_created == 3


@pytest.mark.asyncio
async def test_three_searches_do_not_trigger_the_lock_error(scraper):
    """Regression: the second search used to blow up here."""
    s, _ = scraper
    for _ in range(3):
        await s.new_persistent_page("facebook")  # must not raise


@pytest.mark.asyncio
async def test_init_script_applied_once_to_the_shared_context(scraper):
    s, fake = scraper
    await s.new_persistent_page("facebook")
    await s.new_persistent_page("facebook")
    assert fake.chromium.contexts[0].init_scripts == 1


@pytest.mark.asyncio
async def test_launch_failure_is_raised_not_swallowed(monkeypatch):
    s = FacebookMarketplaceScraper()

    class AlwaysFails:
        async def launch_persistent_context(self, *a, **kw):
            raise RuntimeError("no browser available")

    class PW:
        chromium = AlwaysFails()

    async def _ensure():
        return PW()

    monkeypatch.setattr(s, "_ensure_playwright", _ensure)
    with pytest.raises(RuntimeError, match="no browser available"):
        await s.new_persistent_page("facebook")
