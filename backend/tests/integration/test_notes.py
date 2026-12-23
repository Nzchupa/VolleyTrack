"""Notes on moments and one MP4 of selected rallies (SPEC §5.9b, §5.12a).

DE: Notizen zu Momenten und eine MP4 aus ausgewählten Ballwechseln.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from volleytrack.cv import export_video, reel
from volleytrack.cv.ingest import ffprobe, has_audio
from volleytrack.db.models import Job, Note, Rally, User, Video
from volleytrack.services import video_export
from volleytrack.worker.processor import LocalGPUProcessor

FPS = 25


def _video(api, event_id: str, path, **changes) -> str:
    """An uploaded video whose proxy is ready, without running the queue."""
    files = {"file": (path.name, path.read_bytes(), "video/mp4")}
    video_id = api.client.post(f"/api/events/{event_id}/videos", files=files).json()["id"]
    video = api.session.get(Video, video_id)
    meta = ffprobe(path)
    video.fps, video.duration_s = meta.fps, meta.duration_s
    for key, value in changes.items():
        setattr(video, key, value)
    api.storage.save(f"{video.storage_dir}/proxy.mp4", path.read_bytes())
    api.session.commit()
    return video_id


@pytest.fixture
def event(api, tmp_path, make_video):
    """Two files of 20 s; rallies at 3–5 s and 7–9 s in the first, 2–4 s in the second."""
    client = api.client
    teams = [client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Ви")]
    event_id = client.post(
        "/api/events", json={"title": "Гра 1/2", "team_a_id": teams[0], "team_b_id": teams[1]}
    ).json()["id"]
    path = make_video(tmp_path / "a.mp4", frames=20 * FPS)
    videos = [_video(api, event_id, path) for _ in range(2)]
    rallies = []
    for video, second in ((0, 3), (0, 7), (1, 2)):
        body = {"frame_start": second * FPS, "frame_end": (second + 2) * FPS}
        rally = client.post(f"/api/videos/{videos[video]}/rallies", json=body).json()
        client.patch(f"/api/rallies/{rally['id']}", json={"point_team_id": teams[0]})
        rallies.append(rally["id"])
    return event_id, videos, rallies


def _note(client, video_id: str, second: float, text: str, status: int = 201) -> dict:
    body = {"frame_idx": round(second * FPS), "text": text}
    response = client.post(f"/api/videos/{video_id}/notes", json=body)
    assert response.status_code == status, response.text
    return response.json()


def _clips(api, event_id: str, status: int = 201, **body) -> list[dict]:
    response = api.client.post(f"/api/events/{event_id}/reels", json=body)
    assert response.status_code == status, response.text
    if status != 201:
        return []
    job = api.session.get(Job, response.json()["id"])
    video = api.session.get(Video, job.video_id)
    key = video_export.options_key(video, job.id)
    return json.loads(api.storage.path_for(key).read_text())["clips"]


def test_notes_know_their_rally(api, event) -> None:
    client = api.client
    event_id, (first, second), rallies = event
    late = _note(client, second, 5.5, "  Блок спізнився ")
    early = _note(client, first, 4, "Добрий прийом")
    outside = _note(client, first, 15, "Розминка")
    listed = client.get(f"/api/events/{event_id}/notes").json()
    assert [(n["id"], n["rally_no"]) for n in listed] == [
        (early["id"], 1), (outside["id"], None), (late["id"], 3),
    ]  # fmt: skip
    assert late["text"] == "Блок спізнився"

    # Moved borders count at once (DE: Verschobene Grenzen gelten sofort).
    client.patch(f"/api/rallies/{rallies[1]}", json={"frame_end": 16 * FPS})
    assert client.get(f"/api/events/{event_id}/notes").json()[1]["rally_no"] == 2

    assert client.patch(f"/api/notes/{early['id']}", json={"text": "Інше"}).json()["text"] == "Інше"
    assert client.delete(f"/api/notes/{late['id']}").status_code == 204
    assert len(client.get(f"/api/events/{event_id}/notes").json()) == 2


def test_notes_refuse_bad_input_and_other_owners(api, event) -> None:
    client = api.client
    event_id, (first, _), _ = event
    _note(client, first, 1, "   ", status=422)
    _note(client, first, 1, "x" * 501, status=422)
    _note(client, first, 99, "після кінця", status=422)
    _note(client, "nope", 1, "x", status=404)
    mine = _note(client, first, 1, "моя")
    other = api.session.query(User).filter_by(username="other").one()
    api.session.get(Note, mine["id"]).owner_id = other.id
    api.session.commit()
    assert client.get(f"/api/events/{event_id}/notes").json() == []
    assert client.patch(f"/api/notes/{mine['id']}", json={"text": "x"}).status_code == 404
    assert client.delete(f"/api/notes/{mine['id']}").status_code == 404
    assert client.get("/api/events/nope/notes").status_code == 404


def test_clips_follow_the_match_and_never_repeat(api, event) -> None:
    client = api.client
    event_id, (first, second), rallies = event
    inside = _note(client, first, 4, "Прийом")
    outside = _note(client, first, 15, "Розминка")
    clips = _clips(
        api, event_id, rally_ids=[rallies[2], rallies[1]], note_ids=[outside["id"], inside["id"]]
    )
    spans = [(c["video_id"], c["frame_start"] / FPS, c["frame_end"] / FPS) for c in clips]
    # 1 s before to 2 s after a rally; the second one starts where the first one ended.
    # DE: 1 s vor bis 2 s nach dem Ballwechsel; der zweite beginnt, wo der erste endete.
    assert spans == [(first, 2, 7), (first, 7, 11), (first, 11, 18), (second, 1, 6)]
    assert [c["caption"] for c in clips] == [
        ["Розіграш 1 · Сет 1 · 0:0", "Прийом"],
        ["Розіграш 2 · Сет 1 · 1:0"],
        ["", "Розминка"],
        ["Розіграш 3 · Сет 1 · 2:0"],
    ]
    plain = _clips(api, event_id, rally_ids=rallies, captions=False)
    assert all(c["caption"] == [] for c in plain)

    _clips(api, event_id, status=409)
    _clips(api, event_id, status=409, rally_ids=["nope"])
    api.session.get(Video, second).media_deleted = True
    api.session.commit()
    _clips(api, event_id, status=409, rally_ids=rallies)
    assert len(_clips(api, event_id, rally_ids=rallies[:2])) == 2


def test_a_moment_already_shown_keeps_its_words(api, event) -> None:
    event_id, (first, _), _ = event
    ids = [_note(api.client, first, s, t)["id"] for s, t in ((19.5, "Раз"), (19.9, "Два"))]
    (clip,) = _clips(api, event_id, note_ids=ids)
    assert clip["caption"] == ["", "Раз", "Два"]
    assert clip["frame_end"] == 20 * FPS


def _run(api, job_id: str) -> Job:
    job = api.session.get(Job, job_id)
    job.status = "running"
    api.session.commit()
    LocalGPUProcessor(api.storage).process(api.session, job)
    api.session.refresh(job)
    return job


def test_reel_of_unlike_files(api, tmp_path, make_video, monkeypatch) -> None:
    """Other size, frame rate and sound in the second file still give one clean video.

    DE: Andere Größe, Bildrate und Ton in der zweiten Datei ergeben trotzdem ein Video.
    """
    monkeypatch.setattr(export_video, "available_encoder", lambda: "libx264")
    other = tmp_path / "b.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=240x320:rate=30",
         "-f", "lavfi", "-i", "sine=frequency=440", "-t", "4", "-pix_fmt", "yuv420p", str(other)],
        check=True,
    )  # fmt: skip
    client = api.client
    event_id = client.post("/api/events", json={"title": "Гра 1/2"}).json()["id"]
    ids = [
        _video(api, event_id, make_video(tmp_path / "a.mp4", frames=100)),
        _video(api, event_id, other),
    ]
    api.session.add_all(
        [
            Rally(video_id=ids[0], frame_start=25, frame_end=50, source="manual"),
            Rally(video_id=ids[1], frame_start=30, frame_end=60, source="manual"),
        ]
    )
    api.session.commit()
    rallies = [r["id"] for v in ids for r in client.get(f"/api/videos/{v}/rallies").json()]
    _note(client, ids[1], 1.5, "Ще раз про блок")
    created = client.post(f"/api/events/{event_id}/reels", json={"rally_ids": rallies}).json()
    assert (created["clips"], created["duration_s"]) == (2, 8.0)

    job = _run(api, created["id"])
    assert job.status == "done", job.error
    video = api.session.get(Video, ids[0])
    path = api.storage.path_for(video_export.output_key(video, job.id))
    meta = ffprobe(path)
    assert (meta.width, meta.height, meta.fps) == (320, 240, 25.0)
    assert meta.duration_s == pytest.approx(8.0, abs=0.15)
    assert has_audio(path)
    decoded = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True
    )
    assert decoded.stderr == b""
    assert not path.with_suffix(".parts").exists()

    (listed,) = client.get(f"/api/events/{event_id}/reels").json()
    assert listed["size_bytes"] == path.stat().st_size
    assert client.get(f"/api/videos/{ids[0]}/exports").json() == []
    download = client.get(f"/api/exports/{job.id}/download")
    assert "%D0%BD%D0%B0%D1%80%D1%96%D0%B7%D0%BA%D0%B0" in download.headers["content-disposition"]
    assert client.delete(f"/api/jobs/{job.id}").status_code == 204
    assert not path.exists()


def test_reel_starts_again_on_the_cpu(tmp_path, make_video, monkeypatch) -> None:
    """The GPU encoder gives up on the second clip: no mix of two encoders."""
    monkeypatch.setattr(export_video, "available_encoder", lambda: "h264_nvenc")
    used = []
    real = export_video.render_export

    def render(src, dst, *, encoder, **kwargs):
        used.append(encoder)
        if used == ["h264_nvenc"] * 2:
            raise RuntimeError("no GPU memory")
        return real(src, dst, encoder="libx264", **kwargs)

    monkeypatch.setattr(reel, "render_export", render)
    src = make_video(tmp_path / "a.mp4", frames=50)
    options = export_video.ExportOptions(overlay="none", labels=False, frame_end=20)
    clips = [reel.ReelClip(src=src, options=options)] * 2
    result = reel.render_reel(clips, tmp_path / "out.mp4")
    assert used == ["h264_nvenc"] * 2 + ["libx264"] * 2
    assert (result.frames, result.encoder) == (40, "libx264")
