"""Database engine and session management.

DE: Datenbank-Engine und Session-Verwaltung.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from volleytrack.core.config import get_settings

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Return the process-wide SQLAlchemy engine (created lazily).

    DE: Die prozessweite SQLAlchemy-Engine zurückgeben (lazy erzeugt).
    """
    global _engine
    if _engine is None:
        settings = get_settings()
        # check_same_thread=False: FastAPI may reuse one connection across threads.
        _engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the process-wide session factory.

    DE: Die prozessweite Session-Factory zurückgeben.
    """
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)
    return _SessionLocal


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a scoped database session.

    DE: FastAPI-Dependency, die eine Session liefert.
    """
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
