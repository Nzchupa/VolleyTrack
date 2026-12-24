"""Free disk space, and how much of it the app is going to need.

DE: Freier Plattenplatz und wie viel davon die App brauchen wird.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from volleytrack.core.storage import Storage
from volleytrack.db.models import Video

MB = 1024 * 1024
# Detections, tracks and positions took about 1.5 MB per minute on a match clip; more people
# in the picture take more.
# DE: Detektionen, Tracks und Positionen: etwa 1,5 MB je Minute bei einem Spielausschnitt;
# mehr Personen im Bild brauchen mehr.
RESULTS_PER_MINUTE = 5 * MB
# Left free for the database, temporary files and the system.
# DE: Bleibt frei für Datenbank, temporäre Dateien und das System.
RESERVE = 1024 * MB

_KERNEL = Path("/proc/version")
_WINDOWS_DISK = Path("/mnt/c")


def free_space(storage: Storage) -> dict:
    """Free bytes where the data lies; ``drive`` names a Windows disk that is the limit.

    WSL keeps its files in one image that grows on a Windows disk (C: unless it was moved)
    and reports the size the image may reach, not what Windows still has.
    DE: WSL speichert in einem wachsenden Abbild auf einer Windows-Platte (C:, wenn nicht
    verschoben) und meldet dessen Höchstgröße, nicht den wirklich freien Platz.
    """
    folder = storage.path_for(".")
    while not folder.exists():
        folder = folder.parent
    free = shutil.disk_usage(folder).free
    drive = None
    try:
        in_wsl = "microsoft" in _KERNEL.read_text().lower()
        if in_wsl and not folder.is_relative_to("/mnt") and _WINDOWS_DISK.is_dir():
            windows_free = shutil.disk_usage(_WINDOWS_DISK).free
            if windows_free < free:
                free, drive = windows_free, "C:"
    except OSError:
        pass  # no such file or disk: the plain number is all there is
    return {"free_bytes": free, "reserve_bytes": RESERVE, "drive": drive}


def processing_bytes(video: Video) -> int:
    """Space the results of one video need, on the safe side (DE: Platzbedarf, großzügig)."""
    return int((video.duration_s or 0.0) / 60.0 * RESULTS_PER_MINUTE)
