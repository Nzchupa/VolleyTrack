"""Tests for Settings.

DE: Tests für Settings.
"""

from volleytrack.core.config import Settings


def test_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.MODE == "local"
    assert s.HOST == "127.0.0.1"
    assert s.PORT == 8000
    assert s.LOG_LEVEL == "INFO"
    assert s.is_local_mode is True


def test_data_dir_defaults_to_repo_root_data() -> None:
    s = Settings(_env_file=None)
    assert s.DATA_DIR.is_absolute()
    assert s.DATA_DIR.name == "data"


def test_env_vars_override_defaults(monkeypatch) -> None:
    monkeypatch.setenv("MODE", "server")
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv("DATABASE_URL", "sqlite:////tmp/override.db")

    s = Settings(_env_file=None)
    assert s.MODE == "server"
    assert s.PORT == 9000
    assert s.DATABASE_URL == "sqlite:////tmp/override.db"
    assert s.is_local_mode is False
