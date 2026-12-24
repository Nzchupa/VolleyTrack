"""Check before the start and one start for all videos of an event (SPEC §5.0).

DE: Prüfung vor dem Start und ein Start für alle Videos eines Events (SPEC §5.0).
"""

from __future__ import annotations

import shutil
import subprocess
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from sqlalchemy import select

from volleytrack.db.models import Calibration, Job, User, Video
from volleytrack.services import disk as disk_service
from volleytrack.services import jobs as jobs_service

SIZE = (640, 360)
POINTS = {
    "corner_bl": [120, 330],
    "corner_br": [520, 330],
    "corner_tl": [220, 150],
    "corner_tr": [420, 150],
}


def _hall(seed: int) -> np.ndarray:
    """A picture with enough corners to recognise it by (DE: Bild mit genug Ecken)."""
    rng = np.random.default_rng(seed)
    image = np.full((SIZE[1], SIZE[0], 3), 120, np.uint8)
    for _ in range(300):
        x, y = rng.integers(0, SIZE[0]), rng.integers(0, SIZE[1])
        w, h = rng.integers(6, 30, 2)
        colour = tuple(int(c) for c in rng.integers(40, 255, 3))
        cv2.rectangle(image, (int(x), int(y)), (int(x + w), int(y + h)), colour, -1)
    return image


@pytest.fixture(scope="module")
def clips(tmp_path_factory) -> dict:
    """8 s each: the hall, the camera pushed after half, another place, lights off."""
    folder = tmp_path_factory.mktemp("clips")
    hall = _hall(1)
    scenes = {
        "same": [hall, hall],
        "pushed": [hall, np.roll(hall, 25, axis=1)],
        "elsewhere": [_hall(2), _hall(2)],
        "dark": [hall, (hall * 0.2).astype(np.uint8)],
    }
    paths = {}
    for name, (first, second) in scenes.items():
        paths[name] = folder / f"{name}.mp4"
        for i, image in enumerate((first, second)):
            cv2.imwrite(str(folder / f"{name}{i}.png"), image)
        subprocess.run(
            ["ffmpeg", "-y", "-framerate", "1/4", "-i", str(folder / f"{name}%d.png")]
            + ["-r", "25", "-c:v", "libx264", "-g", "10", "-pix_fmt", "yuv420p", str(paths[name])],
            check=True,
            capture_output=True,
        )
    return paths


@pytest.fixture
def match(api, clips) -> SimpleNamespace:
    client = api.client
    teams = [client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Вони")]
    event_id = client.post(
        "/api/events", json={"title": "E", "team_a_id": teams[0], "team_b_id": teams[1]}
    ).json()["id"]
    owner = api.session.scalar(select(User).where(User.username == "local"))

    def add(clip: str | None, *, near: str | None = None, **fields) -> str:
        """A video with a ready proxy; ``near`` calibrates it. ``None``: still preparing."""
        video = Video(
            owner_id=owner.id,
            event_id=event_id,
            order_index=len(ids),
            original_filename=f"{len(ids) + 1}.mp4",
            storage_dir=f"v{len(ids)}",
            **{"duration_s": 8.0, "fps": 25.0, "width": SIZE[0], "height": SIZE[1], **fields},
        )
        video.status = "proxy_ready" if clip else "imported"
        api.session.add(video)
        api.session.commit()
        ids.append(video.id)
        if clip:
            path = api.storage.path_for(f"{video.storage_dir}/proxy.mp4")
            path.parent.mkdir(parents=True)
            shutil.copy(clips[clip], path)
        if near:
            response = client.put(
                f"/api/videos/{video.id}/calibration",
                json={"frame_idx": 0, "points": POINTS, "width": SIZE[0], "height": SIZE[1]}
                | {"near_side_team_id": near},
            )
            assert response.status_code == 200, response.text
        return video.id

    ids: list[str] = []

    def check(**params) -> dict:
        response = client.get(f"/api/events/{event_id}/preflight", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def start(*videos, preset: str = "balanced"):
        return client.post(
            f"/api/events/{event_id}/process", json={"preset": preset, "videos": list(videos)}
        )

    return SimpleNamespace(teams=teams, event_id=event_id, add=add, check=check, start=start)


def _as_request(item: dict) -> dict:
    source = item["calibration"]
    if source is None:
        return {"video_id": item["video_id"]}
    keys = ("video_id", "frame_idx", "near_side_team_id")
    return {"video_id": item["video_id"], "calibration": {k: source[k] for k in keys}}


def test_one_calibration_serves_all_files_of_the_match(api, match) -> None:
    first = match.add("same", near=match.teams[0])
    second = match.add("same")
    third = match.add("same", width=1280, height=720)  # same picture shape, other size

    videos = match.check()["videos"]
    assert [v["reason"] for v in videos] == [None, None, None]
    assert [v["warnings"] for v in videos] == [[], [], []]
    assert videos[0]["calibration"] is None
    assert videos[1]["calibration"]["video_id"] == first
    assert videos[1]["calibration"]["near_side_team_id"] == match.teams[0]

    items = [_as_request(v) for v in videos]
    items[2]["calibration"]["near_side_team_id"] = match.teams[1]  # the owner corrected it
    # Asked for in another order, queued in the order of the match.
    response = match.start(*reversed(items))
    assert (response.status_code, response.json()) == (202, {"queued": 3})

    saved = {c.video_id: c for c in api.session.scalars(select(Calibration))}
    assert saved[second].points == saved[first].points
    assert saved[third].points["corner_bl"] == [240, 660]
    assert saved[third].near_side_team_id == match.teams[1]
    order = []
    while job := jobs_service.claim_next_job(api.session):
        order.append((job.video_id, job.kind))
        job.status = "failed" if job.video_id == second else "done"
        if job.status == "failed":
            jobs_service.cancel_downstream(api.session, job)
        api.session.commit()
    # A video is finished before the next starts, and one that fails holds nobody up.
    kinds = jobs_service.PROCESSING_KINDS
    assert order == [
        *((first, kind) for kind in kinds),
        (second, "detect"),
        *((third, kind) for kind in kinds),
    ]


def test_near_team_follows_the_marked_side_switches(api, match) -> None:
    first = match.add("same", near=match.teams[0])
    match.add("same")
    api.session.get(Video, first).side_switches = [100]
    api.session.commit()
    assert match.check()["videos"][1]["calibration"]["near_side_team_id"] == match.teams[1]


def test_problems_are_named_before_the_start(api, match) -> None:
    match.add("pushed", near=match.teams[0])
    match.add("elsewhere")
    match.add("dark")
    match.add(None)
    result = match.check()
    pushed, elsewhere, dark, preparing = result["videos"]

    (warning,) = pushed["warnings"]
    assert warning["code"] == "camera_moved"
    assert warning["at_s"] == pytest.approx(4, abs=0.5)
    assert warning["share"] == pytest.approx(0.5, abs=0.1)
    assert elsewhere["reason"] == "other_view"
    assert dark["reason"] is None
    assert [w["code"] for w in dark["warnings"]] == ["dark"]
    assert preparing["reason"] == "preparing"
    assert result["teams_missing"] is False


def test_nothing_to_copy_from(match) -> None:
    video = match.add("same")
    assert match.check()["videos"][0]["reason"] == "not_calibrated"
    response = match.start({"video_id": video})
    assert response.status_code == 409


def test_all_or_nothing(api, match) -> None:
    first = match.add("same", near=match.teams[0])
    preparing = match.add(None)
    source = {"video_id": first, "frame_idx": 0}
    items = [{"video_id": first}, {"video_id": preparing, "calibration": source}]
    assert match.start(*items).status_code == 409
    assert match.start(items[0], {"video_id": "nope"}).status_code == 409
    assert match.start(items[0], preset="nope").status_code == 422
    assert api.session.scalar(select(Job.id)) is None

    assert match.start(items[0]).status_code == 202
    assert match.start(items[0]).status_code == 409
    assert match.check(video_id=first)["videos"][0]["reason"] == "already_processing"


def test_calibration_of_another_event_is_refused(api, match) -> None:
    match.add("same", near=match.teams[0])
    second = match.add("same")
    foreign = api.client.post("/api/events", json={"title": "X"}).json()["id"]
    stranger = Video(
        owner_id=api.session.get(Video, second).owner_id,
        event_id=foreign,
        original_filename="x.mp4",
        storage_dir="x",
    )
    api.session.add(stranger)
    api.session.commit()
    source = {"video_id": stranger.id, "frame_idx": 0}
    assert match.start({"video_id": second, "calibration": source}).status_code == 409


def test_broken_file_is_named_and_does_not_break_the_check(api, match) -> None:
    video = match.add("same", near=match.teams[0])
    other = match.add("same", near=match.teams[0])
    api.storage.save(f"{api.session.get(Video, video).storage_dir}/proxy.mp4", b"no video")
    videos = {v["video_id"]: v for v in match.check()["videos"]}
    assert videos[video]["reason"] == "unreadable"
    assert videos[other]["reason"] is None


def test_other_owner_sees_nothing(api, match) -> None:
    other = api.session.scalar(select(User).where(User.username == "other"))
    match.add("same", near=match.teams[0])
    from volleytrack.services import preflight

    assert preflight.check_event(api.session, other, api.storage, match.event_id) is None
    assert (
        preflight.start_event(
            api.session, other, api.storage, match.event_id, preset="fast", wanted={}
        )
        is None
    )


def test_windows_disk_is_the_limit_inside_wsl(api, tmp_path, monkeypatch) -> None:
    kernel, windows = tmp_path / "version", tmp_path / "c"
    kernel.write_text("Linux version 6.6 microsoft-standard-WSL2")
    windows.mkdir()
    monkeypatch.setattr(disk_service, "_KERNEL", kernel)
    monkeypatch.setattr(disk_service, "_WINDOWS_DISK", windows)
    monkeypatch.setattr(
        disk_service.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(free=5 if path == windows else 900),
    )
    result = api.client.get("/api/disk").json()
    assert (result["free_bytes"], result["drive"]) == (5, "C:")
    kernel.write_text("Linux version 6.6 generic")
    result = api.client.get("/api/disk").json()
    assert (result["free_bytes"], result["drive"]) == (900, None)
