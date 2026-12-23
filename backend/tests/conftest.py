"""Shared pytest fixtures.

DE: Gemeinsame pytest-Fixtures.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from volleytrack.core.config import Settings
from volleytrack.core.storage import LocalStorage, get_storage
from volleytrack.db.models import Base, User
from volleytrack.db.session import get_db
from volleytrack.main import create_app


@pytest.fixture(autouse=True)
def _no_networks(monkeypatch) -> None:
    """Tests never download weights; those about looks bring their own networks.

    DE: Tests laden nie Gewichte herunter; Tests zum Aussehen bringen eigene Netze mit.
    """
    monkeypatch.setenv("PLAYER_LOOKS", "false")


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


def make_sample_video(path: Path, frames: int = 25) -> Path:
    """Write a tiny synthetic MP4 (ffmpeg testsrc, 25 fps) — no network, no GPU."""
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=25",
            "-frames:v",
            str(frames),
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


@pytest.fixture
def sample_video(tmp_path) -> Path:
    """A tiny synthetic MP4 with 25 frames (1 s)."""
    return make_sample_video(tmp_path / "sample.mp4")


@pytest.fixture
def long_sample_video(tmp_path) -> Path:
    """A synthetic MP4 with 50 frames (2 s), long enough to survive the 1 s track filter."""
    return make_sample_video(tmp_path / "sample_long.mp4", frames=50)


@pytest.fixture
def make_video():
    """``make_sample_video(path, frames=…)`` for tests that need another length."""
    return make_sample_video


@pytest.fixture
def api(tmp_path) -> SimpleNamespace:
    """API client on a temp DB and storage, with the local user and a second owner."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        MODE="local",
        DATA_DIR=data_dir,
        DATABASE_URL=f"sqlite:///{data_dir / 'test.db'}",
        _env_file=None,
    )
    app = create_app(settings)

    engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    session.add(User(username="local", role="admin"))
    session.add(User(username="other", role="admin"))
    session.commit()

    def override_get_db():
        yield session

    storage = LocalStorage(tmp_path / "storage")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage] = lambda: storage

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, session=session, storage=storage)

    session.close()
    engine.dispose()
