"""SQLAlchemy ORM schema.

Tables
------
searches       user-defined search criteria (filters stored as JSON)
listings       every listing ever seen, keyed by uid = "<source>:<site id>"
price_history  one row per observed price per listing
matches        listing × search hits, with deal score and notification state
scan_logs      one row per scan run, with per-source stats and errors
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class SearchRow(Base):
    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="My search")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    criteria: Mapped[dict] = mapped_column(JSON)  # full SearchCriteria dump
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    matches: Mapped[list["MatchRow"]] = relationship(
        back_populates="search", cascade="all, delete-orphan"
    )


class ListingRow(Base):
    __tablename__ = "listings"

    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(50), index=True)
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    odometer_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    state: Mapped[str | None] = mapped_column(String(10), nullable=True)
    seller_type: Mapped[str] = mapped_column(String(20), default="unknown")
    content_hash: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict] = mapped_column(JSON)  # full normalized Listing dump
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    price_history: Mapped[list["PriceHistoryRow"]] = relationship(
        back_populates="listing", cascade="all, delete-orphan"
    )
    matches: Mapped[list["MatchRow"]] = relationship(
        back_populates="listing", cascade="all, delete-orphan"
    )


class PriceHistoryRow(Base):
    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id"), index=True
    )
    price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    listing: Mapped[ListingRow] = relationship(back_populates="price_history")


class MatchRow(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("listing_id", "search_id", name="uq_listing_search"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id"), index=True
    )
    search_id: Mapped[int] = mapped_column(
        ForeignKey("searches.id"), index=True
    )
    match_type: Mapped[str] = mapped_column(
        String(20), default="new"
    )  # new | price_drop | updated
    deal_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    matched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    notified_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    favourite: Mapped[bool] = mapped_column(Boolean, default=False)

    listing: Mapped[ListingRow] = relationship(back_populates="matches")
    search: Mapped[SearchRow] = relationship(back_populates="matches")


class ScanLogRow(Base):
    __tablename__ = "scan_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), default="running"
    )  # running | success | partial | failed
    trigger: Mapped[str] = mapped_column(String(20), default="scheduled")
    listings_found: Mapped[int] = mapped_column(Integer, default=0)
    new_matches: Mapped[int] = mapped_column(Integer, default=0)
    source_stats: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list] = mapped_column(JSON, default=list)
