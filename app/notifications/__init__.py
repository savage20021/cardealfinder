"""Notification channel registry.

To add a channel (Discord, SMS, ...): subclass `Notifier`, then wire it
into `build_notifiers` behind its own enable flag.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.notifications.base import MatchNotification, Notifier
from app.notifications.email import EmailNotifier
from app.notifications.telegram import TelegramNotifier

if TYPE_CHECKING:
    from app.services.state import RuntimeState

__all__ = [
    "Notifier",
    "MatchNotification",
    "EmailNotifier",
    "TelegramNotifier",
    "build_notifiers",
]


def build_notifiers(runtime: "RuntimeState") -> list[Notifier]:
    """Instantiate every channel currently enabled."""
    notifiers: list[Notifier] = []
    if runtime.email_on():
        notifiers.append(EmailNotifier())
    if runtime.telegram_on():
        notifiers.append(TelegramNotifier())
    return notifiers
