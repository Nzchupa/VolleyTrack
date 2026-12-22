"""Tests for the cloud preset (D39): remote pass, client orchestration, estimate, processor.

Modal itself is never called: ``FakeBackend`` keeps the "volume" in a temp folder and
runs ``remote.run_pass`` with a fake detector when a call is spawned.
DE: Tests für das Cloud-Preset. Modal wird nie aufgerufen: ``FakeBackend`` hält das
„Volume“ in einem Temp-Ordner und führt ``remote.run_pass`` mit Fake-Detektor aus.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from volleytrack.cloud import remote
from volleytrack.cloud.client import (
    CloudPass,
    CloudPassCancelled,
    CloudSetupError,
    ModalBackend,
    run_cloud_pass,
)
from volleytrack.cloud.estimate import estimate, record_fps
from volleytrack.cv.detect import FakeDetector
from volleytrack.db.models import Base, Event, Job, User, Video


def fake_factory(kind, model, imgsz, class_id):
    return FakeDetector(pose=kind == "person")


class FakeBackend:
    """In-memory ``CloudBackend``: files below ``root``, calls finish on the first poll."""

    def __init__(self, root: Path, *, running_polls: int = 1) -> None:
        self.root = root
        self.calls: dict[str, dict] = {}
        self.spawned: list[dict] = []
        self.uploads: list[str] = []
        self.cancelled: list[str] = []
        self.removed: list[str] = []
        self.running_polls = running_polls
        self.not_deployed = False
        self.poll_script: list[str] = []  # forced states, e.g. ["lost"] or ["failed"]

    def check_deployed(self):
        if self.not_deployed:
            raise CloudSetupError("cloud_not_deployed", "run modal deploy")

    def remote_size(self, key):
        path = self.root / key
        return path.stat().st_size if path.is_file() else None

    def upload(self, local, key):
        self.uploads.append(key)
        (self.root / key).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local, self.root / key)

    def spawn(self, spec, gpu):
        call_id = f"fc-{len(self.spawned)}"
        self.spawned.append({**spec, "gpu": gpu})
        self.calls[call_id] = {"spec": spec, "polls": 0}
        return call_id

    def poll(self, call_id, timeout_s):
        if self.poll_script:
            state = self.poll_script.pop(0)
            return state, ({"error": "ValueError: boom"} if state == "failed" else None)
        call = self.calls[call_id]
        call["polls"] += 1
        if call["polls"] <= self.running_polls:
            return "running", None
        return "done", remote.run_pass(call["spec"], self.root, make_detector=fake_factory)

    def cancel(self, call_id):
        self.cancelled.append(call_id)

    def progress(self, key):
        return (5, 25)

    def list_files(self, key):
        folder = self.root / key
        return [str(p.relative_to(self.root)) for p in folder.iterdir()] if folder.is_dir() else []

    def download(self, key, local):
        local.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.root / key, local)

    def remove(self, key):
        self.removed.append(key)
        path = self.root / key
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


PERSON_SPEC = {
    "kind": "person",
    "model": "yolo11x-pose.pt",
    "imgsz": 1920,
    "stride": 1,
    "preset": "cloud",
    "model_label": "yolo11x-pose.pt",
    "crop": None,
    "crop_imgsz": None,
}


def _pass(tmp_path, sample_video, spec=PERSON_SPEC) -> CloudPass:
    local = tmp_path / "local"
    local.mkdir(exist_ok=True)
    return CloudPass(
        spec=spec,
        local_video=sample_video,
        video_key="owner/video/proxy.mp4",
        local_out=local / "detections",
        out_key="owner/video/detections",
        call_file=local / "cloud_call_detections.json",
        gpu="L4",
    )


def _run(backend, job, cancelled=lambda: False):
    stages: list[str] = []
    progress: list[tuple[int, int]] = []
    result = run_cloud_pass(
        backend,
        job,
        stage=stages.append,
        progress=lambda d, t: progress.append((d, t)),
        is_cancelled=cancelled,
        poll_s=0,
    )
    return result, stages, progress


def test_remote_pass_with_far_crop_writes_parts(tmp_path, sample_video) -> None:
    root = tmp_path / "vol"
    (root / "v").mkdir(parents=True)
    shutil.copyfile(sample_video, root / "v" / "proxy.mp4")
    spec = {
        **PERSON_SPEC,
        "video": "v/proxy.mp4",
        "out_dir": "v/detections",
        "crop": [100, 0, 320, 120],
        "crop_imgsz": 640,
    }
    result = remote.run_pass(spec, root, make_detector=fake_factory)
    assert result["frames_processed"] == 25
    # Full-frame box plus the crop box moved back to frame coordinates.
    # DE: Ganzbild-Box plus die in Bildkoordinaten zurückverschobene Ausschnitt-Box.
    assert result["detections"] == 50
    checkpoint = json.loads((root / "v/detections/checkpoint.json").read_text())
    assert checkpoint["complete"] is True
    assert remote.resolve_model("weights/ab-ball.pt", root) == str(root / "weights/ab-ball.pt")
    assert remote.resolve_model("yolo11x.pt", root) == "yolo11x.pt"


def test_cloud_pass_uploads_runs_downloads_and_cleans(tmp_path, sample_video) -> None:
    backend = FakeBackend(tmp_path / "vol")
    job = _pass(tmp_path, sample_video)
    # An old local pass must be replaced, not mixed with the new one.
    # DE: Ein alter lokaler Lauf wird ersetzt, nicht gemischt.
    job.local_out.mkdir(parents=True)
    (job.local_out / "part-00007.parquet").write_bytes(b"old")

    result, stages, progress = _run(backend, job)

    assert result["frames_processed"] == 25
    assert backend.uploads == ["owner/video/proxy.mp4"]
    assert backend.spawned[0]["out_dir"] == "owner/video/detections"
    assert backend.spawned[0]["gpu"] == "L4"
    assert progress == [(5, 25)]
    assert any("uploading" in s for s in stages)
    assert not (job.local_out / "part-00007.parquet").exists()
    rows = pq.read_table(job.local_out / "part-00000.parquet").num_rows
    assert rows == 25
    assert "owner/video/detections" in backend.removed
    assert not job.call_file.exists()

    # Second run: the video is already there with the same size, so no upload.
    # DE: Zweiter Lauf: das Video liegt schon dort, also kein Upload.
    _run(backend, job)
    assert backend.uploads == ["owner/video/proxy.mp4"]


def test_restarted_worker_attaches_to_running_call(tmp_path, sample_video) -> None:
    backend = FakeBackend(tmp_path / "vol", running_polls=100)
    job = _pass(tmp_path, sample_video)
    state = {"n": 0}

    def cancel_after_first_poll() -> bool:
        state["n"] += 1
        return state["n"] > 2

    # First worker: spawns, then is "killed" (simulated by cancelling only locally).
    # DE: Erster Worker startet den Aufruf und „stirbt“.
    with pytest.raises(CloudPassCancelled):
        _run(backend, job, cancel_after_first_poll)
    assert len(backend.spawned) == 1

    # A crash leaves the call file behind; write it back as a killed worker would.
    # DE: Ein Absturz hinterlässt die Datei; so zurückschreiben wie ein beendeter Worker.
    backend.cancelled.clear()
    from volleytrack.cloud.client import _spec_hash

    spec = {
        **PERSON_SPEC,
        "video": job.video_key,
        "out_dir": job.out_key,
        "progress_key": job.out_key,
    }
    job.call_file.write_text(json.dumps({"call_id": "fc-0", "spec_hash": _spec_hash(spec, "L4")}))
    backend.running_polls = 0
    backend.calls["fc-0"]["polls"] = 0
    _, stages, _ = _run(backend, job)
    assert len(backend.spawned) == 1  # attached, not paid twice
    assert any("attached" in s for s in stages)


def test_cancel_stops_remote_call(tmp_path, sample_video) -> None:
    backend = FakeBackend(tmp_path / "vol", running_polls=100)
    job = _pass(tmp_path, sample_video)
    calls = {"n": 0}

    def cancelled() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    with pytest.raises(CloudPassCancelled):
        _run(backend, job, cancelled)
    assert backend.cancelled == ["fc-0"]
    assert not job.call_file.exists()


def test_lost_call_is_started_again_and_failure_is_reported(tmp_path, sample_video) -> None:
    backend = FakeBackend(tmp_path / "vol", running_polls=0)
    job = _pass(tmp_path, sample_video)
    backend.poll_script = ["lost"]
    result, _, _ = _run(backend, job)
    assert len(backend.spawned) == 2
    assert result["frames_processed"] == 25

    backend.poll_script = ["failed"]
    with pytest.raises(RuntimeError, match="boom"):
        _run(backend, job)
    # The failed call is forgotten so a retry starts fresh (resuming remotely).
    # DE: Der gescheiterte Aufruf wird vergessen; ein Retry startet neu.
    assert not job.call_file.exists()


def test_estimate_uses_assumptions_then_measured_speed(tmp_path) -> None:
    first = estimate(frames=3600, video_bytes=500_000_000, gpu="L4", ball=True)
    assert first.passes == ["person", "ball"]
    assert not first.measured
    # 3600/12 + 3600/20 + 2×90 s startup = 660 s GPU.
    assert first.gpu_minutes == pytest.approx(11.0)
    assert first.upload_minutes == pytest.approx(1.7, abs=0.05)
    assert first.cost_usd == pytest.approx(660 * 0.000206 * 1.1, abs=0.01)

    path = tmp_path / "cloud_fps.json"
    record_fps(path, "person", "L4", 24.0)
    record_fps(path, "ball", "L4", 40.0)
    record_fps(path, "ball", "L4", 20.0)  # mean with the last value → 30
    second = estimate(frames=3600, video_bytes=0, gpu="L4", ball=True, measured_path=path)
    assert second.measured
    assert second.fps == {"person": 24.0, "ball": 30.0}
    assert estimate(frames=3600, video_bytes=0, gpu="L40S", ball=False).gpu_minutes < 5


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'w.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = make_session()
    user = User(username="local", role="admin")
    session.add(user)
    session.commit()
    event = Event(owner_id=user.id, kind="match", title="e")
    session.add(event)
    session.commit()
    session.add(
        Video(
            owner_id=user.id,
            event_id=event.id,
            original_filename="x.mp4",
            storage_dir="v",
            fps=25.0,
            width=320,
            height=240,
        )
    )
    session.commit()
    session.close()
    return make_session


def _running_job(factory, kind: str, preset: str) -> str:
    session = factory()
    video = session.scalar(select(Video))
    job = Job(owner_id=video.owner_id, video_id=video.id, kind=kind, preset=preset)
    job.status = "running"
    session.add(job)
    session.commit()
    job_id = job.id
    session.close()
    return job_id


def test_modal_processor_runs_detect_and_ball_in_the_cloud(factory, tmp_path, sample_video) -> None:
    from volleytrack.core.storage import LocalStorage
    from volleytrack.worker.cloud_processor import ModalProcessor

    storage = LocalStorage(tmp_path / "storage")
    storage.save("v/proxy.mp4", sample_video.read_bytes())
    backend = FakeBackend(tmp_path / "vol", running_polls=0)
    processor = ModalProcessor(storage, lambda: backend, poll_s=0)

    for kind in ("detect", "ball"):
        job_id = _running_job(factory, kind, "cloud")
        session = factory()
        processor.process(session, session.get(Job, job_id))
        session.close()
        session = factory()
        job = session.get(Job, job_id)
        assert job.status == "done", job.error
        assert job.stage.startswith("cloud: ")
        processor.maintain(session, force=True)
        session.close()

    owner = backend.spawned[0]["out_dir"].split("/")[0]
    assert backend.spawned[0]["model"] == "yolo11x-pose.pt"
    assert backend.spawned[1]["kind"] == "ball"
    assert backend.spawned[1]["model"] == "yolo11x.pt"
    assert (storage.path_for("v/detections") / "checkpoint.json").exists()
    assert (storage.path_for("v") / "ball_track.parquet").exists()
    # The proxy is removed from the cloud after the last pass; speeds are remembered.
    # DE: Der Proxy wird nach dem letzten Lauf entfernt; Geschwindigkeiten gemerkt.
    assert any(key.endswith("/proxy.mp4") and key.startswith(owner) for key in backend.removed)
    measured = json.loads(storage.path_for("cloud_fps.json").read_text())
    assert set(measured) == {"person:L40S", "ball:L40S"}


def test_modal_processor_leaves_local_presets_alone(factory, tmp_path, monkeypatch) -> None:
    from volleytrack.core.storage import LocalStorage
    from volleytrack.worker import processor as processor_module
    from volleytrack.worker.cloud_processor import ModalProcessor

    called: list[str] = []
    monkeypatch.setattr(
        processor_module.LocalGPUProcessor,
        "_process_detect",
        lambda self, db, job, video: called.append(job.preset),
    )

    def no_backend():
        raise AssertionError("a local preset must not touch Modal")

    processor = ModalProcessor(LocalStorage(tmp_path / "storage"), no_backend)
    job_id = _running_job(factory, "detect", "balanced")
    session = factory()
    processor.process(session, session.get(Job, job_id))
    session.close()
    assert called == ["balanced"]


def test_modal_app_declares_the_function() -> None:
    """The deploy module imports without network (skipped without the cloud extra).

    DE: Das Deploy-Modul lädt ohne Netz (ohne cloud-Extra übersprungen).
    """
    pytest.importorskip("modal")
    from volleytrack.cloud import modal_app

    assert modal_app.app.name == "volleytrack"
    assert hasattr(modal_app.run_pass, "spawn")


def _modal_backend(outcome):
    """Real ``ModalBackend`` whose calls end with ``outcome`` (an exception or a value).

    DE: Echtes ``ModalBackend``, dessen Aufrufe mit ``outcome`` enden.
    """
    modal = pytest.importorskip("modal")
    from types import SimpleNamespace

    class Call:
        def get(self, timeout):
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    backend = ModalBackend.__new__(ModalBackend)
    backend._modal = SimpleNamespace(
        exception=modal.exception, FunctionCall=SimpleNamespace(from_id=lambda _id: Call())
    )
    return backend


@pytest.mark.parametrize(
    ("make", "state"),
    [
        # Modal reports "not finished yet" with the builtin TimeoutError.
        # DE: Modal meldet „noch nicht fertig“ mit dem eingebauten TimeoutError.
        (lambda e: TimeoutError(), "running"),
        (lambda e: e.FunctionTimeoutError("24 h"), "lost"),
        (lambda e: e.OutputExpiredError(), "lost"),
        (lambda e: e.InternalFailure("worker died"), "lost"),
        (lambda e: e.ServiceError("unavailable"), "unreachable"),
        (lambda e: e.ConnectionError("no network"), "unreachable"),
        (lambda e: OSError("reset"), "unreachable"),
        (lambda e: e.RemoteError("boom"), "failed"),
        (lambda e: ValueError("boom"), "failed"),
        (lambda e: {"error": "ValueError: boom"}, "failed"),
        (lambda e: {"frames_processed": 5}, "done"),
    ],
)
def test_modal_poll_states(make, state) -> None:
    modal = pytest.importorskip("modal")
    assert _modal_backend(make(modal.exception)).poll("fc-1", 0.0)[0] == state


def test_connection_loss_keeps_the_running_call(tmp_path, sample_video, monkeypatch) -> None:
    backend = FakeBackend(tmp_path / "vol", running_polls=0)
    job = _pass(tmp_path, sample_video)
    backend.poll_script = ["unreachable", "unreachable"]
    result, stages, _ = _run(backend, job)
    assert result["frames_processed"] == 25
    assert len(backend.spawned) == 1  # never paid twice
    assert "cloud: no connection, waiting" in stages

    # Offline for too long: the job fails, but the call id stays for the next try.
    # DE: Zu lange offline: der Job scheitert, die Aufruf-ID bleibt erhalten.
    monkeypatch.setattr("volleytrack.cloud.client.MAX_UNREACHABLE_S", -1.0)
    backend.poll_script = ["unreachable"]
    with pytest.raises(CloudSetupError, match="cloud_unreachable"):
        _run(backend, job)
    assert job.call_file.exists()


def test_cleanup_error_does_not_fail_a_finished_pass(tmp_path, sample_video, monkeypatch) -> None:
    backend = FakeBackend(tmp_path / "vol", running_polls=0)
    job = _pass(tmp_path, sample_video)

    def broken(_key):
        raise ConnectionError("lost")

    monkeypatch.setattr(backend, "remove", broken)
    result, _, _ = _run(backend, job)
    assert result["frames_processed"] == 25
    assert not job.call_file.exists()


def _cloud_setup(factory, tmp_path, sample_video, **kwargs):
    from volleytrack.core.storage import LocalStorage
    from volleytrack.worker.cloud_processor import ModalProcessor

    storage = LocalStorage(tmp_path / "storage")
    storage.save("v/proxy.mp4", sample_video.read_bytes())
    backend = FakeBackend(tmp_path / "vol", **kwargs)
    return backend, ModalProcessor(storage, lambda: backend, poll_s=0)


def test_not_deployed_fails_before_the_upload(factory, tmp_path, sample_video) -> None:
    backend, processor = _cloud_setup(factory, tmp_path, sample_video)
    backend.not_deployed = True
    job_id = _running_job(factory, "detect", "cloud")
    session = factory()
    processor.process(session, session.get(Job, job_id))
    assert session.get(Job, job_id).error.startswith("cloud_not_deployed: ")
    assert backend.uploads == []
    session.close()


def test_failed_run_and_deleted_video_leave_nothing_in_the_cloud(
    factory, tmp_path, sample_video
) -> None:
    backend, processor = _cloud_setup(factory, tmp_path, sample_video)
    backend.poll_script = ["failed"]
    job_id = _running_job(factory, "detect", "cloud")
    session = factory()
    processor.process(session, session.get(Job, job_id))
    assert session.get(Job, job_id).status == "failed"
    remote_proxy = next(backend.root.rglob("proxy.mp4"))
    processor.maintain(session, force=True)
    assert not remote_proxy.exists()

    # A half-finished pass keeps its coordinates until the video is deleted in the app.
    # DE: Ein halber Lauf behält seine Koordinaten, bis das Video gelöscht wird.
    leftover = remote_proxy.parent / "detections" / "checkpoint.json"
    leftover.parent.mkdir(parents=True, exist_ok=True)
    leftover.write_text("{}")
    processor.maintain(session, force=True)
    assert leftover.exists()
    session.query(Job).delete()
    session.delete(session.scalar(select(Video)))
    session.commit()
    processor.maintain(session, force=True)
    assert not leftover.exists()
    assert list((tmp_path / "storage" / "cloud").iterdir()) == []
    session.close()


def test_cleanup_waits_for_queued_cloud_jobs_and_stops_orphaned_calls(
    factory, tmp_path, sample_video
) -> None:
    backend, processor = _cloud_setup(factory, tmp_path, sample_video)
    job_id = _running_job(factory, "detect", "cloud")
    session = factory()
    processor.process(session, session.get(Job, job_id))
    ball_id = _running_job(factory, "ball", "cloud")
    processor.maintain(session, force=True)
    assert any(backend.root.rglob("proxy.mp4"))  # the ball pass still needs it

    marker = next((tmp_path / "storage" / "cloud").iterdir())
    (marker / "call_ball_detections.json").write_text(json.dumps({"call_id": "fc-9"}))
    session.get(Job, ball_id).status = "cancelled"
    session.commit()
    processor.maintain(session, force=True)
    assert backend.cancelled == ["fc-9"]
    assert not any(backend.root.rglob("proxy.mp4"))
    session.close()


def test_code_hash_covers_everything_that_runs_remotely() -> None:
    """A module missing in REMOTE_SOURCES would let old cloud code run unnoticed.

    DE: Ein fehlendes Modul ließe alten Cloud-Code unbemerkt laufen.
    """
    import subprocess
    import sys

    from volleytrack.cloud.config import REMOTE_SOURCES, function_name

    code = (
        "import sys, volleytrack.cloud.remote, volleytrack.cloud.config, volleytrack.cv.ball;"
        "print(*[m for m in sys.modules if m.startswith('volleytrack.')])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    packages = {"volleytrack.cloud", "volleytrack.cv"}
    loaded = {
        m.removeprefix("volleytrack.").replace(".", "/") + ".py"
        for m in out.stdout.split()
        if m not in packages
    }
    assert loaded | {"cloud/modal_app.py"} == set(REMOTE_SOURCES)
    assert function_name().startswith("run_pass_")
