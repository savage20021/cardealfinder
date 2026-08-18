"""Notification interfaces shared by all channels."""

from __future__ import annotations

import abc
from dataclasses import dataclass, field

from app.models import Listing


@dataclass
class MatchNotification:
    """Everything a channel needs to describe one matched listing."""

    match_id: int
    listing: Listing
    search_name: str
    match_type: str  # new | price_drop | updated | backfill
    deal_score: float | None = None
    market_value: int | None = None
    reasons: list[str] = field(default_factory=list)
    #: email addresses for this match's search; empty = default EMAIL_TO
    recipients: list[str] = field(default_factory=list)

    @property
    def headline(self) -> str:
        prefix = {
            "new": "NEW",
            "price_drop": "PRICE DROP",
            "updated": "UPDATED",
            # Not newly listed — it started matching because the search
            # changed. Saying "NEW" here would be misleading.
            "backfill": "NOW MATCHES",
        }.get(self.match_type, "MATCH")
        score = (
            f" — Deal score {self.deal_score:.1f}/10"
            if self.deal_score is not None else ""
        )
        return f"[{prefix}] {self.listing.title}{score}"


class Notifier(abc.ABC):
    """A notification channel. Implementations must be independent: one
    channel failing (or being disabled) never affects the others."""

    name: str = "base"

    @abc.abstractmethod
    async def send(self, notifications: list[MatchNotification]) -> None:
        """Deliver a batch of match notifications (best first)."""
        raise NotImplementedError
