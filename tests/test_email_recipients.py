"""Email fan-out: recipients are BCC'd, and each search goes only to its
own people."""

from __future__ import annotations

import pytest

from app.notifications.base import MatchNotification
from app.notifications.email import EmailNotifier
from tests.conftest import make_listing


def _notification(search: str, recipients: list[str]) -> MatchNotification:
    return MatchNotification(
        match_id=1,
        listing=make_listing(),
        search_name=search,
        match_type="new",
        deal_score=8.0,
        recipients=recipients,
    )


class _Capture:
    """Stands in for aiosmtplib.send and records what would be sent."""

    def __init__(self):
        self.sent: list[tuple[object, list[str]]] = []

    async def __call__(self, message, **kwargs):
        self.sent.append((message, list(kwargs.get("recipients") or [])))


@pytest.fixture
def capture(monkeypatch):
    cap = _Capture()
    monkeypatch.setattr("app.notifications.email.aiosmtplib.send", cap)
    return cap


@pytest.fixture(autouse=True)
def smtp_settings(monkeypatch):
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("SMTP_USERNAME", "me@example.com")
    monkeypatch.setenv("EMAIL_FROM", "me@example.com")
    monkeypatch.setenv("EMAIL_TO", "me@example.com")
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_recipients_are_not_exposed_in_headers(capture):
    await EmailNotifier().send([
        _notification("Hilux", ["me@example.com", "dave@example.com"])
    ])

    assert len(capture.sent) == 1
    message, envelope = capture.sent[0]
    # Everyone is reached...
    assert set(envelope) == {"me@example.com", "dave@example.com"}
    # ...but nobody's address leaks through a visible header.
    headers = " ".join(
        str(message.get(h) or "") for h in ("To", "Cc", "Bcc")
    )
    assert "dave@example.com" not in headers
    assert message.get("Bcc") is None


@pytest.mark.asyncio
async def test_each_search_goes_only_to_its_own_recipients(capture):
    await EmailNotifier().send([
        _notification("Hilux", ["me@example.com", "dave@example.com"]),
        _notification("Corolla", ["me@example.com", "sarah@example.com"]),
    ])

    assert len(capture.sent) == 2
    envelopes = [set(e) for _, e in capture.sent]
    assert {"me@example.com", "dave@example.com"} in envelopes
    assert {"me@example.com", "sarah@example.com"} in envelopes
    # Sarah must not receive the Hilux search, and Dave not the Corolla.
    for envelope in envelopes:
        assert not {"dave@example.com", "sarah@example.com"} <= envelope


@pytest.mark.asyncio
async def test_matches_sharing_recipients_are_batched(capture):
    await EmailNotifier().send([
        _notification("Hilux", ["dave@example.com"]),
        _notification("Ranger", ["dave@example.com"]),
    ])
    assert len(capture.sent) == 1  # one email, not two


@pytest.mark.asyncio
async def test_falls_back_to_default_email_to(capture):
    await EmailNotifier().send([_notification("Hilux", [])])
    assert len(capture.sent) == 1
    _, envelope = capture.sent[0]
    assert envelope == ["me@example.com"]


@pytest.mark.asyncio
async def test_sends_nothing_when_no_recipients_anywhere(capture, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("EMAIL_TO", "")
    get_settings.cache_clear()
    await EmailNotifier().send([_notification("Hilux", [])])
    assert capture.sent == []
