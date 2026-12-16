"""Worker side of a cloud pass: upload, start, follow, download, clean up (D39).

``run_cloud_pass`` only talks to a ``CloudBackend``; ``ModalBackend`` is the real one
(Modal SDK, imported lazily), tests use an in-memory fake. The id of the running call is
kept in a small file next to the outputs, so a restarted worker attaches to the call
instead of paying for a second one; a lost call is started again and the remote pass
continues from its own checkpoint.
DE: Worker-Seite eines Cloud-Durchlaufs. ``run_cloud_pass`` spricht nur mit einem
``CloudBackend``; ``ModalBackend`` ist das echte (Modal-SDK, lazy importiert), Tests
nutzen eine Attrappe. Die ID des laufenden Aufrufs liegt in einer kleinen Datei, damit
ein neu gestarteter Worker sich wieder anhängt statt doppelt zu bezahlen.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from volleytrack.cloud.config import APP_NAME, DATA_VOLUME, FUNCTION_NAME, PROGRESS_DICT

PollState = Literal["running", "done", "lost", "failed"]

# A lost call (expired, deleted) is started again at most this often per pass.
# DE: Ein verlorener Aufruf wird pro Durchlauf höchstens so oft neu gestartet.
MAX_RESTARTS = 3


class CloudPassCancelled(Exception):
    """The job was cancelled; the remote call was stopped (its checkpoint stays).

    DE: Der Job wurde abgebrochen; der entfernte Aufruf wurde gestoppt.
    """


class CloudBackend(Protocol):
    """Remote storage + function calls. Keys are paths inside the data volume.

    DE: Entfernter Speicher + Funktionsaufrufe. Schlüssel sind Pfade im Daten-Volume.
    """

    def remote_size(self, key: str) -> int | None: ...

    def upload(self, local: Path, key: str) -> None: ...

    def spawn(self, spec: dict[str, Any], gpu: str) -> str: ...

    def poll(self, call_id: str, timeout_s: float) -> tuple[PollState, dict | None]:
        """``done`` + summary, ``running``, ``lost`` (start again) or ``failed`` + error."""
        ...

    def cancel(self, call_id: str) -> None: ...

    def progress(self, key: str) -> tuple[int, int] | None: ...

    def list_files(self, key: str) -> list[str]: ...

    def download(self, key: str, local: Path) -> None: ...

    def remove(self, key: str) -> None: ...


@dataclass(frozen=True)
class CloudPass:
    """One pass: what to run and where its files live on both sides.

    DE: Ein Durchlauf: was laufen soll und wo seine Dateien auf beiden Seiten liegen.
    """

    spec: dict[str, Any]  # kind, model, imgsz, stride, preset, model_label, crop, …
    local_video: Path
    video_key: str
    local_out: Path  # local detections folder (part-*.parquet + checkpoint.json)
    out_key: str
    call_file: Path
    gpu: str


def _spec_hash(spec: dict[str, Any], gpu: str) -> str:
    raw = json.dumps({"spec": spec, "gpu": gpu}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _read_call(call_file: Path, spec_hash: str) -> str | None:
    try:
        data = json.loads(call_file.read_text())
    except (OSError, ValueError):
        return None
    return data.get("call_id") if data.get("spec_hash") == spec_hash else None


def run_cloud_pass(
    backend: CloudBackend,
    job: CloudPass,
    *,
    stage: Callable[[str], None],
    progress: Callable[[int, int], None],
    is_cancelled: Callable[[], bool],
    poll_s: float = 3.0,
) -> dict[str, Any]:
    """Run ``job`` remotely and replace the local outputs with the remote ones.

    Returns the remote summary (frames_processed, total_frames, detections, elapsed_s,
    frames_resumed). Raises ``CloudPassCancelled`` once ``is_cancelled()`` is true.
    DE: ``job`` entfernt ausführen und die lokalen Ausgaben durch die entfernten ersetzen.
    """
    size = job.local_video.stat().st_size
    if backend.remote_size(job.video_key) != size:
        stage(f"cloud: uploading video {size / 1e6:.0f} MB")
        backend.upload(job.local_video, job.video_key)
    if is_cancelled():
        raise CloudPassCancelled(job.out_key)

    spec = {
        **job.spec,
        "video": job.video_key,
        "out_dir": job.out_key,
        "progress_key": job.out_key,
    }
    spec_hash = _spec_hash(spec, job.gpu)

    def spawn() -> str:
        call_id = backend.spawn(spec, job.gpu)
        job.call_file.parent.mkdir(parents=True, exist_ok=True)
        job.call_file.write_text(json.dumps({"call_id": call_id, "spec_hash": spec_hash}))
        return call_id

    call_id = _read_call(job.call_file, spec_hash)
    stage(f"cloud: {'attached' if call_id else 'starting'} ({job.gpu})")
    if call_id is None:
        call_id = spawn()
    restarts = 0
    while True:
        if is_cancelled():
            backend.cancel(call_id)
            job.call_file.unlink(missing_ok=True)
            raise CloudPassCancelled(job.out_key)
        state, result = backend.poll(call_id, poll_s)
        if state == "done":
            break
        if state == "failed":
            # The remote pass raised: forget the call, so a retry starts a new one (which
            # continues from the remote checkpoint) instead of re-reading this error.
            # DE: Der entfernte Lauf schlug fehl: Aufruf vergessen, damit ein Retry neu
            # startet (ab dem entfernten Checkpoint) statt diesen Fehler erneut zu lesen.
            job.call_file.unlink(missing_ok=True)
            error = (result or {}).get("error", "unknown error")
            raise RuntimeError(f"cloud pass failed: {error}")
        if state == "lost":
            restarts += 1
            if restarts > MAX_RESTARTS:
                raise RuntimeError("cloud call lost too often; try again later")
            call_id = spawn()
            continue
        reported = backend.progress(job.out_key)
        if reported is not None:
            progress(*reported)

    stage("cloud: downloading results")
    _download_outputs(backend, job.out_key, job.local_out)
    backend.remove(job.out_key)
    job.call_file.unlink(missing_ok=True)
    return dict(result or {})


def _download_outputs(backend: CloudBackend, out_key: str, local_out: Path) -> None:
    """Download into a temp folder first, then swap: a failed download keeps the old pass.

    DE: Erst in einen Temp-Ordner laden, dann tauschen: ein Fehler lässt den alten Lauf.
    """
    names = sorted(Path(path).name for path in backend.list_files(out_key))
    if not any(name.startswith("part-") or name == "checkpoint.json" for name in names):
        raise RuntimeError("cloud pass finished without output files")
    tmp = local_out.with_name(local_out.name + ".cloud-tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name in names:
        backend.download(f"{out_key}/{name}", tmp / name)
    local_out.mkdir(parents=True, exist_ok=True)
    for old in [*local_out.glob("part-*.parquet"), local_out / "checkpoint.json"]:
        old.unlink(missing_ok=True)
    for new in tmp.iterdir():
        new.replace(local_out / new.name)
    tmp.rmdir()


def modal_configured() -> bool:
    """A Modal token exists (``modal setup`` wrote ~/.modal.toml, or env variables).

    DE: Ein Modal-Token ist vorhanden (~/.modal.toml oder Umgebungsvariablen).
    """
    if os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET"):
        return True
    config = Path(os.environ.get("MODAL_CONFIG_PATH", Path.home() / ".modal.toml"))
    return config.exists()


class ModalBackend:
    """``CloudBackend`` on Modal. The token comes from Modal's own config, never from us.

    DE: ``CloudBackend`` auf Modal. Das Token kommt aus Modals eigener Konfiguration.
    """

    def __init__(
        self,
        *,
        app_name: str = APP_NAME,
        function_name: str = FUNCTION_NAME,
        volume_name: str = DATA_VOLUME,
        progress_name: str = PROGRESS_DICT,
    ) -> None:
        try:
            import modal
        except ImportError as exc:
            raise RuntimeError(
                "the Modal SDK is missing; run `uv sync --extra gpu --extra cloud`"
            ) from exc
        self._modal = modal
        self._volume = modal.Volume.from_name(volume_name, create_if_missing=True)
        self._function = modal.Function.from_name(app_name, function_name)
        self._progress = modal.Dict.from_name(progress_name, create_if_missing=True)

    def check_deployed(self) -> None:
        """Raise a clear error when the app was not deployed yet.

        DE: Klare Fehlermeldung, wenn die App noch nicht deployt wurde.
        """
        try:
            self._function.hydrate()
        except self._modal.exception.NotFoundError as exc:
            raise RuntimeError(
                "Modal app is not deployed; run "
                "`uv run modal deploy -m volleytrack.cloud.modal_app` in backend/"
            ) from exc

    def remote_size(self, key: str) -> int | None:
        try:
            entries = self._volume.listdir(key)
        except (FileNotFoundError, self._modal.exception.NotFoundError):
            return None
        return int(entries[0].size) if len(entries) == 1 else None

    def upload(self, local: Path, key: str) -> None:
        with self._volume.batch_upload(force=True) as batch:
            batch.put_file(str(local), key)

    def spawn(self, spec: dict[str, Any], gpu: str) -> str:
        self.check_deployed()
        return self._function.with_options(gpu=gpu).spawn(spec).object_id

    def poll(self, call_id: str, timeout_s: float) -> tuple[PollState, dict | None]:
        errors = self._modal.exception
        try:
            call = self._modal.FunctionCall.from_id(call_id)
            return "done", call.get(timeout=timeout_s)
        except (errors.OutputExpiredError, errors.NotFoundError):
            return "lost", None
        except errors.TimeoutError:
            return "running", None
        except errors.ConnectionError:
            raise  # transport problem: the call may still run; a retry attaches again
        except Exception as exc:  # noqa: BLE001 - the remote pass raised this
            return "failed", {"error": f"{type(exc).__name__}: {exc}"}

    def cancel(self, call_id: str) -> None:
        try:
            self._modal.FunctionCall.from_id(call_id).cancel()
        except self._modal.exception.NotFoundError:
            pass

    def progress(self, key: str) -> tuple[int, int] | None:
        value = self._progress.get(key)
        if not isinstance(value, dict):
            return None
        return int(value.get("done", 0)), int(value.get("total", 0))

    def list_files(self, key: str) -> list[str]:
        try:
            entries = self._volume.listdir(key, recursive=True)
        except (FileNotFoundError, self._modal.exception.NotFoundError):
            return []
        file_type = self._modal.volume.FileEntryType.FILE
        return [entry.path for entry in entries if entry.type == file_type]

    def download(self, key: str, local: Path) -> None:
        local.parent.mkdir(parents=True, exist_ok=True)
        with local.open("wb") as fileobj:
            self._volume.read_file_into_fileobj(key, fileobj)

    def remove(self, key: str) -> None:
        try:
            self._volume.remove_file(key, recursive=True)
        except (FileNotFoundError, self._modal.exception.NotFoundError):
            pass
