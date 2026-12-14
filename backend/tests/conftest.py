"""Shared pytest fixtures.

DE: Gemeinsame pytest-Fixtures.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from volleytrack.core.config import Settings
from volleytrack.main import create_app


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Isolated settings pointing at a temp data dir (no real .env / DB)."""
    return Settings(
        MODE="local",
        DATA_DIR=tmp_path / "data",
        DATABASE_URL=f"sqlite:///{tmp_path / 'data' / 'test.db'}",
        _env_file=None,
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    """FastAPI test client built from an app with isolated settings."""
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
