"""The real app on a drawn match: migrated database, HTTP API, worker loop, real files.

Only the neural networks are replaced (see ``drawn_match.PixelDetector``). One match is
processed once per test run; every test gets its own copy of the data folder, so tests may
change and delete what they like.
DE: Die echte App mit einem gezeichneten Spiel; ersetzt sind nur die neuronalen Netze. Das
Spiel wird einmal je Testlauf verarbeitet, jeder Test bekommt eine eigene Kopie der Daten.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import alembic.command
import alembic.config
import pytest
from app_driver import App, Footage

from volleytrack.core.config import get_settings
from volleytrack.cv import ball as ball_cv
from volleytrack.cv import drawn_match as sm
from volleytrack.cv import eco
from volleytrack.db import session as db_session_module
from volleytrack.worker import processor as processor_module

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _open(data_dir: Path) -> None:
    """Point the app's process-wide settings and database at ``data_dir``.

    DE: Prozessweite Einstellungen und Datenbank der App auf ``data_dir`` richten.
    """
    engine = db_session_module._engine
    if engine is not None:
        engine.dispose()
    db_session_module._engine = db_session_module._SessionLocal = None
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def environment() -> Iterator[pytest.MonkeyPatch]:
    with pytest.MonkeyPatch.context() as patch:
        for module in (processor_module, eco):
            patch.setattr(module, "UltralyticsDetector", sm.PixelDetector)
        patch.setattr(ball_cv, "UltralyticsBallDetector", sm.PixelBallDetector)
        patch.setenv("PLAYER_LOOKS", "false")
        yield patch


@pytest.fixture(scope="session")
def footage(tmp_path_factory) -> Footage:
    folder = tmp_path_factory.mktemp("footage")
    truth = (sm.first_set(), sm.second_set())
    paths = (folder / "set 1.mp4", folder / "сет 2.mp4")
    with ThreadPoolExecutor() as pool:
        list(pool.map(sm.write_video, truth, paths))
    return Footage(paths, truth)


def new_app(patch: pytest.MonkeyPatch, data_dir: Path) -> App:
    patch.setenv("DATA_DIR", str(data_dir))
    patch.setenv("DATABASE_URL", f"sqlite:///{data_dir / 'app.db'}")
    _open(data_dir)
    return App(data_dir)


def migrate() -> None:
    config = alembic.config.Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option(
        "script_location", str(BACKEND_DIR / "src" / "volleytrack" / "db" / "migrations")
    )
    alembic.command.upgrade(config, "head")


@dataclass(frozen=True)
class Processed:
    data_dir: Path
    ids: dict[str, str]


@pytest.fixture(scope="session")
def processed(environment, footage: Footage, tmp_path_factory) -> Processed:
    """The owner's way from an empty app to a processed match, only over the API.

    DE: Der Weg des Besitzers von der leeren App zum verarbeiteten Spiel, nur über die API.
    """
    data_dir = tmp_path_factory.mktemp("processed") / "data"
    data_dir.mkdir()
    app = new_app(environment, data_dir)
    migrate()
    teams = {
        name: app.post("/teams", name=f"Команда {name}", color_primary=sm.HEX[name])["id"]
        for name in ("A", "B")
    }
    event = app.post(
        "/events", title="Намальований матч", team_a_id=teams["A"], team_b_id=teams["B"]
    )["id"]
    videos = [app.upload(event, path) for path in footage.paths]
    app.work()
    for video, truth in zip(videos, footage.truth, strict=True):
        app.calibrate(video, teams[truth.near])
        app.post(f"/videos/{video}/process", preset="balanced")
    app.work()
    ids = {**teams, "event": event, "video1": videos[0], "video2": videos[1]}
    db_session_module.get_engine().dispose()
    return Processed(data_dir, ids)


@pytest.fixture
def match(environment, processed: Processed, tmp_path) -> Iterator[App]:
    """A private copy of the processed match."""
    data_dir = tmp_path / "data"
    shutil.copytree(processed.data_dir, data_dir)
    app = new_app(environment, data_dir)
    app.ids = dict(processed.ids)
    yield app
    _open(data_dir)


@pytest.fixture
def empty_app(environment, tmp_path) -> Iterator[App]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    app = new_app(environment, data_dir)
    migrate()
    yield app
    _open(data_dir)
