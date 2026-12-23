"""End-to-end tests for every delete/cancel path (API → DB → files).

Each test also runs with SQLite ``foreign_keys=ON`` to prove the services leave no
dangling references, so enforcement can be switched on later.
DE: End-to-End-Tests für alle Lösch-/Abbruchpfade, auch mit ``foreign_keys=ON``.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

from volleytrack.core.config import Settings
from volleytrack.core.storage import LocalStorage, get_storage
from volleytrack.db import models as m
from volleytrack.db.session import get_db
from volleytrack.main import create_app
from volleytrack.services import tracks as tracks_service


@pytest.fixture(params=[False, True], ids=["fk-off", "fk-on"])
def api(tmp_path, request) -> SimpleNamespace:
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
    if request.param:

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_connection, _record) -> None:
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    m.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    session.add(m.User(username="local", role="admin"))
    session.commit()
    storage = LocalStorage(tmp_path / "storage")

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage] = lambda: storage

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, session=session, storage=storage)
    session.close()
    engine.dispose()


def _seed(api, sample_video) -> SimpleNamespace:
    """Event with team, one processed-looking video, assigned track, rally, jobs."""
    client, session, storage = api.client, api.session, api.storage
    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]
    event_id = client.post("/api/events", json={"title": "E", "team_a_id": team_id}).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    video = session.get(m.Video, video_id)
    storage.save(f"{video.storage_dir}/proxy.mp4", sample_video.read_bytes())
    buffer = io.BytesIO()
    rows = [
        {
            "frame_idx": f,
            "t_s": f / 25.0,
            "track_no": 1,
            "x1": 10.0,
            "y1": 10.0,
            "x2": 50.0,
            "y2": 100.0,
            "conf": 0.9,
        }
        for f in range(5)
    ]
    pq.write_table(pa.Table.from_pylist(rows), buffer)
    storage.save(f"{video.storage_dir}/tracks_raw.parquet", buffer.getvalue())
    tracks_service.populate_tracks(session, video, storage)
    assign = {"op": "assign", "payload": {"track_no": 1, "team_id": team_id, "number": 7}}
    assert client.post(f"/api/videos/{video_id}/track-edits", json=assign).status_code == 201
    rally = client.post(f"/api/videos/{video_id}/rallies", json={"frame_start": 0, "frame_end": 4})
    session.get(m.Rally, rally.json()["id"]).serving_team_id = team_id
    session.add(m.CameraMotion(video_id=video_id, frame_start=0, frame_end=2, shift_px=9.0))
    session.commit()
    player_id = session.scalar(select(m.Player.id))
    return SimpleNamespace(
        team_id=team_id, event_id=event_id, video_id=video_id, video=video, player_id=player_id
    )


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_delete_video_removes_rows_files_and_queue_entries(api, sample_video) -> None:
    client, session, storage = api.client, api.session, api.storage
    seed = _seed(api, sample_video)
    assert client.get("/api/jobs").json()  # proxy + refresh jobs exist

    assert client.delete(f"/api/videos/{seed.video_id}").status_code == 204

    for model in (m.Video, m.Job, m.Track, m.TrackEdit, m.Rally, m.CameraMotion):
        assert _count(session, model) == 0, model.__name__
    assert not storage.path_for(seed.video.storage_dir).exists()
    assert client.get("/api/jobs").json() == []
    assert client.get(f"/api/events/{seed.event_id}/videos").json() == []


def test_delete_event_removes_its_videos_and_files(api, sample_video) -> None:
    client, session, storage = api.client, api.session, api.storage
    seed = _seed(api, sample_video)

    assert client.delete(f"/api/events/{seed.event_id}").status_code == 204

    for model in (m.Event, m.Video, m.Job, m.Track, m.TrackEdit, m.Rally, m.CameraMotion):
        assert _count(session, model) == 0, model.__name__
    assert not storage.path_for(seed.video.storage_dir).exists()
    # Teams and players are a library of their own and survive.
    # DE: Teams und Spieler sind eine eigene Bibliothek und bleiben.
    assert _count(session, m.Team) == 1
    assert _count(session, m.Player) == 1


def test_delete_team_removes_players_and_clears_references(api, sample_video) -> None:
    client, session = api.client, api.session
    seed = _seed(api, sample_video)

    assert client.delete(f"/api/teams/{seed.team_id}").status_code == 204

    assert _count(session, m.Team) == 0
    assert _count(session, m.Player) == 0
    assert client.get(f"/api/events/{seed.event_id}").json()["team_a_id"] is None
    track = client.get(f"/api/videos/{seed.video_id}/tracks").json()[0]
    assert track["team_id"] is None
    assert track["player_id"] is None
    assert client.get(f"/api/videos/{seed.video_id}/rallies").json()[0]["serving_team_id"] is None
    # Video data itself stays.
    assert _count(session, m.Track) == 1


def test_delete_player_unassigns_tracks(api, sample_video) -> None:
    client, session = api.client, api.session
    seed = _seed(api, sample_video)

    assert client.delete(f"/api/players/{seed.player_id}").status_code == 204

    track = client.get(f"/api/videos/{seed.video_id}/tracks").json()[0]
    assert track["player_id"] is None
    assert track["number"] is None
    assert track["team_id"] == seed.team_id  # jersey colour team stays
    assert _count(session, m.Player) == 0


def test_delete_media_keeps_stats_and_cancels_open_jobs(api, sample_video) -> None:
    client, session, storage = api.client, api.session, api.storage
    seed = _seed(api, sample_video)
    crop = storage.path_for(f"{seed.video.storage_dir}/thumbs/1_m_0.jpg")
    crop.parent.mkdir(parents=True, exist_ok=True)
    crop.write_bytes(b"player")

    response = client.delete(f"/api/videos/{seed.video_id}/media")
    assert response.status_code == 200
    assert response.json()["media_deleted"] is True

    assert not storage.exists(f"{seed.video.storage_dir}/proxy.mp4")
    assert not crop.parent.exists()
    assert storage.exists(f"{seed.video.storage_dir}/tracks_raw.parquet")
    statuses = {j["status"] for j in client.get("/api/jobs").json()}
    assert statuses == {"cancelled"}
    assert _count(session, m.Track) == 1


def test_job_list_names_event_and_video(api, sample_video, monkeypatch) -> None:
    seed = _seed(api, sample_video)
    listed = api.client.get("/api/jobs").json()
    # The socket opens its own sessions, on the test database here.
    # DE: Der Socket öffnet eigene Sitzungen, hier auf der Testdatenbank.
    factory = sessionmaker(bind=api.session.get_bind())
    monkeypatch.setattr("volleytrack.api.jobs.get_session_factory", lambda: factory)
    with api.client.websocket_connect("/api/ws/jobs") as socket:
        pushed = socket.receive_json()
    for jobs in (listed, pushed):
        assert {(j["event_id"], j["event_title"], j["video_name"]) for j in jobs} == {
            (seed.event_id, "E", "s.mp4")
        }


def test_remove_jobs_from_queue(api, sample_video) -> None:
    client = api.client
    seed = _seed(api, sample_video)
    jobs = client.get("/api/jobs").json()
    queued = next(j for j in jobs if j["status"] == "queued")

    # An active job must be cancelled first.
    # DE: Ein aktiver Job muss zuerst abgebrochen werden.
    assert client.delete(f"/api/jobs/{queued['id']}").status_code == 409
    assert client.post(f"/api/jobs/{queued['id']}/cancel").json()["status"] == "cancelled"
    assert client.delete(f"/api/jobs/{queued['id']}").status_code == 204
    assert client.delete(f"/api/jobs/{queued['id']}").status_code == 404

    remaining = client.get("/api/jobs").json()
    for job in remaining:
        client.post(f"/api/jobs/{job['id']}/cancel")
    assert client.post("/api/jobs/clear-finished").json()["removed"] == len(remaining)
    assert client.get("/api/jobs").json() == []
    assert seed.video_id  # video untouched
