"""Names shared by the Modal app and the worker client (no Modal import).

DE: Namen, die Modal-App und Worker-Client teilen (ohne Modal-Import).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

APP_NAME = "volleytrack"
DATA_VOLUME = "volleytrack-data"  # uploaded proxies and pass outputs, cleaned after download
MODELS_VOLUME = "volleytrack-models"  # downloaded YOLO weights, kept between runs
PROGRESS_DICT = "volleytrack-progress"
DATA_MOUNT = "/data"
MODELS_MOUNT = "/models"
DEFAULT_GPU = "L40S"
# Longest single call; a longer video simply continues from its checkpoint in a new call.
# DE: Längster einzelner Aufruf; ein längeres Video setzt in einem neuen Aufruf fort.
TIMEOUT_S = 24 * 3600

# Every volleytrack module that runs inside the container (checked by a test).
# DE: Alle volleytrack-Module, die im Container laufen (per Test geprüft).
REMOTE_SOURCES = (
    "cloud/config.py",
    "cloud/modal_app.py",
    "cloud/remote.py",
    "cv/ball.py",
    "cv/detect.py",
    "cv/geometry.py",
    "cv/lens.py",
    "cv/keypoints.py",
    "cv/rows.py",
    "cv/schedule.py",
)
CODE_HASH_ENV = "VT_CODE_HASH"


def code_hash() -> str:
    """Short hash of the code that runs in the cloud.

    The image carries the value computed at deploy time, so the container and the
    deploying machine always agree on it.
    DE: Kurzer Hash des Cloud-Codes. Das Image trägt den Wert vom Deploy, damit Container
    und deployender Rechner immer übereinstimmen.
    """
    deployed = os.environ.get(CODE_HASH_ENV)
    if deployed:
        return deployed
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for name in REMOTE_SOURCES:
        digest.update(name.encode())
        digest.update((root / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def function_name() -> str:
    """Name of the deployed function; it contains the code hash.

    After an update without a new deploy the name is not found, so old cloud code can
    never run unnoticed.
    DE: Name der deployten Funktion mit Code-Hash. Nach einem Update ohne neues Deploy
    wird der Name nicht gefunden; alter Cloud-Code läuft also nie unbemerkt.
    """
    return f"run_pass_{code_hash()}"
