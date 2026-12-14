"""Integration test: Alembic migrations create the schema and seed the local user.

DE: Integrationstest: Alembic-Migrationen erzeugen das Schema und den local-Benutzer.
"""

from __future__ import annotations

from pathlib import Path

import alembic.command
import alembic.config
from sqlalchemy import create_engine, text

from volleytrack.core.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
MIGRATIONS_DIR = BACKEND_DIR / "src" / "volleytrack" / "db" / "migrations"


def _alembic_config() -> alembic.config.Config:
    cfg = alembic.config.Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


def test_upgrade_seeds_local_user_and_downgrade_cleans_up(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "app.db"
    url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()

    cfg = _alembic_config()
    alembic.command.upgrade(cfg, "head")

    engine = create_engine(url)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT username, role FROM users")).mappings().one()
        assert row["username"] == "local"
        assert row["role"] == "admin"

    alembic.command.downgrade(cfg, "base")
    with create_engine(url).connect() as conn:
        tables = (
            conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='users'"))
            .scalars()
            .all()
        )
        assert tables == []
