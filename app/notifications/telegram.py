"""Telegram notifications via the Bot API (plain HTTPS, no extra deps).

Setup: message @BotFather -> /newbot -> copy the token into
TELEGRAM_BOT_TOKEN. Message your new bot once, then get your chat id from
https://api.telegram.org/bot<TOKEN>/getUpdates and set TELEGRAM_CHAT_ID.
"""

from __future__ import annotations

import logging
from html import escape

import httpx

from app.config import get_settings
from app.notifications.base import MatchNotification, Notifier

logger = logging.getLogger(__name__)

API = "https://api.telegram.org"


class TelegramNotifier(Notifier):
    name = "telegram"

    async def send(self, notifications: list[MatchNotification]) -> None:
        settings = get_settings()
        if not (settings.telegram_bot_token and settings.telegram_chat_id):
            logger.warning(
                "Telegram enabled but TELEGRAM_BOT_TOKEN/CHAT_ID not set"
            )
            return
        async with httpx.AsyncClient(timeout=30) as client:
            for n in notifications:
                await self._send_one(client, settings, n)

    async def _send_one(
        self, client: httpx.AsyncClient, settings, n: MatchNotification
    ) -> None:
        text = self._format(n)
        photo = n.listing.image_urls[0] if n.listing.image_urls else None
        token = settings.telegram_bot_token
        try:
            if photo:
                resp = await client.post(
                    f"{API}/bot{token}/sendPhoto",
                    json={
                        "chat_id": settings.telegram_chat_id,
                        "photo": photo,
                        "caption": text[:1024],
                        "parse_mode": "HTML",
                    },
                )
                if resp.status_code == 200:
                    return
                # Photo URL rejected — fall through to a text message.
            resp = await client.post(
                f"{API}/bot{token}/sendMessage",
                json={
                    "chat_id": settings.telegram_chat_id,
                    "text": text[:4096],
                    "parse_mode": "HTML",
                    "disable_web_page_preview": False,
                },
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("Telegram send failed: %s", exc)
            raise

    @staticmethod
    def _format(n: MatchNotification) -> str:
        l = n.listing
        badge = {"new": "🆕", "price_drop": "📉", "updated": "✏️",
                 "backfill": "🔎"}.get(n.match_type, "🚗")
        score = (
            f"⭐ <b>Deal score {n.deal_score:.1f}/10</b>\n"
            if n.deal_score is not None else ""
        )
        market = (
            f"💰 Market value ~${n.market_value:,}\n" if n.market_value else ""
        )
        facts = [
            f"💵 ${l.price:,}" if l.price else "💵 Contact seller",
            f"🛣 {l.odometer_km:,} km" if l.odometer_km else None,
            f"📍 {escape(l.location or l.state or 'Unknown')}",
            f"🌐 {escape(l.source)} · {l.seller_type.value}",
        ]
        reasons = "\n".join(f"• {escape(r)}" for r in n.reasons[:6])
        return (
            f"{badge} <b>{escape(l.title)}</b>\n"
            f"{score}{market}"
            + "\n".join(x for x in facts if x)
            + f"\n\n<b>Why it matched</b> ({escape(n.search_name)}):\n"
            f"{reasons}\n\n"
            f'<a href="{escape(l.url, quote=True)}">Open listing →</a>'
        )
