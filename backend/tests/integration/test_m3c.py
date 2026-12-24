"""Integration tests for the M3c endpoints (overlay, tracks, edits, stats, export).

DE: Integrationstests für die M3c-Endpunkte.
"""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from volleytrack.core.config import Settings
from volleytrack.core.storage import LocalStorage, get_storage
from volleytrack.db.models import Base, Job, Team, User, Video
from volleytrack.db.session import get_db
from volleytrack.main import create_app
from volleytrack.services import tracks as tracks_service


@pytest.fixture
def api(tmp_path) -> SimpleNamespace:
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


def _save_parquet(storage, key: str, rows: list[dict]) -> None:
    buffer = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), buffer)
    storage.save(key, buffer.getvalue())


def _add_raw_tracks(api, video_id: str, tracks: list[tuple[int, int, int]]) -> None:
    """Add ``(track_no, first frame, last frame)`` to the raw tracks and the track rows."""
    video = api.session.get(Video, video_id)
    key = f"{video.storage_dir}/tracks_raw.parquet"
    rows = pq.read_table(api.storage.path_for(key)).to_pylist()
    rows += [
        {**rows[0], "frame_idx": f, "t_s": f / 25.0, "track_no": no}
        for no, first, last in tracks
        for f in range(first, last + 1)
    ]
    _save_parquet(api.storage, key, rows)
    tracks_service.populate_tracks(api.session, video, api.storage)


def _seed(api, sample_video) -> tuple[str, str]:
    client, session, storage = api.client, api.session, api.storage
    event_id = client.post("/api/events", json={"title": "M3c"}).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    video = session.scalar(select(Video).where(Video.id == video_id))

    storage.save(f"{video.storage_dir}/proxy.mp4", sample_video.read_bytes())
    _save_parquet(
        storage,
        f"{video.storage_dir}/tracks_raw.parquet",
        [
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
        ],
    )
    _save_parquet(
        storage,
        f"{video.storage_dir}/positions.parquet",
        [
            {
                "frame_idx": f,
                "t_s": f / 25.0,
                "track_id": "1",
                "x_m": 4.5,
                "y_m": 9.0,
                "speed_mps": 0.0,
                "visible": True,
                "interpolated": False,
            }
            for f in range(5)
        ],
    )
    storage.save(
        f"{video.storage_dir}/stats.json",
        json.dumps(
            {
                "players": {
                    "track:1": {
                        "key": "track:1",
                        "track_id": "1",
                        "team_id": None,
                        "number": None,
                        "label": "#1",
                        "visible_s": 0.2,
                        "distance_m": 1.0,
                        "distance_per_min": 300.0,
                        "avg_speed_mps": 5.0,
                        "max_speed_mps": 5.0,
                        "sprints": 0,
                        "zones_pct": {},
                    }
                },
                "rallies": [{"frame_start": 0, "frame_end": 4}],
            }
        ).encode(),
    )
    tracks_service.populate_tracks(session, video, storage)
    return event_id, video_id


def test_overlay_and_positions(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    client = api.client

    overlay = client.get(f"/api/videos/{video_id}/overlay", params={"from_s": 0, "to_s": 1.0})
    assert overlay.status_code == 200
    assert len(overlay.json()["frames"]) == 5
    assert overlay.json()["frames"][0][1][0] == ["1", 10.0, 10.0, 50.0, 100.0, 0]

    positions = client.get(f"/api/videos/{video_id}/positions", params={"from_s": 0, "to_s": 1.0})
    assert positions.status_code == 200
    assert len(positions.json()["frames"]) == 5


def test_overlay_fills_short_gaps_across_window_edges(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    video = api.session.scalar(select(Video).where(Video.id == video_id))
    fps = video.fps or 25.0

    def row(f: int, x: float) -> dict:
        return {
            "frame_idx": f,
            "t_s": f / fps,
            "track_no": 7,
            "x1": x,
            "y1": 10.0,
            "x2": x + 40.0,
            "y2": 100.0,
            "conf": 0.9,
        }

    # Frames 10..13 missing (short gap, crosses the window start at frame 12) and
    # 20..99 missing (longer than OVERLAY_MAX_GAP_S, must stay empty).
    # DE: Kurze Lücke über den Fensteranfang wird gefüllt, lange bleibt leer.
    _save_parquet(
        api.storage,
        f"{video.storage_dir}/tracks_raw.parquet",
        [row(f, 0.0) for f in range(10)]
        + [row(14, 50.0)]
        + [row(f, 50.0) for f in range(15, 20)]
        + [row(100, 50.0)],
    )

    data = api.client.get(
        f"/api/videos/{video_id}/overlay", params={"from_s": 12 / fps, "to_s": 110 / fps}
    ).json()
    by_frame = {frame: boxes for frame, boxes in data["frames"]}

    assert sorted(by_frame) == [12, 13, 14, 15, 16, 17, 18, 19, 100]
    assert by_frame[12][0][5] == 1 and by_frame[14][0][5] == 0
    assert by_frame[12][0][1] == pytest.approx(30.0)  # 3/5 of the way from x=0 to x=50


def test_tracks_list_and_thumb(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    client = api.client

    tracks = client.get(f"/api/videos/{video_id}/tracks")
    assert tracks.status_code == 200
    assert len(tracks.json()) == 1
    track_id = tracks.json()[0]["id"]

    thumb = client.get(f"/api/tracks/{track_id}/thumb")
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/jpeg"
    # Second request is served from the on-disk cache, byte-identical.
    # DE: Die zweite Anfrage kommt aus dem Plattencache, byte-identisch.
    cached = list(api.storage.path_for("").rglob("thumbs/*.jpg"))
    assert len(cached) == 1
    again = client.get(f"/api/tracks/{track_id}/thumb")
    assert again.content == thumb.content


def test_rallies_and_track_edits_and_settings(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    client = api.client

    created = client.post(
        f"/api/videos/{video_id}/rallies", json={"frame_start": 0, "frame_end": 10}
    )
    assert created.status_code == 201
    rally_id = created.json()["id"]
    assert client.get(f"/api/videos/{video_id}/rallies").json()[0]["frame_start"] == 0
    assert client.patch(f"/api/rallies/{rally_id}", json={"frame_end": 20}).status_code == 200
    assert client.delete(f"/api/rallies/{rally_id}").status_code == 204

    edit = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "delete", "payload": {"track_no": 1}},
    )
    assert edit.status_code == 201
    assert client.post(f"/api/track-edits/{edit.json()['id']}/undo").json()["undone"] is True

    assert client.put("/api/settings", json={"theme": {"value": "dark"}}).status_code == 200
    assert client.get("/api/settings").json() == {"theme": {"value": "dark"}}


def test_event_stats_and_export(api, sample_video) -> None:
    event_id, _ = _seed(api, sample_video)
    client = api.client

    stats = client.get(f"/api/events/{event_id}/stats")
    assert stats.status_code == 200
    assert len(stats.json()["players"]) >= 1

    exported = client.get(f"/api/events/{event_id}/export.xlsx")
    assert exported.status_code == 200
    assert exported.content[:2] == b"PK"  # xlsx is a zip archive


def test_assign_track(api, sample_video) -> None:
    client = api.client
    _, video_id = _seed(api, sample_video)
    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]

    response = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "assign", "payload": {"track_no": 1, "team_id": team_id, "number": 7}},
    )
    assert response.status_code == 201

    track = client.get(f"/api/videos/{video_id}/tracks").json()[0]
    assert track["number"] == 7
    assert track["team_id"] == team_id


def test_assign_track_rejects_foreign_team(api, sample_video) -> None:
    client, session = api.client, api.session
    _, video_id = _seed(api, sample_video)
    other = User(username="other", role="user")
    session.add(other)
    session.flush()
    foreign = Team(owner_id=other.id, name="B", color_primary="#FFFFFF")
    session.add(foreign)
    session.commit()

    response = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "assign", "payload": {"track_no": 1, "team_id": foreign.id, "number": 7}},
    )
    assert response.status_code == 404
    assert client.get(f"/api/videos/{video_id}/tracks").json()[0]["team_id"] is None


def _edit(api, video_id: str, op: str, **payload):
    return api.client.post(
        f"/api/videos/{video_id}/track-edits", json={"op": op, "payload": payload}
    )


def _tracks(api, video_id: str) -> dict[int, dict]:
    rows = api.client.get(f"/api/videos/{video_id}/tracks").json()
    return {t["track_no"]: t for t in rows}


def test_merge_tracks_validation(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    _add_raw_tracks(api, video_id, [(2, 100, 120), (3, 0, 10), (4, 50, 60)])

    assert _edit(api, video_id, "merge", track_nos=[1, 2]).status_code == 201
    # The merged track is one track now, over both ranges.
    # DE: Der zusammengeführte Track ist jetzt ein Track über beide Bereiche.
    tracks = _tracks(api, video_id)
    assert set(tracks) == {1, 3, 4}
    assert (tracks[1]["frame_from"], tracks[1]["frame_to"]) == (0, 120)

    assert _edit(api, video_id, "merge", track_nos=[1, 3]).status_code == 409
    # Track 4 fits into the hole between the two parts.
    # DE: Track 4 passt in die Lücke zwischen den beiden Teilen.
    assert _edit(api, video_id, "merge", track_nos=[1, 4]).status_code == 201


def test_split_gives_two_tracks_that_can_be_numbered(api, sample_video) -> None:
    client = api.client
    _, video_id = _seed(api, sample_video)
    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]
    _add_raw_tracks(api, video_id, [(2, 0, 49)])

    assert _edit(api, video_id, "split", track_no=2, frame_idx=0).status_code == 409
    split = _edit(api, video_id, "split", track_no=2, frame_idx=20)
    assert split.status_code == 201, split.text
    part = split.json()["payload"]["new_track_no"]
    assert (
        _edit(api, video_id, "assign", track_no=part, team_id=team_id, number=9).status_code == 201
    )

    tracks = _tracks(api, video_id)
    assert (tracks[2]["frame_from"], tracks[2]["frame_to"], tracks[2]["number"]) == (0, 19, None)
    assert (tracks[part]["frame_from"], tracks[part]["number"]) == (20, 9)
    window = {"from_s": 0, "to_s": 1.6}
    overlay = client.get(f"/api/videos/{video_id}/overlay", params=window).json()
    frames = {frame: {box[0] for box in boxes} for frame, boxes in overlay["frames"]}
    assert "2" in frames[19] and str(part) in frames[20]
    assert client.get(f"/api/tracks/{tracks[part]['id']}/thumb").status_code == 200


def test_undo_last_walks_back_through_the_log(api, sample_video) -> None:
    client = api.client
    _, video_id = _seed(api, sample_video)
    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]
    _add_raw_tracks(api, video_id, [(2, 100, 120)])
    video = api.session.get(Video, video_id)
    api.storage.save(f"{video.storage_dir}/identities.json", b'{"1": "A1", "2": "A1"}')
    undo_url = f"/api/videos/{video_id}/track-edits/undo-last"

    _edit(api, video_id, "assign", track_no=1, team_id=team_id, number=3)
    # A whole slot is one action, however many tracks it has.
    # DE: Ein ganzer Slot ist eine Aktion, egal wie viele Tracks er hat.
    _edit(api, video_id, "assign_slot", identity="A1", team_id=team_id, number=7)
    _edit(api, video_id, "delete", track_no=2)
    tracks = _tracks(api, video_id)
    assert tracks[2]["hidden"] and [tracks[n]["number"] for n in (1, 2)] == [7, 7]
    assert len(client.get(f"/api/videos/{video_id}/track-edits").json()) == 4

    assert client.post(undo_url).json()["op"] == "delete"
    assert not _tracks(api, video_id)[2]["hidden"]
    assert client.post(undo_url).json()["op"] == "assign"
    tracks = _tracks(api, video_id)
    assert [tracks[n]["number"] for n in (1, 2)] == [3, None]
    client.post(undo_url)
    assert _tracks(api, video_id)[1]["number"] is None
    assert client.post(undo_url).status_code == 404


def test_bad_track_edits_are_refused(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    assert _edit(api, video_id, "explode", track_no=1).status_code == 422
    assert _edit(api, video_id, "delete").status_code == 422


def test_compare_events(api, sample_video) -> None:
    client, session, storage = api.client, api.session, api.storage
    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]
    event_ids = []
    for _ in range(2):
        event_id, video_id = _seed(api, sample_video)
        event_ids.append(event_id)
        video = session.scalar(select(Video).where(Video.id == video_id))
        storage.save(
            f"{video.storage_dir}/stats.json",
            json.dumps(
                {
                    "players": {
                        f"player:{team_id}:7": {
                            "key": f"player:{team_id}:7",
                            "team_id": team_id,
                            "number": 7,
                            "label": "№7",
                            "distance_per_min": 10.0,
                            "max_speed_mps": 5.0,
                            "sprints": 1,
                            "zones_pct": {},
                        }
                    },
                    "rallies": [],
                }
            ).encode(),
        )

    response = client.get(
        "/api/compare", params=[("event_ids", event_ids[0]), ("event_ids", event_ids[1])]
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["events"]) == 2
    assert len(data["players"]) == 1
    assert data["players"][0]["number"] == 7
    assert "distance_per_min" in data["players"][0]["per_event"][event_ids[0]]


def test_process_requires_proxy_and_calibration(api, sample_video) -> None:
    client, session = api.client, api.session
    event_id = client.post("/api/events", json={"title": "Proc"}).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]

    assert (
        client.post(f"/api/videos/{video_id}/process", json={"preset": "balanced"}).status_code
        == 409
    )

    from volleytrack.db.models import Video

    video = session.get(Video, video_id)
    video.status = "proxy_ready"
    session.commit()

    assert (
        client.post(f"/api/videos/{video_id}/process", json={"preset": "balanced"}).status_code
        == 409
    )

    points = {
        "corner_bl": [0, 240],
        "corner_br": [320, 240],
        "corner_tl": [0, 0],
        "corner_tr": [320, 0],
    }
    assert (
        client.put(
            f"/api/videos/{video_id}/calibration",
            json={"frame_idx": 0, "points": points, "width": 320, "height": 240},
        ).status_code
        == 200
    )

    assert (
        client.post(f"/api/videos/{video_id}/process", json={"preset": "balanced"}).status_code
        == 202
    )


def test_undo_reverts_hidden(api, sample_video) -> None:
    client, session = api.client, api.session
    _, video_id = _seed(api, sample_video)

    from volleytrack.db.models import Track

    response = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "delete", "payload": {"track_no": 1}},
    )
    edit_id = response.json()["id"]

    track = session.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == 1))
    assert track.hidden is True

    client.post(f"/api/track-edits/{edit_id}/undo")
    session.refresh(track)
    assert track.hidden is False


def test_populate_tracks_preserves_assignment(api, sample_video) -> None:
    client, session = api.client, api.session
    _, video_id = _seed(api, sample_video)
    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]
    client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "assign", "payload": {"track_no": 1, "team_id": team_id, "number": 7}},
    )

    from volleytrack.db.models import Track, Video

    tracks_service.populate_tracks(session, session.get(Video, video_id), api.storage)
    track = session.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == 1))
    assert track.team_id == team_id
    assert track.player_id is not None


def test_non_undone_edits_format(api, sample_video) -> None:
    client, session = api.client, api.session
    _, video_id = _seed(api, sample_video)

    from volleytrack.services import track_edits as edits_service

    client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "delete", "payload": {"track_no": 1}},
    )
    edits = edits_service.non_undone_edits(session, video_id)
    assert any(e["op"] == "delete" and e["track_no"] == 1 for e in edits)


def test_populate_tracks_marks_referee_hidden(api, sample_video) -> None:
    session = api.session
    _, video_id = _seed(api, sample_video)

    from volleytrack.db.models import Track, Video

    video = session.get(Video, video_id)
    tracks_service.populate_tracks(session, video, api.storage, hidden_track_nos={1})
    track = session.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == 1))
    assert track.hidden is True


def test_frame_endpoint_returns_jpeg_without_shared_file(api, sample_video) -> None:
    client, session, storage = api.client, api.session, api.storage
    _, video_id = _seed(api, sample_video)
    response = client.get(f"/api/videos/{video_id}/frame", params={"idx": 3})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:2] == b"\xff\xd8"
    video = session.scalar(select(Video).where(Video.id == video_id))
    assert not storage.path_for(f"{video.storage_dir}/calib_frame.jpg").exists()


def test_slots_label_overlay_positions_and_assign_whole_slot(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    client = api.client
    video = api.session.scalar(select(Video).where(Video.id == video_id))
    api.storage.save(f"{video.storage_dir}/identities.json", json.dumps({"1": "A1"}).encode())

    def overlay(**params):
        return client.get(
            f"/api/videos/{video_id}/overlay", params={"from_s": 0, "to_s": 1.0, **params}
        ).json()

    data = overlay()
    assert data["tracks"]["1"]["label"] == "A1"
    assert len(data["frames"][0][1][0]) == 6  # no keypoints unless asked
    assert len(overlay(kp=True)["frames"][0][1][0]) == 7

    team_id = client.post("/api/teams", json={"name": "Mine", "color_primary": "#22C55E"}).json()[
        "id"
    ]
    assigned = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "assign_slot", "payload": {"identity": "A1", "team_id": team_id, "number": 7}},
    )
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["track_nos"] == [1]
    assert overlay()["tracks"]["1"]["label"] == "7"
    positions = client.get(
        f"/api/videos/{video_id}/positions", params={"from_s": 0, "to_s": 1.0}
    ).json()
    assert positions["tracks"]["1"] == {
        "track_no": 1,
        "label": "7",
        "identity": "A1",
        "number": 7,
        "team_id": team_id,
        "player": True,
    }

    moved = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "identity", "payload": {"track_no": 1, "identity": "B2"}},
    )
    assert moved.status_code == 201, moved.text
    [track] = client.get(f"/api/videos/{video_id}/tracks").json()
    assert (track["identity"], track["label"]) == ("B2", "7")

    # Substitution: from a later frame on, nothing of this slot changes number.
    # DE: Auswechslung: ab einem späteren Frame ändert sich in diesem Slot nichts.
    sub = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={
            "op": "assign_slot",
            "payload": {"identity": "B2", "team_id": team_id, "number": 12, "from_frame": 3},
        },
    )
    assert sub.json()["track_nos"] == []


def test_lineup_numbers_slots_by_zone_at_first_rally(api, sample_video) -> None:
    from volleytrack.cv.lineup import zone_centres
    from volleytrack.db.models import Rally, Track

    _, video_id = _seed(api, sample_video)
    client, session, storage = api.client, api.session, api.storage
    video = session.scalar(select(Video).where(Video.id == video_id))
    team_id = client.post("/api/teams", json={"name": "Mine"}).json()["id"]
    other_id = client.post("/api/teams", json={"name": "Them"}).json()["id"]

    # Six slots of "Mine" on the near half, labelled so slot ≠ zone; one "Them" slot.
    # DE: Sechs Slots von "Mine" auf der nahen Hälfte (Slot ≠ Zone) und ein "Them"-Slot.
    slot_of_zone = {1: "A4", 2: "A6", 3: "A1", 4: "A2", 5: "A5", 6: "A3"}
    centres = zone_centres(True)
    positions, identities = [], {}
    _add_raw_tracks(api, video_id, [(no, 0, 60) for no in (*range(101, 107), 200)])
    tracks = {t.track_no: t for t in session.scalars(select(Track))}
    for zone, slot in slot_of_zone.items():
        no = 100 + zone
        identities[str(no)] = slot
        tracks[no].team_id = team_id
        x, y = centres[zone]
        positions += [
            {
                "frame_idx": f,
                "t_s": f / 25.0,
                "track_id": str(no),
                "x_m": x + 0.3,
                "y_m": y - 0.2,
                "speed_mps": 0.0,
                "visible": True,
                "interpolated": False,
            }
            for f in range(60)
        ]
    identities["200"] = "B1"
    tracks[200].team_id = other_id
    session.add(Rally(video_id=video_id, frame_start=25, frame_end=50, source="auto"))
    session.commit()
    _save_parquet(storage, f"{video.storage_dir}/positions.parquet", positions)
    storage.save(f"{video.storage_dir}/identities.json", json.dumps(identities).encode())

    zones = {str(z): 10 + z for z in range(1, 7)}
    response = client.post(
        f"/api/videos/{video_id}/lineups", json={"team_id": team_id, "zones": zones, "libero": 99}
    )
    assert response.status_code == 201, response.text
    applied = response.json()["applied"]
    assert applied["frame"] == 25
    assert applied["missing_zones"] == []
    assert {slot: v["number"] for slot, v in applied["slots"].items()} == {
        slot: 10 + zone for zone, slot in slot_of_zone.items()
    }
    labels = {
        t["track_no"]: t["label"] for t in client.get(f"/api/videos/{video_id}/tracks").json()
    }
    assert labels[101] == "11" and labels[106] == "16" and labels[200] == "B1"

    lineups = client.get(f"/api/videos/{video_id}/lineups").json()
    assert len(lineups) == 1 and lineups[0]["libero"] == 99
    again = client.post(f"/api/lineups/{lineups[0]['id']}/apply")
    assert again.status_code == 200
    bad = client.post(
        f"/api/videos/{video_id}/lineups", json={"team_id": team_id, "zones": {"1": 5, "2": 5}}
    )
    assert bad.status_code == 422
    # Editing the start of a lineup moves it instead of leaving a second one.
    # DE: Den Start einer Aufstellung ändern verschiebt sie, statt eine zweite anzulegen.
    moved = client.post(
        f"/api/videos/{video_id}/lineups",
        json={
            "team_id": team_id,
            "zones": zones,
            "from_frame": 10,
            "replaces": lineups[0]["id"],
        },
    )
    assert moved.status_code == 201
    [lineup] = client.get(f"/api/videos/{video_id}/lineups").json()
    assert lineup["from_frame"] == 10
    assert client.delete(f"/api/lineups/{lineup['id']}").status_code == 204


def _score_event(api, sample_video) -> tuple[str, str, str, str]:
    """Event with team A/B and one video; returns (event, video, team A, team B)."""
    client = api.client
    event_id, video_id = _seed(api, sample_video)
    team_a = client.post("/api/teams", json={"name": "Ми"}).json()["id"]
    team_b = client.post("/api/teams", json={"name": "Вони"}).json()["id"]
    client.patch(f"/api/events/{event_id}", json={"team_a_id": team_a, "team_b_id": team_b})
    return event_id, video_id, team_a, team_b


def test_score_from_point_winners(api, sample_video) -> None:
    from openpyxl import load_workbook

    client = api.client
    event_id, video_id, team_a, team_b = _score_event(api, sample_video)
    ids = [
        client.post(
            f"/api/videos/{video_id}/rallies", json={"frame_start": f, "frame_end": f + 50}
        ).json()["id"]
        for f in (100, 200, 300)
    ]
    patched = client.patch(f"/api/rallies/{ids[0]}", json={"point_team_id": team_a})
    assert patched.status_code == 200
    assert patched.json()["point_source"] == "manual"
    client.patch(f"/api/rallies/{ids[1]}", json={"point_team_id": team_b})
    client.patch(f"/api/rallies/{ids[2]}", json={"serving_team_id": team_a})

    score = client.get(f"/api/events/{event_id}/score").json()
    assert score["team_a_id"] == team_a
    rallies = score["rallies"]
    assert [r["points_after"] for r in rallies] == [[1, 0], [1, 1], [1, 1]]
    assert rallies[1]["serving_team_id"] == team_a
    assert rallies[1]["serving_source"] == "previous_point"
    assert rallies[2]["serving_source"] == "manual"
    assert score["sets"][0]["points"] == [1, 1]

    # Clearing the winner with an explicit null.
    cleared = client.patch(f"/api/rallies/{ids[1]}", json={"point_team_id": None}).json()
    assert cleared["point_team_id"] is None
    assert cleared["point_source"] is None

    # A team outside the event is refused.
    other = client.post("/api/teams", json={"name": "Інші"}).json()["id"]
    refused = client.patch(f"/api/rallies/{ids[0]}", json={"point_team_id": other})
    assert refused.status_code == 422

    stats = client.get(f"/api/events/{event_id}/stats").json()
    assert stats["score"]["sets"][0]["points"] == [1, 0]
    assert stats["rallies"][0]["set_no"] == 1

    exported = client.get(f"/api/events/{event_id}/export.xlsx")
    workbook = load_workbook(io.BytesIO(exported.content))
    sheet = workbook["Розіграші"]
    header = [cell.value for cell in sheet[1]]
    assert "рахунок" in header
    row = [cell.value for cell in sheet[2]]
    assert row[header.index("очко")] == "Ми"
    assert row[header.index("рахунок")] == "1:0"
    first = {r[0].value: r[1].value for r in workbook["Подія"].iter_rows()}
    assert first["Рахунок"] == "0:0 (1:0)"


def test_score_without_teams_lists_rallies(api, sample_video) -> None:
    client = api.client
    event_id, video_id = _seed(api, sample_video)
    client.post(f"/api/videos/{video_id}/rallies", json={"frame_start": 0, "frame_end": 10})
    score = client.get(f"/api/events/{event_id}/score").json()
    assert score["needs_teams"] is True
    assert len(score["rallies"]) == 1
    assert client.get("/api/events/nope/score").status_code == 404


def test_reprocessing_keeps_point_winner(api, sample_video) -> None:
    from volleytrack.cv.rallies import Rally as CvRally
    from volleytrack.db.models import Rally
    from volleytrack.services import rallies as rallies_service

    client, session = api.client, api.session
    _event_id, video_id, team_a, _team_b = _score_event(api, sample_video)
    video = session.get(Video, video_id)
    rallies_service.populate_rallies(session, video, [CvRally(100, 200), CvRally(300, 400)])
    first = session.scalar(
        select(Rally).where(Rally.video_id == video_id).order_by(Rally.frame_start)
    )
    client.patch(f"/api/rallies/{first.id}", json={"point_team_id": team_a, "set_start": True})

    # Re-processing shifts the rally a little; the winner moves with it.
    rallies_service.populate_rallies(session, video, [CvRally(110, 210), CvRally(300, 400)])
    rows = session.scalars(
        select(Rally).where(Rally.video_id == video_id).order_by(Rally.frame_start)
    ).all()
    assert rows[0].frame_start == 110
    assert rows[0].point_team_id == team_a
    assert rows[0].point_source == "manual"
    assert rows[0].set_start is True
    assert rows[1].point_team_id is None


def test_owner_changes_to_rallies_survive_new_detections(api, sample_video) -> None:
    from volleytrack.cv.rallies import Rally as CvRally
    from volleytrack.services import rallies as rallies_service

    client, session = api.client, api.session
    _event_id, video_id, team_a, _team_b = _score_event(api, sample_video)
    video = session.get(Video, video_id)
    found = [CvRally(100, 200), CvRally(300, 400), CvRally(500, 600), CvRally(700, 800)]
    url = f"/api/videos/{video_id}/rallies"

    def spans() -> list[tuple[int, int]]:
        return [(r["frame_start"], r["frame_end"]) for r in client.get(url).json()]

    rallies_service.populate_rallies(session, video, found)
    deleted, moved, scored, _plain = client.get(url).json()
    client.delete(f"/api/rallies/{deleted['id']}")
    client.patch(f"/api/rallies/{moved['id']}", json={"frame_start": 330, "frame_end": 480})
    client.patch(f"/api/rallies/{scored['id']}", json={"point_team_id": team_a})
    client.post(url, json={"frame_start": 900, "frame_end": 1000})

    # Same detections again (every track edit triggers this).
    # DE: Dieselben Erkennungen erneut (jedes Track-Edit löst das aus).
    for _ in range(2):
        rallies_service.populate_rallies(session, video, [*found, CvRally(905, 990)])
        assert spans() == [(330, 480), (500, 600), (700, 800), (900, 1000)]

    # Nothing found any more: auto rallies go, the scored one stays with its point.
    # DE: Nichts mehr gefunden: Auto-Ballwechsel gehen, der mit Punkt bleibt.
    rallies_service.populate_rallies(session, video, [])
    assert spans() == [(330, 480), (500, 600), (900, 1000)]
    assert client.get(url).json()[1]["point_team_id"] == team_a


def test_new_rally_borders_queue_one_stats_run(api, sample_video) -> None:
    client, session = api.client, api.session
    _event_id, video_id, team_a, _team_b = _score_event(api, sample_video)
    video = session.get(Video, video_id)
    url = f"/api/videos/{video_id}/rallies"

    def queued() -> list[str]:
        jobs = select(Job).where(Job.video_id == video_id, Job.status == "queued")
        return [job.kind for job in session.scalars(jobs) if job.kind != "proxy"]

    def finish() -> None:
        for job in session.scalars(select(Job).where(Job.video_id == video_id)):
            job.status = "done"
        session.commit()

    finish()
    # Nothing processed yet: nothing to bring in line (DE: noch nichts verarbeitet).
    positions = api.storage.path_for(f"{video.storage_dir}/positions.parquet")
    content = positions.read_bytes() if positions.exists() else b""
    positions.unlink(missing_ok=True)
    first = client.post(url, json={"frame_start": 0, "frame_end": 10}).json()
    assert queued() == []

    positions.write_bytes(content)
    client.post(url, json={"frame_start": 20, "frame_end": 30})
    client.patch(f"/api/rallies/{first['id']}", json={"frame_end": 12})
    assert queued() == ["stats"]
    finish()
    # The score is worked out on read (DE: der Spielstand wird beim Lesen berechnet).
    client.patch(f"/api/rallies/{first['id']}", json={"point_team_id": team_a, "frame_end": 12})
    assert queued() == []
    client.delete(f"/api/rallies/{first['id']}")
    assert queued() == ["stats"]


def test_corrections_during_a_stats_run_are_kept(api, sample_video, monkeypatch) -> None:
    from volleytrack.cv.rallies import Rally as CvRally
    from volleytrack.db.models import Rally
    from volleytrack.services import rallies as rallies_service
    from volleytrack.worker import processor as processor_module

    client, session = api.client, api.session
    _event_id, video_id, team_a, team_b = _score_event(api, sample_video)
    video = session.get(Video, video_id)
    url = f"/api/videos/{video_id}/rallies"
    found = [CvRally(0, 5), CvRally(8, 12), CvRally(15, 20)]
    monkeypatch.setattr(processor_module, "detect_rallies", lambda *_a, **_k: list(found))
    rallies_service.populate_rallies(session, video, found)
    scored, moved, deleted = client.get(url).json()

    held: list = []

    def busy(_self, _db, _video, rallies, *_args) -> dict:
        held.extend(rallies)  # objects the run read before stay alive (DE: alte Objekte leben)
        # Meanwhile, in the browser (DE: unterdessen im Browser).
        client.patch(f"/api/rallies/{scored['id']}", json={"point_team_id": team_a})
        client.patch(f"/api/rallies/{moved['id']}", json={"frame_end": 14})
        client.delete(f"/api/rallies/{deleted['id']}")
        ending = {"frame": 13, "seen": True, "result": "in", "x_m": 1.0, "y_m": 1.0, "side": 0}
        winner = {"team_id": team_b, "by": "landing", "confidence": 0.9}
        return {r.id: {"touches": [], "ending": ending, "winner": winner} for r in rallies}

    monkeypatch.setattr(processor_module.LocalGPUProcessor, "_find_plays", busy)
    job = Job(owner_id=video.owner_id, video_id=video_id, kind="stats", status="running")
    with Session(session.get_bind(), autoflush=False, expire_on_commit=False) as worker:
        worker.add(job)
        worker.commit()
        processor_module.LocalGPUProcessor(api.storage).process(worker, job)
        assert job.error is None
        # Ask the database, not objects the run may still hold.
        # DE: Die Datenbank fragen, nicht Objekte, die der Lauf noch halten kann.
        worker.expire_all()
        rows = worker.scalars(
            select(Rally).where(Rally.video_id == video_id).order_by(Rally.frame_start)
        ).all()
        assert [(r.point_team_id, r.point_source) for r in rows[:2]] == [
            (team_a, "manual"),
            (team_b, "auto"),
        ]
        assert (rows[1].frame_end, rows[1].source) == (14, "edited")
        assert rows[2].deleted


def test_score_server_number_from_lineup(api, sample_video) -> None:
    from volleytrack.db.models import Lineup

    client, session = api.client, api.session
    event_id, video_id, team_a, team_b = _score_event(api, sample_video)
    owner = session.scalar(select(User))
    zones = {"1": 7, "2": 3, "3": 10, "4": 1, "5": 12, "6": 5}
    session.add(Lineup(owner_id=owner.id, video_id=video_id, team_id=team_a, zones=zones))
    session.commit()
    ids = [
        client.post(
            f"/api/videos/{video_id}/rallies", json={"frame_start": f, "frame_end": f + 50}
        ).json()["id"]
        for f in (100, 200, 300)
    ]
    client.patch(f"/api/rallies/{ids[0]}", json={"serving_team_id": team_b})
    client.patch(f"/api/rallies/{ids[0]}", json={"point_team_id": team_a})  # side-out
    client.patch(f"/api/rallies/{ids[1]}", json={"point_team_id": team_a})
    rallies = client.get(f"/api/events/{event_id}/score").json()["rallies"]
    assert rallies[0]["server_number"] is None  # team B has no lineup
    assert rallies[1]["serving_team_id"] == team_a
    assert rallies[1]["rotation"] == [1, 0]
    assert rallies[1]["server_number"] == 3  # zone-2 starter serves after one rotation


def test_ball_in_overlay_rally_hints_and_ball_endpoint(api, sample_video) -> None:
    import json

    from volleytrack.cv.ball import write_ball_track
    from volleytrack.db.models import Video

    event_id, video_id = _seed(api, sample_video)
    client, session, storage = api.client, api.session, api.storage
    video = session.get(Video, video_id)

    overlay = client.get(f"/api/videos/{video_id}/overlay", params={"from_s": 0, "to_s": 1.0})
    assert overlay.json()["ball"] == []

    ball_rows = [
        {
            "frame_idx": f,
            "t_s": f / 25,
            "x_px": 10.0 + f,
            "y_px": 20.0,
            "conf": 0.5,
            "interpolated": f == 3,
        }
        for f in range(5)
    ]
    write_ball_track(ball_rows, storage.path_for(f"{video.storage_dir}/ball_track.parquet"))
    overlay = client.get(f"/api/videos/{video_id}/overlay", params={"from_s": 0, "to_s": 1.0})
    assert overlay.json()["ball"][3] == [3, 13.0, 20.0, 1]

    rally_id = client.post(
        f"/api/videos/{video_id}/rallies", json={"frame_start": 0, "frame_end": 10}
    ).json()["id"]
    assert client.get(f"/api/videos/{video_id}/rallies").json()[0]["ball"] is None
    hint = {"start_frame": 0, "end_frame": 4, "confidence": "low"}
    storage.path_for(f"{video.storage_dir}/ball_hints.json").write_text(
        json.dumps({rally_id: hint})
    )
    assert client.get(f"/api/videos/{video_id}/rallies").json()[0]["ball"] == hint
    assert client.get(f"/api/events/{event_id}/score").json()["rallies"][0]["ball"] == hint

    video.status = "proxy_ready"
    session.commit()
    assert client.post(f"/api/videos/{video_id}/ball", json={"preset": "fast"}).status_code == 409
    video.status = "processed"
    session.commit()
    assert client.post(f"/api/videos/{video_id}/ball", json={"preset": "fast"}).status_code == 202
    kinds = [job["kind"] for job in client.get("/api/jobs").json()]
    assert kinds[-2:] == ["ball", "stats"]


def test_overlay_and_minimap_show_only_players_unless_all_people(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    client = api.client
    video = api.session.scalar(select(Video).where(Video.id == video_id))
    # Slots computed, but track 1 got none: it was judged off the court.
    # DE: Slots berechnet, Track 1 bekam keinen: außerhalb des Feldes.
    api.storage.save(f"{video.storage_dir}/identities.json", b"{}")

    def get(kind: str, **params):
        return client.get(
            f"/api/videos/{video_id}/{kind}", params={"from_s": 0, "to_s": 1.0, **params}
        ).json()

    assert get("overlay")["frames"] == []
    assert get("overlay", all_people=True)["frames"] != []
    assert get("overlay", all_people=True)["tracks"]["1"]["player"] is False
    if "frames" in get("positions"):
        assert all(rows == [] for _, rows in get("positions")["frames"])


def test_quick_edits_share_one_refresh(api, sample_video) -> None:
    """An edit and its undo (or several quick edits) queue one postprocess + stats.

    DE: Ein Edit und sein Undo (oder mehrere schnelle Edits) erzeugen einen Durchlauf.
    """
    client, session = api.client, api.session
    _, video_id = _seed(api, sample_video)
    from volleytrack.db.models import Job

    session.execute(delete(Job).where(Job.video_id == video_id))
    session.commit()
    edit = client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "delete", "payload": {"track_no": 1}},
    ).json()
    client.post(f"/api/track-edits/{edit['id']}/undo")
    client.post(
        f"/api/videos/{video_id}/track-edits",
        json={"op": "delete", "payload": {"track_no": 2}},
    )
    session.expire_all()
    kinds = [
        job.kind
        for job in session.scalars(
            select(Job).where(Job.video_id == video_id, Job.status == "queued")
        )
    ]
    assert sorted(kinds) == ["postprocess", "stats"]


def test_anchors_resolve_team_by_side_and_derive_lineup(api, sample_video) -> None:
    # Players clicked on the calibration frame: team from the side of the net, zones
    # from the clicked positions, lineup row written, processed video refreshed.
    # DE: Angeklickte Spieler: Team nach Netzseite, Zonen aus den Positionen,
    # Aufstellung geschrieben, verarbeitetes Video neu berechnet.
    from volleytrack.cv.lineup import zone_centres
    from volleytrack.db.models import Job

    event_id, video_id = _seed(api, sample_video)
    client, session = api.client, api.session
    mine = client.post("/api/teams", json={"name": "Mine"}).json()["id"]
    them = client.post("/api/teams", json={"name": "Them"}).json()["id"]
    client.patch(f"/api/events/{event_id}", json={"team_a_id": mine, "team_b_id": them})
    # 320×240 frame = whole court: x_px = x_m · 320/9, y_px = 240 − y_m · 240/18.
    points = {
        "corner_bl": [0, 240],
        "corner_br": [320, 240],
        "corner_tl": [0, 0],
        "corner_tr": [320, 0],
    }
    response = client.put(
        f"/api/videos/{video_id}/calibration",
        json={
            "frame_idx": 0,
            "points": points,
            "width": 320,
            "height": 240,
            "near_side_team_id": mine,
        },
    )
    assert response.status_code == 200, response.text

    def px(x_m: float, y_m: float) -> dict:
        return {"x_px": x_m * 320 / 9, "y_px": 240 - y_m * 240 / 18}

    anchors = [{**px(*zone_centres(True)[zone]), "number": 10 + zone} for zone in range(1, 7)]
    anchors.append({**px(4.5, 1.0), "number": 99, "libero": True})
    anchors.append({**px(4.5, 15.0), "number": 7})  # one far player
    session.query(Job).delete()
    session.commit()
    response = client.put(f"/api/videos/{video_id}/anchors/0", json={"anchors": anchors})
    assert response.status_code == 200, response.text
    saved = response.json()
    near = [a for a in saved if a["side"] == "near"]
    far = [a for a in saved if a["side"] == "far"]
    assert len(near) == 7 and all(a["team_id"] == mine for a in near)
    assert len(far) == 1 and far[0]["team_id"] == them
    assert {a["number"]: a["zone"] for a in near if not a["libero"]} == {
        10 + zone: zone for zone in range(1, 7)
    }

    lineups = {lu["team_id"]: lu for lu in client.get(f"/api/videos/{video_id}/lineups").json()}
    assert lineups[mine]["zones"] == {str(z): 10 + z for z in range(1, 7)}
    assert lineups[mine]["libero"] == 99
    # The video has tracks already, so a postprocess refresh was queued.
    # DE: Das Video hat schon Tracks, daher wurde ein Postprocessing eingereiht.
    kinds = {job.kind for job in session.scalars(select(Job).where(Job.video_id == video_id))}
    assert "postprocess" in kinds

    listed = client.get(f"/api/videos/{video_id}/anchors").json()
    assert len(listed) == 8 and listed[0]["x_m"] is not None

    # Same number twice for one team is refused.
    # DE: Dieselbe Nummer zweimal für ein Team wird abgelehnt.
    dup = client.put(
        f"/api/videos/{video_id}/anchors/0",
        json={"anchors": [{**px(2, 2), "number": 5}, {**px(6, 2), "number": 5}]},
    )
    assert dup.status_code == 409

    assert client.delete(f"/api/videos/{video_id}/anchors/0").status_code == 204
    assert client.get(f"/api/videos/{video_id}/anchors").json() == []


def test_anchors_need_calibration(api, sample_video) -> None:
    _, video_id = _seed(api, sample_video)
    response = api.client.put(
        f"/api/videos/{video_id}/anchors/0", json={"anchors": [{"x_px": 1, "y_px": 1}]}
    )
    assert response.status_code == 409


def test_cloud_preset_checks_and_estimate(api, sample_video, monkeypatch) -> None:
    """Unknown presets are rejected; the cloud one needs Modal; the estimate is owner-scoped.

    DE: Unbekannte Presets abgelehnt; Cloud braucht Modal; Schätzung nur für Besitzer.
    """
    from volleytrack.services import cloud as cloud_service

    client = api.client
    _, video_id = _seed(api, sample_video)

    bad = client.post(f"/api/videos/{video_id}/process", json={"preset": "turbo"})
    assert bad.status_code == 422

    monkeypatch.setattr(
        cloud_service,
        "cloud_status",
        lambda: {"installed": True, "configured": False, "ready": False,
                 "problem": "token_missing", "gpu": "L4"},
    )  # fmt: skip
    blocked = client.post(f"/api/videos/{video_id}/process", json={"preset": "cloud"})
    assert blocked.status_code == 409
    assert "token_missing" in blocked.json()["detail"]

    body = client.get(f"/api/videos/{video_id}/cloud-estimate").json()
    assert body["status"]["problem"] == "token_missing"
    assert body["estimate"]["gpu"] == "L40S"  # default MODAL_GPU
    assert body["estimate"]["passes"][0] == "person"
    assert client.get("/api/videos/nope/cloud-estimate").status_code == 404


def _second_video(api, event_id: str, sample_video) -> str:
    return api.client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s2.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]


def test_player_is_one_person_across_the_videos_of_an_event(api, sample_video) -> None:
    # Regression: zones came from the first video only, compare kept the last video only,
    # and the heatmap showed one track of one video.
    # DE: Regression: Zonen nur aus dem ersten, Vergleich nur aus dem letzten Video, und
    # die Heatmap zeigte einen Track eines Videos.
    client, storage = api.client, api.storage
    event_id, first_id = _seed(api, sample_video)
    second_id = _second_video(api, event_id, sample_video)
    videos = client.get(f"/api/events/{event_id}/videos").json()
    assert [(v["id"], v["order_index"]) for v in videos] == [(first_id, 0), (second_id, 1)]

    team_id = client.post("/api/teams", json={"name": "A"}).json()["id"]
    key = f"player:{team_id}:7"
    spots = {first_id: (100.0, "1", 1.5), second_id: (300.0, "6", 7.5)}
    for video_id, (visible_s, zone, x_m) in spots.items():
        base = api.session.get(Video, video_id).storage_dir
        player = {
            "key": key,
            "team_id": team_id,
            "number": 7,
            "label": "№7",
            "track_ids": ["4", "9"],
            "visible_s": visible_s,
            "distance_m": visible_s,
            "sprints": 1,
            "max_speed_mps": 3.0,
            "zones_pct": {zone: 1.0},
        }
        storage.save(
            f"{base}/stats.json", json.dumps({"players": {key: player}, "rallies": []}).encode()
        )
        row = {"t_s": 0.0, "y_m": 3.0, "speed_mps": 0.0, "visible": True, "interpolated": False}
        _save_parquet(
            storage,
            f"{base}/positions.parquet",
            [{**row, "frame_idx": f, "track_id": "9", "x_m": x_m} for f in range(5)]
            + [{**row, "frame_idx": f, "track_id": "8", "x_m": 4.5} for f in range(5)],
        )

    player = client.get(f"/api/events/{event_id}/stats").json()["players"][key]
    assert (player["visible_s"], player["videos"]) == (400.0, 2)
    assert player["zones_pct"] == {"1": 0.25, "6": 0.75}

    compared = client.get("/api/compare", params={"event_ids": event_id}).json()["players"]
    assert compared[0]["sprints"] == 2
    assert compared[0]["zones_pct"] == {"1": 0.25, "6": 0.75}
    other = client.get("/api/compare", params={"event_ids": event_id, "team_id": "x"}).json()
    assert other["players"] == []

    url = f"/api/events/{event_id}/heatmap"
    grid = client.get(url, params={"key": key}).json()["heatmap"]
    row = max(grid, key=max)
    cells = [row[int((x + 4.0) / 0.25)] for x in (1.5, 4.5, 7.5)]
    assert cells[0] > 0.5 and cells[2] > 0.5 and cells[1] < 0.1
    assert client.get(url, params={"key": "nobody"}).status_code == 404


def test_new_calibration_keeps_results_and_recomputes_them(api, sample_video) -> None:
    from volleytrack.db.models import Job

    client, session = api.client, api.session
    event_id, video_id = _seed(api, sample_video)
    video = session.get(Video, video_id)
    video.status = "processed"
    video.width, video.height = 320, 240
    session.query(Job).delete()
    session.commit()
    body = {
        "frame_idx": 0,
        "points": {
            "corner_bl": [20, 230],
            "corner_br": [300, 230],
            "corner_tl": [80, 60],
            "corner_tr": [240, 60],
        },
        "width": 320,
        "height": 240,
    }

    def jobs() -> list[str]:
        return sorted(job.kind for job in session.scalars(select(Job)))

    url = f"/api/videos/{video_id}/calibration"
    assert client.put(url, json=body).status_code == 200
    session.refresh(video)
    assert video.status == "processed"
    assert jobs() == ["postprocess", "stats"]
    session.query(Job).delete()
    session.commit()
    assert client.put(url, json=body).status_code == 200
    assert jobs() == []  # nothing changed

    # Copy to a video with twice the resolution, then to one with another shape.
    # DE: Kopie auf ein Video mit doppelter Auflösung, dann auf eines mit anderem Format.
    other_id = _second_video(api, event_id, sample_video)
    copy_url = f"/api/videos/{other_id}/calibration/copy-from/{video_id}"
    other = session.get(Video, other_id)
    other.width, other.height = 640, 480
    session.commit()
    copied = client.post(copy_url)
    assert copied.status_code == 200, copied.text
    assert copied.json()["points"]["corner_br"] == [600, 460]
    other.width = 480
    session.commit()
    assert client.post(copy_url).status_code == 409


def test_export_lists_who_stood_where(api, sample_video) -> None:
    from openpyxl import load_workbook

    client = api.client
    event_id, video_id = _seed(api, sample_video)
    client.post(f"/api/videos/{video_id}/rallies", json={"frame_start": 2, "frame_end": 90})
    exported = client.get(f"/api/events/{event_id}/export.xlsx")
    sheet = load_workbook(io.BytesIO(exported.content))["Розстановка"]
    rows = [[cell.value for cell in row] for row in sheet.iter_rows()]
    assert rows[0] == ["№ розіграшу", "команда", "гравець", "зона", "x, м", "y, м"]
    assert [[r[0], *r[2:]] for r in rows[1:]] == [[1, "#1", 3, 4.5, 9]]


def test_calibration_reports_error_and_lens(api, sample_video) -> None:
    """4 points: no error to show. 6 points on a wide lens: centimetres and the lens.

    DE: 4 Punkte: kein Fehler anzeigbar. 6 Punkte mit Weitwinkel: Zentimeter und Linse.
    """
    import numpy as np

    from volleytrack.cv.geometry import COURT_POINTS, CourtMap, estimate_homography
    from volleytrack.cv.lens import Lens
    from volleytrack.db.models import Calibration
    from volleytrack.services.calibration import court_map

    client, session = api.client, api.session
    _, video_id = _seed(api, sample_video)
    video = session.get(Video, video_id)
    video.width, video.height = 1920, 1080
    session.commit()
    lens = Lens(-0.25, 1920, 1080)
    corners = [(250, 700), (1100, 1010), (1560, 470), (980, 430)]
    truth = CourtMap(
        estimate_homography(lens.undistort(corners), [(0, 0), (9, 0), (9, 18), (0, 18)]), lens
    )
    seen = truth.to_image(list(COURT_POINTS.values())).tolist()
    points = dict(zip(COURT_POINTS, seen, strict=True))
    url = f"/api/videos/{video_id}/calibration"
    size = {"width": 1920, "height": 1080}

    four = {name: points[name] for name in list(points)[:4]}
    saved = client.put(url, json={"frame_idx": 0, "points": four, **size}).json()
    assert saved["lens"] is None and saved["error_cm"] is None

    preview = client.post(f"{url}/preview", json={"points": points, **size}).json()
    assert preview["lens"]["strength"] < -0.1
    assert 0 < preview["error_cm"] < 30
    assert len(preview["lines"][0]) > 2
    client.put(url, json={"frame_idx": 0, "points": points, **size})
    assert client.get(url).json()["lens"] == preview["lens"]
    calibration = session.query(Calibration).filter_by(video_id=video_id).one()
    session.refresh(calibration)
    place = court_map(calibration, video).to_court(truth.to_image([(8.0, 2.0)]))[0]
    np.testing.assert_allclose(place, (8.0, 2.0), atol=0.1)
