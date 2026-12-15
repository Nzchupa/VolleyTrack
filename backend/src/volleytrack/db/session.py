"""Database engine and session management.

DE: Datenbank-Engine und Session-Verwaltung.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from volleytrack.core.config import get_settings

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def configure_sqlite(engine: Engine) -> None:
    """Set per-connection SQLite pragmas: WAL journal and a busy timeout.

    The API and the worker write the same file from two processes; without WAL and a
    busy timeout a progress commit can fail with "database is locked".
    ``foreign_keys`` stays off for now: the delete paths do not cascade yet (see
    docs/progress/fixes-log.md, item 14).
    DE: SQLite-Pragmas pro Verbindung: WAL und Busy-Timeout, da API und Worker dieselbe
    Datei aus zwei Prozessen schreiben. ``foreign_keys`` bleibt vorerst aus.
    """
    if engine.dialect.name != "sqlite":
        return

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_connection, _record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=5000")
            # In-memory databases cannot use WAL; the pragma is a no-op there.
            # DE: In-Memory-Datenbanken können kein WAL; dort wirkungslos.
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


def get_engine() -> Engine:
    """Return the process-wide SQLAlchemy engine (created lazily).

    DE: Die prozessweite SQLAlchemy-Engine zurückgeben (lazy erzeugt).
    """
    global _engine
    if _engine is None:
        settings = get_settings()
        # check_same_thread=False: FastAPI may reuse one connection across threads.
        _engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
        configure_sqlite(_engine)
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
