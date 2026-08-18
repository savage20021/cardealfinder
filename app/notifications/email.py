"""HTML email notifications via SMTP (aiosmtplib).

Works with any SMTP provider. For Gmail, create an App Password
(myaccount.google.com/apppasswords) and use it as SMTP_PASSWORD.
"""

from __future__ import annotations

import logging
from email.message import EmailMessage
from html import escape

import aiosmtplib

from app.config import get_settings
from app.notifications.base import MatchNotification, Notifier

logger = logging.getLogger(__name__)


class EmailNotifier(Notifier):
    name = "email"

    async def send(self, notifications: list[MatchNotification]) -> None:
        settings = get_settings()
        if not settings.smtp_username:
            logger.warning("Email enabled but SMTP_USERNAME not set")
            return
        default = _split_addresses(settings.email_to)

        # A search can name its own recipients, so send one email per
        # distinct recipient set — a mate only gets the searches they
        # actually asked for.
        groups: dict[tuple[str, ...], list[MatchNotification]] = {}
        for n in notifications:
            addrs = tuple(n.recipients) if n.recipients else tuple(default)
            if not addrs:
                continue
            groups.setdefault(addrs, []).append(n)

        if not groups:
            logger.warning(
                "Email enabled but no recipients configured (set EMAIL_TO "
                "or per-search recipients)"
            )
            return

        for addrs, batch in groups.items():
            await self._send_batch(list(addrs), batch, settings)

    async def _send_batch(
        self, recipients: list[str], notifications: list[MatchNotification],
        settings,
    ) -> None:
        n = len(notifications)
        best = notifications[0]
        sender = settings.email_from or settings.smtp_username

        msg = EmailMessage()
        msg["From"] = sender
        # Recipients go in the SMTP envelope only — never in a header — so
        # nobody on the list can see anyone else's address.
        msg["To"] = sender
        msg["Subject"] = (
            f"🚗 {n} car match{'es' if n != 1 else ''} — "
            f"best: {best.listing.title[:60]}"
        )
        msg.set_content("\n\n".join(_plain_block(x) for x in notifications))
        msg.add_alternative(_html_body(notifications), subtype="html")

        await aiosmtplib.send(
            msg,
            sender=sender,
            recipients=recipients,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=settings.smtp_password,
            start_tls=settings.smtp_port == 587,
            use_tls=settings.smtp_port == 465,
            timeout=30,
        )
        logger.info("Email sent to %d recipient(s) (%d matches)",
                    len(recipients), n)


def _split_addresses(raw: str) -> list[str]:
    return [a.strip() for a in (raw or "").split(",") if a.strip()]


def _plain_block(n: MatchNotification) -> str:
    l = n.listing
    lines = [
        n.headline,
        f"Price: ${l.price:,}" if l.price else "Price: contact seller",
        f"Odometer: {l.odometer_km:,} km" if l.odometer_km else "",
        f"Location: {l.location or l.state or 'unknown'}",
        f"Site: {l.source} | Seller: {l.seller_type.value}",
        f"Matched search: {n.search_name}",
        "Why: " + "; ".join(n.reasons[:6]),
        l.url,
    ]
    return "\n".join(x for x in lines if x)


def _html_body(notifications: list[MatchNotification]) -> str:
    cards = "".join(_html_card(n) for n in notifications)
    return f"""
    <html><body style="font-family:Segoe UI,Arial,sans-serif;
                       background:#f4f5f7;padding:16px;">
      <h2 style="color:#1a1a2e;">Car Deal Finder —
          {len(notifications)} match{'es' if len(notifications) != 1 else ''}
      </h2>
      {cards}
      <p style="color:#888;font-size:12px;">
        Ranked by deal score. Sent automatically by Car Deal Finder.
      </p>
    </body></html>
    """


def _html_card(n: MatchNotification) -> str:
    l = n.listing
    img = (
        f'<img src="{escape(l.image_urls[0], quote=True)}" width="280" '
        f'style="border-radius:8px;display:block;margin-bottom:8px;">'
        if l.image_urls else ""
    )
    badge_colour = {"new": "#2e7d32", "price_drop": "#e65100",
                    "updated": "#1565c0",
                    "backfill": "#6a1b9a"}.get(n.match_type, "#555")
    score = (
        f'<span style="background:#1a1a2e;color:#ffd700;padding:2px 10px;'
        f'border-radius:12px;font-weight:bold;">'
        f'{n.deal_score:.1f}/10</span>'
        if n.deal_score is not None else ""
    )
    market = (
        f"<li>Estimated market value: ~${n.market_value:,}</li>"
        if n.market_value else ""
    )
    reasons = "".join(f"<li>{escape(r)}</li>" for r in n.reasons[:8])
    facts = " · ".join(x for x in [
        f"${l.price:,}" if l.price else "POA",
        f"{l.odometer_km:,} km" if l.odometer_km else None,
        escape(l.location or l.state or ""),
        f"{escape(l.source)} ({l.seller_type.value})",
    ] if x)
    return f"""
    <div style="background:#fff;border-radius:10px;padding:16px;
                margin-bottom:14px;box-shadow:0 1px 4px rgba(0,0,0,.08);">
      <div style="margin-bottom:6px;">
        <span style="background:{badge_colour};color:#fff;padding:2px 10px;
                     border-radius:12px;font-size:12px;font-weight:bold;">
          {n.match_type.replace('_', ' ').upper()}</span> {score}
      </div>
      {img}
      <h3 style="margin:4px 0;">
        <a href="{escape(l.url, quote=True)}"
           style="color:#16408a;text-decoration:none;">
           {escape(l.title)}</a>
      </h3>
      <p style="margin:4px 0;color:#333;">{facts}</p>
      <ul style="margin:6px 0;color:#444;font-size:14px;">
        {market}{reasons}
      </ul>
      <a href="{escape(l.url, quote=True)}"
         style="display:inline-block;background:#16408a;color:#fff;
                padding:8px 18px;border-radius:6px;text-decoration:none;">
         View listing</a>
    </div>
    """
