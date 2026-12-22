"""Modal app for cloud detection (D39). Deploy from ``backend/``:

    uv run modal deploy -m volleytrack.cloud.modal_app

Set ``VT_MODAL_GPU`` at deploy time to change the default GPU (``L40S``); the worker can
also pick one per call with ``MODAL_GPU`` in ``.env``. Only this module imports Modal at
import time; the worker imports it lazily through ``client``.
DE: Modal-App für die Cloud-Erkennung (D39). Deploy aus ``backend/`` mit dem Befehl oben.
Nur dieses Modul importiert Modal direkt; der Worker lädt es erst bei Bedarf.
"""

from __future__ import annotations

import os
import time
import traceback
from pathlib import Path

import modal

from volleytrack.cloud.config import (
    APP_NAME,
    CODE_HASH_ENV,
    DATA_MOUNT,
    DATA_VOLUME,
    DEFAULT_GPU,
    MODELS_MOUNT,
    MODELS_VOLUME,
    PROGRESS_DICT,
    TIMEOUT_S,
    code_hash,
    function_name,
)

app = modal.App(APP_NAME)

# Same library versions as the local lock file, so both sides detect the same way.
# DE: Gleiche Bibliotheksversionen wie lokal, damit beide Seiten gleich erkennen.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "libgl1", "libglib2.0-0")
    .uv_pip_install(
        "torch==2.11.0",
        "torchvision==0.26.0",
        "ultralytics==8.4.239",
        "av==19.1.0",
        "pyarrow==26.0.1",
        "numpy==2.5.5",
        "scipy==1.18.1",
    )
    # Ultralytics writes its settings next to the cached weights.
    # DE: Ultralytics legt seine Einstellungen neben die gecachten Gewichte.
    .env({"YOLO_CONFIG_DIR": f"{MODELS_MOUNT}/config", CODE_HASH_ENV: code_hash()})
    .add_local_python_source("volleytrack")
)

data_volume = modal.Volume.from_name(DATA_VOLUME, create_if_missing=True)
models_volume = modal.Volume.from_name(MODELS_VOLUME, create_if_missing=True)

# Commit the data volume this often, so a killed container loses at most this much work.
# DE: So oft committen, damit ein beendeter Container höchstens so viel Arbeit verliert.
COMMIT_EVERY_S = 120.0


@app.function(
    name=function_name(),
    image=image,
    gpu=os.environ.get("VT_MODAL_GPU", DEFAULT_GPU),
    volumes={DATA_MOUNT: data_volume, MODELS_MOUNT: models_volume},
    timeout=TIMEOUT_S,
)
def run_pass(spec: dict) -> dict:
    """Run one person or ball pass on an uploaded proxy; see ``remote.run_pass``.

    DE: Einen Personen- oder Ball-Durchlauf auf einem hochgeladenen Proxy ausführen.
    """
    from volleytrack.cloud.remote import run_pass as run

    data_volume.reload()
    progress_store = modal.Dict.from_name(PROGRESS_DICT, create_if_missing=True)
    last_commit = time.monotonic()

    def report(done: int, total: int) -> None:
        nonlocal last_commit
        progress_store.put(spec["progress_key"], {"done": done, "total": total})
        if time.monotonic() - last_commit >= COMMIT_EVERY_S:
            data_volume.commit()
            last_commit = time.monotonic()

    # Stock weights ("yolo11x-pose.pt") download into the working directory: keep them
    # on the models volume so the next call does not download them again.
    # DE: Standardgewichte landen im Arbeitsverzeichnis: auf dem Modell-Volume behalten.
    os.chdir(MODELS_MOUNT)
    try:
        return run(spec, Path(DATA_MOUNT), progress=report)
    except Exception as exc:  # noqa: BLE001 - returned, so it cannot look like a network error
        # The client also gets exceptions of the connection itself; only an error that
        # comes back as a value is certainly one of this pass.
        # DE: Der Client sieht auch Verbindungsfehler als Exceptions; nur ein als Wert
        # zurückgegebener Fehler stammt sicher aus diesem Lauf.
        traceback.print_exc()
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        data_volume.commit()
        models_volume.commit()
