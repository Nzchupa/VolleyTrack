"""Tests for SQLite connection pragmas.

DE: Tests für die SQLite-Verbindungs-Pragmas.
"""

from __future__ import annotations

from sqlalchemy import create_engine, text

from volleytrack.db.session import configure_sqlite


def test_configure_sqlite_enables_wal_and_busy_timeout(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'p.db'}")
    configure_sqlite(engine)
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 5000
