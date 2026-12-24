"""Integration tests for the M3a API (CRUD, owner scoping, upload, streaming).

DE: Integrationstests für die M3a-API (CRUD, Owner-Scoping, Upload, Streaming).
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from volleytrack.db.models import Event, Job, Team, User, Video


def test_teams_crud_and_other_owner_404(api) -> None:
    client, session = api.client, api.session

    created = client.post("/api/teams", json={"name": "Моя команда", "color_primary": "#22C55E"})
    assert created.status_code == 201
    team_id = created.json()["id"]

    assert client.get("/api/teams").json()[0]["name"] == "Моя команда"
    assert client.get(f"/api/teams/{team_id}").status_code == 200

    patched = client.patch(f"/api/teams/{team_id}", json={"is_mine": True})
    assert patched.status_code == 200 and patched.json()["is_mine"] is True

    # A team owned by another user is invisible (404).
    other = session.scalar(select(User).where(User.username == "other"))
    foreign = Team(owner_id=other.id, name="Чужа команда")
    session.add(foreign)
    session.commit()
    assert client.get(f"/api/teams/{foreign.id}").status_code == 404

    assert client.delete(f"/api/teams/{team_id}").status_code == 204


def test_players_crud(api) -> None:
    client = api.client
    team_id = client.post("/api/teams", json={"name": "Team"}).json()["id"]

    player = client.post(f"/api/teams/{team_id}/players", json={"number": 7})
    assert player.status_code == 201
    player_id = player.json()["id"]

    players = client.get(f"/api/teams/{team_id}/players").json()
    assert len(players) == 1 and players[0]["number"] == 7

    assert client.delete(f"/api/players/{player_id}").status_code == 204
    assert client.get(f"/api/teams/{team_id}/players").json() == []


def test_events_crud_and_other_owner_404(api) -> None:
    client = api.client
    created = client.post("/api/events", json={"kind": "match", "title": "Фінал"})
    assert created.status_code == 201
    event_id = created.json()["id"]

    assert client.get("/api/events").json()[0]["title"] == "Фінал"
    patched = client.patch(f"/api/events/{event_id}", json={"location": "Київ"})
    assert patched.status_code == 200 and patched.json()["location"] == "Київ"

    assert client.delete(f"/api/events/{event_id}").status_code == 204


def test_event_list_counts_videos_per_status(api) -> None:
    client, session = api.client, api.session
    event_id = client.post("/api/events", json={"title": "З відео"}).json()["id"]
    client.post("/api/events", json={"title": "Порожня"})
    owner_id = session.get(Event, event_id).owner_id
    for status in ("processed", "processed", "failed"):
        session.add(
            Video(
                owner_id=owner_id,
                event_id=event_id,
                original_filename="a.mp4",
                storage_dir="a",
                status=status,
            )
        )
    session.commit()

    counts = {item["title"]: item["video_counts"] for item in client.get("/api/events").json()}
    assert counts == {"З відео": {"processed": 2, "failed": 1}, "Порожня": {}}


def test_upload_creates_video_and_proxy_job(api, sample_video) -> None:
    client, session = api.client, api.session
    event_id = client.post("/api/events", json={"title": "Upload"}).json()["id"]

    response = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("sample.mp4", sample_video.read_bytes(), "video/mp4")},
    )
    assert response.status_code == 201
    video = response.json()
    assert video["status"] == "imported"
    assert video["width"] == 320  # metadata probed from the real mp4

    job = session.scalar(select(Job).where(Job.video_id == video["id"]))
    assert job is not None and job.kind == "proxy" and job.status == "queued"


def test_failed_upload_leaves_no_file(api, sample_video, monkeypatch) -> None:

    client, storage = api.client, api.storage
    event_id = client.post("/api/events", json={"title": "Full"}).json()["id"]
    real_open = storage.open

    def disk_full(key: str, mode: str = "rb"):
        out = real_open(key, mode)
        out.write(b"some bytes")

        class Full:
            def __enter__(self):
                return self

            def __exit__(self, *exc) -> None:
                out.close()

            def write(self, _data: bytes) -> None:
                raise OSError(28, "No space left on device")

        return Full()

    monkeypatch.setattr(storage, "open", disk_full)
    response = TestClient(client.app, raise_server_exceptions=False).post(
        f"/api/events/{event_id}/videos",
        files={"file": ("sample.mp4", sample_video.read_bytes(), "video/mp4")},
    )
    assert response.status_code == 500
    assert not [p for p in storage.root.rglob("original*")]
    assert client.get(f"/api/events/{event_id}/videos").json() == []


def test_stream_supports_http_range(api, sample_video) -> None:
    client, session, storage = api.client, api.session, api.storage
    event_id = client.post("/api/events", json={"title": "Stream"}).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("sample.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]

    # Simulate a ready proxy by placing the sample at the proxy key.
    video = session.scalar(select(Video).where(Video.id == video_id))
    storage.save(f"{video.storage_dir}/proxy.mp4", sample_video.read_bytes())

    full = client.get(f"/api/videos/{video_id}/stream")
    assert full.status_code == 200

    partial = client.get(f"/api/videos/{video_id}/stream", headers={"Range": "bytes=0-99"})
    assert partial.status_code == 206
    assert len(partial.content) == 100


def test_stream_404_for_other_owner(api) -> None:
    client, session = api.client, api.session
    other = session.scalar(select(User).where(User.username == "other"))
    # Build a foreign event + video directly so the owner differs.
    event = Event(owner_id=other.id, kind="match", title="foreign")
    session.add(event)
    session.commit()
    video = Video(owner_id=other.id, event_id=event.id, original_filename="x.mp4", storage_dir="x")
    session.add(video)
    session.commit()

    assert client.get(f"/api/videos/{video.id}/stream").status_code == 404


def _upload_video(client, sample_video) -> str:
    event_id = client.post("/api/events", json={"title": "Calib"}).json()["id"]
    return client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("sample.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]


_POINTS = {
    "corner_bl": [0, 240],
    "corner_br": [320, 240],
    "corner_tl": [0, 0],
    "corner_tr": [320, 0],
}


def test_calibration_preview_save_and_copy(api, sample_video) -> None:
    client = api.client
    video_id = _upload_video(client, sample_video)

    preview = client.post(
        f"/api/videos/{video_id}/calibration/preview",
        json={"points": _POINTS, "width": 320, "height": 240},
    )
    assert preview.status_code == 200
    body = preview.json()
    assert len(body["homography"]) == 3
    assert body["reprojection_error_px"] < 1.0
    assert len(body["visible_polygon"]) >= 3
    assert len(body["lines"]) == 7

    saved = client.put(
        f"/api/videos/{video_id}/calibration",
        json={"frame_idx": 0, "points": _POINTS, "width": 320, "height": 240},
    )
    assert saved.status_code == 200
    assert client.get(f"/api/videos/{video_id}/calibration").json()["frame_idx"] == 0

    # Copy calibration to a second video.
    other = _upload_video(client, sample_video)
    copied = client.post(f"/api/videos/{other}/calibration/copy-from/{video_id}")
    assert copied.status_code == 200
    assert client.get(f"/api/videos/{other}/calibration").json()["frame_idx"] == 0


def test_calibration_suggestion_is_only_a_proposal(api, sample_video, monkeypatch) -> None:
    from volleytrack.cv.court_lines import CourtProposal
    from volleytrack.services import calibration as calibration_service

    client = api.client
    video_id = _upload_video(client, sample_video)
    url = f"/api/videos/{video_id}/calibration/suggest"
    assert client.post(url, json={"frame_idx": 0}).status_code == 409  # no proxy yet

    video = api.session.get(Video, video_id)
    proxy = api.storage.path_for(f"{video.storage_dir}/proxy.mp4")
    proxy.write_bytes(sample_video.read_bytes())
    asked = []

    def find(picture, points):
        asked.append((picture.shape, points))
        return CourtProposal({"corner_bl": (1.0, 2.0)}, 2.0) if points else None

    monkeypatch.setattr(calibration_service, "find_court", find)
    assert client.post(url, json={"frame_idx": 0}).json() == {"found": False, "points": {}}
    body = {"frame_idx": 0, "points": {"corner_bl": [1, 2]}}
    assert client.post(url, json=body).json() == {"found": True, "points": {"corner_bl": [1, 2]}}
    assert asked[1][1] == {"corner_bl": (1.0, 2.0)}
    # Nothing is stored before the owner saves (DE: vor dem Speichern wird nichts abgelegt).
    assert client.get(f"/api/videos/{video_id}/calibration").status_code == 404

    assert client.post(url, json={"frame_idx": 0, "points": {"net": [1, 2]}}).status_code == 422
    unknown = f"/api/videos/{'0' * 32}/calibration/suggest"
    assert client.post(unknown, json={"frame_idx": 0}).status_code == 404
