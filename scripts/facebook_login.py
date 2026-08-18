"""One-time Facebook login for the Marketplace scraper.

Opens a real, visible browser window using the SAME persistent profile the
scraper uses (data/browser_profiles/facebook/). Log in normally — including
any 2FA — then press Enter here. Your session cookies are saved to the
profile, so every later scan reuses them and Marketplace search actually
filters by your query and price.

Usage:  python scripts/facebook_login.py

Notes:
  * Automated collection is against Facebook's Terms of Service. You do this
    on your own account at your own risk. Keep scan intervals gentle.
  * Nothing is uploaded anywhere — the profile stays on this machine.
  * To sign out / reset, delete data/browser_profiles/facebook/.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import BASE_DIR  # noqa: E402

PROFILE_DIR = BASE_DIR / "data" / "browser_profiles" / "facebook"

#: how long to leave the window open waiting for you to finish logging in.
#: Generous on purpose — it costs nothing to wait, and a window that closes
#: while you're still finding your password is just annoying.
TIMEOUT_MINUTES = 20
POLL_SECONDS = 2


async def main() -> int:
    from playwright.async_api import async_playwright

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Using profile: {PROFILE_DIR}")

    async with async_playwright() as pw:
        context = None
        for channel in ("chrome", None):
            try:
                context = await pw.chromium.launch_persistent_context(
                    str(PROFILE_DIR),
                    headless=False,  # must be visible so you can log in
                    channel=channel,
                    args=["--disable-blink-features=AutomationControlled"],
                    locale="en-AU",
                    timezone_id="Australia/Sydney",
                    viewport={"width": 1440, "height": 900},
                )
                break
            except Exception as exc:
                if channel is None:
                    print(f"Could not launch a browser: {exc}")
                    return 1
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://www.facebook.com/login",
                        wait_until="domcontentloaded")

        print("\n" + "=" * 64)
        print("A browser window is open. Log into Facebook there, including")
        print("any 2FA. Nothing you type goes anywhere except Facebook —")
        print("the session is saved locally and never leaves this machine.")
        print("")
        print(f"Waiting up to {TIMEOUT_MINUTES} minutes for you to finish...")
        print("=" * 64 + "\n")

        # Poll for the login cookie rather than blocking on input(), so this
        # works whether or not the terminal can accept keystrokes.
        logged_in = False
        deadline = TIMEOUT_MINUTES * 60
        waited = 0
        while waited < deadline:
            cookies = await context.cookies("https://www.facebook.com")
            if any(c["name"] == "c_user" for c in cookies):
                logged_in = True
                break
            try:
                if page.is_closed():
                    print("Browser window closed before login completed.")
                    break
            except Exception:
                break
            await asyncio.sleep(POLL_SECONDS)
            waited += POLL_SECONDS
            if waited % 30 == 0:
                print(f"  ...still waiting ({waited // 60}m {waited % 60}s)")

        if logged_in:
            # Give Facebook a moment to finish writing session cookies.
            await asyncio.sleep(3)
        try:
            await context.close()  # closing is what flushes cookies to disk
        except Exception:
            pass

        if logged_in:
            print("\n✓ Logged-in session saved to:")
            print(f"    {PROFILE_DIR}")
            print("  Facebook scans will use it from now on. You should not")
            print("  need to do this again unless you log out or Facebook")
            print("  expires the session.")
            return 0
        print("\n✗ No logged-in session detected (no c_user cookie).")
        print("  Nothing was saved. Run this again when you're ready.")
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
