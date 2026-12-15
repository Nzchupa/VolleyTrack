"""Integration tests for the rendered MP4 export: API → worker job → download.

DE: Integrationstests für den MP4-Export: API → Worker-Job → Download.
"""

from __future__ import annotations

from sqlalchemy import select
from test_m3c import _seed, api  # noqa: F401 - shared fixture

from volleytrack.cv import export_video
from volleytrack.cv.ingest import ffprobe
from volleytrack.db.models import Job, Rally, Video
from volleytrack.services import jobs as jobs_service
from volleytrack.services import video_export as export_service
from volleytrack.worker.processor import LocalGPUProcessor


def _run(ctx, job_id: str) -> Job:
    session = ctx.session
    job = session.get(Job, job_id)
    job.status = "running"
    session.commit()
    LocalGPUProcessor(ctx.storage).process(session, job)
    session.refresh(job)
    return job


def test_export_job_renders_and_downloads(api, sample_video, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(export_video, "available_encoder", lambda: "libx264")
    _, video_id = _seed(api, sample_video)
    client = api.client

    created = client.post(
        f"/api/videos/{video_id}/exports",
        json={"overlay": "both", "minimap": True, "from_s": 0.2, "to_s": 0.8},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "queued"
    assert body["overlay"] == "both" and body["minimap"] is True
    assert client.get(f"/api/exports/{body['id']}/download").status_code == 404

    job = _run(api, body["id"])
    assert job.status == "done", job.error
    assert "libx264" in (job.stage or "")

    listed = client.get(f"/api/videos/{video_id}/exports").json()
    assert listed[0]["id"] == body["id"] and listed[0]["size_bytes"] > 0
    download = client.get(f"/api/exports/{body['id']}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "video/mp4"
    assert "s-overlay.mp4" in download.headers["content-disposition"]

    video = api.session.get(Video, video_id)
    path = api.storage.path_for(export_service.output_key(video, body["id"]))
    assert abs(ffprobe(path).duration_s - 0.6) < 0.15
    # A failed or finished export never changes the video's processing status.
    # DE: Ein Export ändert nie den Verarbeitungsstatus des Videos.
    assert video.status != "failed"


def test_export_of_one_rally(api, sample_video, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(export_video, "available_encoder", lambda: "libx264")
    _, video_id = _seed(api, sample_video)
    rally = Rally(video_id=video_id, frame_start=5, frame_end=14, source="manual")
    api.session.add(rally)
    api.session.commit()
    body = api.client.post(f"/api/videos/{video_id}/exports", json={"rally_id": rally.id}).json()
    job = _run(api, body["id"])
    assert job.status == "done", job.error
    assert job.stage.startswith("10 frames")


def test_export_rejects_unprocessed_or_bad_input(api, sample_video) -> None:  # noqa: F811
    client = api.client
    event_id = client.post("/api/events", json={"title": "x"}).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    assert client.post(f"/api/videos/{video_id}/exports", json={}).status_code == 409
    assert client.post("/api/videos/nope/exports", json={}).status_code == 404
    _, ready_id = _seed(api, sample_video)
    bad = client.post(f"/api/videos/{ready_id}/exports", json={"overlay": "sparkles"})
    assert bad.status_code == 422
    empty = client.post(f"/api/videos/{ready_id}/exports", json={"from_s": 2, "to_s": 1})
    assert empty.status_code == 409
    assert client.post(f"/api/videos/{ready_id}/exports", json={"rally_id": "x"}).status_code == 409


def test_export_waits_for_processing_and_is_kept_by_clear(api, sample_video, monkeypatch) -> None:  # noqa: F811,E501
    monkeypatch.setattr(export_video, "available_encoder", lambda: "libx264")
    _, video_id = _seed(api, sample_video)
    session, client = api.session, api.client
    for proxy in session.scalars(select(Job).where(Job.kind == "proxy")):
        proxy.status = "done"
    stats = Job(owner_id=session.scalar(select(Video)).owner_id, video_id=video_id, kind="stats")
    session.add(stats)
    session.commit()
    export_id = client.post(f"/api/videos/{video_id}/exports", json={}).json()["id"]

    claimed = jobs_service.claim_next_job(session)
    assert claimed.kind == "stats"  # the export waits for processing queued before it
    assert jobs_service.claim_next_job(session) is None
    claimed.status = "done"
    session.commit()
    assert jobs_service.claim_next_job(session).id == export_id

    job = _run(api, export_id)
    assert job.status == "done", job.error
    # Proxy + stats are cleared; the finished export stays as the download link.
    # DE: Proxy + Stats werden entfernt; der fertige Export bleibt als Download-Link.
    assert client.post("/api/jobs/clear-finished").json()["removed"] == 2
    assert client.get(f"/api/videos/{video_id}/exports").json()[0]["id"] == export_id

    video = session.get(Video, video_id)
    path = api.storage.path_for(export_service.output_key(video, export_id))
    assert path.exists()
    assert client.delete(f"/api/jobs/{export_id}").status_code == 204
    assert not path.exists()


def test_cancelled_export_does_not_cancel_other_jobs(api, sample_video) -> None:  # noqa: F811
    _, video_id = _seed(api, sample_video)
    session, client = api.session, api.client
    export_id = client.post(f"/api/videos/{video_id}/exports", json={}).json()["id"]
    later = Job(owner_id=session.scalar(select(Video)).owner_id, video_id=video_id, kind="stats")
    session.add(later)
    session.commit()
    assert client.post(f"/api/jobs/{export_id}/cancel").json()["status"] == "cancelled"
    session.refresh(later)
    assert later.status == "queued"


def test_delete_media_removes_exports(api, sample_video, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(export_video, "available_encoder", lambda: "libx264")
    _, video_id = _seed(api, sample_video)
    export_id = api.client.post(f"/api/videos/{video_id}/exports", json={}).json()["id"]
    assert _run(api, export_id).status == "done"
    video = api.session.get(Video, video_id)
    path = api.storage.path_for(export_service.output_key(video, export_id))
    assert path.exists()
    assert api.client.delete(f"/api/videos/{video_id}/media").status_code == 200
    assert not path.exists()
    assert api.client.get(f"/api/videos/{video_id}/exports").json() == []
