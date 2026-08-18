"""Engine/session management. SQLite now; swap DATABASE_URL for PostgreSQL later."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

_engine = None
_SessionLocal: sessionmaker | None = None


def _get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        settings = get_settings()
        url = settings.database_url
        if url.startswith("sqlite"):
            # Ensure the data directory exists before SQLite opens the file.
            db_path = url.split("sqlite:///")[-1]
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            _engine = create_engine(
                url, connect_args={"check_same_thread": False}
            )
        else:
            _engine = create_engine(url, pool_pre_ping=True)
        _SessionLocal = sessionmaker(
            bind=_engine, autoflush=False, expire_on_commit=False
        )
    return _engine


def init_db() -> None:
    """Create all tables. Idempotent."""
    from app.database import orm  # noqa: F401  (register models)

    orm.Base.metadata.create_all(_get_engine())


@contextmanager
def get_session() -> Iterator[Session]:
    """Session context manager: commits on success, rolls back on error."""
    _get_engine()
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
