"""Shared pytest fixtures.

DE: Gemeinsame pytest-Fixtures.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from volleytrack.core.config import Settings
from volleytrack.db.models import Base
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
def app(settings: Settings):
    """FastAPI app built from isolated settings."""
    return create_app(settings)


@pytest.fixture
def client(app) -> TestClient:
    """FastAPI test client (no DB override)."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db_engine(tmp_path):
    """In-memory-ish SQLite engine with the full schema (for dependency overrides)."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'me.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine) -> Session:
    """A session on the test DB."""
    factory = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    session = factory()
    yield session
    session.close()


@pytest.fixture
def sample_video(tmp_path) -> Path:
    """A tiny synthetic MP4 (ffmpeg testsrc, 25 frames) — no network, no GPU."""
    path = tmp_path / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=25",
            "-frames:v",
            "25",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path
