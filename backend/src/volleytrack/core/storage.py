"""Storage abstraction for user media and derived files.

All file access for user data goes through ``Storage``; v1 uses ``LocalStorage``
rooted at ``DATA_DIR``. Later milestones may add remote backends behind the same
protocol.
DE: Jeglicher Dateizugriff für Nutzerdaten läuft über ``Storage``; v1 nutzt
``LocalStorage`` mit Wurzel ``DATA_DIR``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import IO, Protocol

from volleytrack.core.config import get_settings


class Storage(Protocol):
    """File operations keyed by a relative path within the storage root."""

    def save(self, key: str, data: bytes) -> Path: ...

    def open(self, key: str, mode: str = "rb") -> IO: ...

    def path_for(self, key: str) -> Path: ...

    def delete_tree(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...


def write_text_atomic(path: Path, text: str) -> None:
    """Replace a derived file in one step, so the API never reads a half-written one.

    DE: Abgeleitete Datei in einem Schritt ersetzen, die API liest nie eine halbe.
    """
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


class LocalStorage:
    """Filesystem storage confined to a root directory.

    DE: Dateisystem-Speicher, auf ein Wurzelverzeichnis beschränkt.
    """

    def __init__(self, root: Path):
        self.root = root.resolve()

    def _resolve(self, key: str) -> Path:
        path = (self.root / key).resolve()
        # Refuse keys that escape the storage root (path traversal guard).
        if not path.is_relative_to(self.root):
            raise ValueError(f"storage key escapes root: {key!r}")
        return path

    def path_for(self, key: str) -> Path:
        return self._resolve(key)

    def save(self, key: str, data: bytes) -> Path:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def open(self, key: str, mode: str = "rb") -> IO:
        path = self._resolve(key)
        if "w" in mode or "a" in mode or "x" in mode:
            path.parent.mkdir(parents=True, exist_ok=True)
        return path.open(mode)

    def delete_tree(self, key: str) -> None:
        path = self._resolve(key)
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()


def get_storage() -> Storage:
    """FastAPI dependency returning a ``LocalStorage`` rooted at ``DATA_DIR``.

    DE: FastAPI-Dependency, die einen ``LocalStorage`` mit Wurzel ``DATA_DIR`` liefert.
    """
    return LocalStorage(get_settings().DATA_DIR)
