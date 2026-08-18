"""Interactive Telegram setup for Car Deal Finder.

What this does for you:
  1. Validates your bot token
  2. Waits for you to message the bot, then works out your chat id
  3. Writes TELEGRAM_* settings into .env (leaving everything else alone)
  4. Sends a test message, plus a real sample alert if you have matches

What you have to do first (about 30 seconds, in the Telegram app):
  1. Message @BotFather
  2. Send /newbot, pick a name, then a username ending in "bot"
  3. Copy the token it gives you (looks like 1234567890:AAE...)

Usage:
    python scripts/setup_telegram.py
    python scripts/setup_telegram.py 1234567890:AAE...   (token as argument)

Your token is written straight to the local .env file and is never sent
anywhere except api.telegram.org.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402

from _env_file import upsert_env  # noqa: E402

from app.config import BASE_DIR  # noqa: E402

ENV_PATH = BASE_DIR / ".env"
API = "https://api.telegram.org"
POLL_SECONDS = 3
WAIT_MINUTES = 10


async def validate_token(client: httpx.AsyncClient, token: str) -> str | None:
    """Return the bot's @username, or None if the token is bad."""
    try:
        resp = await client.get(f"{API}/bot{token}/getMe", timeout=20)
    except httpx.HTTPError as exc:
        print(f"  Could not reach Telegram: {exc}")
        return None
    if resp.status_code == 401:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    if not data.get("ok"):
        return None
    return data["result"].get("username")


async def discover_chat_id(
    client: httpx.AsyncClient, token: str
) -> tuple[str, str] | None:
    """Poll getUpdates until the user messages the bot.

    Returns (chat_id, display_name)."""
    waited = 0
    while waited < WAIT_MINUTES * 60:
        try:
            resp = await client.get(
                f"{API}/bot{token}/getUpdates", timeout=20
            )
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            data = {}
        for update in reversed(data.get("result", []) or []):
            message = (
                update.get("message")
                or update.get("edited_message")
                or update.get("channel_post")
                or {}
            )
            chat = message.get("chat") or {}
            if chat.get("id") is not None:
                name = (
                    chat.get("first_name")
                    or chat.get("title")
                    or chat.get("username")
                    or "you"
                )
                return str(chat["id"]), name
        await asyncio.sleep(POLL_SECONDS)
        waited += POLL_SECONDS
        if waited % 30 == 0:
            print(f"  ...still waiting for your message ({waited}s)")
    return None


async def send_sample_alert() -> bool:
    """Send a real notification built from the best match in the database,
    so you can see exactly what alerts will look like."""
    from app.database import Repository, get_session
    from app.models import Listing
    from app.notifications.base import MatchNotification
    from app.notifications.telegram import TelegramNotifier

    with get_session() as session:
        matches = Repository(session).recent_matches(50)
        if not matches:
            return False
        best = max(matches, key=lambda m: m.deal_score or 0)
        notification = MatchNotification(
            match_id=best.id,
            listing=Listing(**best.listing.data),
            search_name=f"{best.search.name} (sample)",
            match_type=best.match_type,
            deal_score=best.deal_score,
            reasons=list(best.reasons or [])[:5],
        )
    await TelegramNotifier().send([notification])
    return True


async def main() -> int:
    print("\nCar Deal Finder — Telegram setup\n" + "=" * 46)

    token = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
    if not token:
        print("\nIn Telegram: message @BotFather, send /newbot, follow the")
        print("prompts, then copy the token it gives you.\n")
        try:
            token = input("Paste your bot token here: ").strip()
        except EOFError:
            print("\nNo input available. Re-run with the token as an")
            print("argument:  python scripts/setup_telegram.py <TOKEN>")
            return 1
    token = re.sub(r"^bot", "", token).strip()
    if not token:
        print("No token given — nothing to do.")
        return 1

    async with httpx.AsyncClient() as client:
        print("\nChecking the token...")
        username = await validate_token(client, token)
        if username is None:
            print("✗ Telegram rejected that token. Copy it again from")
            print("  @BotFather — it should look like 1234567890:AAE...")
            return 1
        print(f"✓ Connected to @{username}")

        print(f"\nNow open Telegram, find @{username}, and send it any")
        print("message (just 'hi' is fine). That's how I learn your chat id.")
        print("Waiting...\n")
        found = await discover_chat_id(client, token)
        if found is None:
            print("✗ Never saw a message. Run this again when you're ready.")
            return 1
        chat_id, name = found
        print(f"✓ Got it — chat id {chat_id} ({name})")

        upsert_env(ENV_PATH, {
            "TELEGRAM_ENABLED": "true",
            "TELEGRAM_BOT_TOKEN": token,
            "TELEGRAM_CHAT_ID": chat_id,
        })
        print(f"✓ Saved to {ENV_PATH}")

        await client.post(
            f"{API}/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": (
                    "✅ <b>Car Deal Finder connected.</b>\n"
                    "You'll get an alert here whenever a car matches one of "
                    "your searches, best deals first."
                ),
                "parse_mode": "HTML",
            },
            timeout=20,
        )
        print("✓ Test message sent — check Telegram")

    # Settings are cached per-process, so re-read them for the sample send.
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        if await send_sample_alert():
            print("✓ Sample car alert sent so you can see the format")
    except Exception as exc:
        print(f"  (Skipped sample alert: {exc})")

    print("\n" + "=" * 46)
    print("Done. Restart the app so it picks up the new settings:")
    print("  Stop-ScheduledTask -TaskName CarDealFinder; "
          "Start-ScheduledTask -TaskName CarDealFinder")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
