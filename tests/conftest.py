"""Test fixtures: run everything against a throwaway SQLite database."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

# Point the app at a temp DB *before* any app import creates the engine.
_tmpdir = tempfile.mkdtemp(prefix="cdf-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmpdir) / 'test.db'}"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.database import get_session, init_db  # noqa: E402
from app.database.repository import Repository  # noqa: E402
from app.models import FuelType, Listing, SellerType, Transmission  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database():
    init_db()


@pytest.fixture(autouse=True)
def _isolated_state(monkeypatch, tmp_path):
    """Never let tests read/write the real data/state.json."""
    from app.services import state as state_service

    monkeypatch.setattr(state_service, "STATE_FILE", tmp_path / "state.json")


@pytest.fixture
def repo():
    with get_session() as session:
        yield Repository(session)


def make_listing(**overrides) -> Listing:
    """A valid Hilux listing; override any field per-test."""
    defaults = dict(
        source="demo",
        source_listing_id="test-1",
        url="https://example.invalid/test-1",
        title="2019 Toyota Hilux SR5 4x4 Dual Cab",
        make="Toyota",
        model="Hilux",
        variant="SR5",
        year=2019,
        price=42_990,
        odometer_km=88_000,
        transmission=Transmission.AUTOMATIC,
        fuel_type=FuelType.DIESEL,
        drive_type="4x4",
        seller_type=SellerType.PRIVATE,
        location="Sydney",
        state="NSW",
        postcode="2000",
        description="One owner, full service history, bullbar and tow bar.",
        date_listed=datetime.now(timezone.utc) - timedelta(hours=2),
    )
    defaults.update(overrides)
    return Listing(**defaults)
