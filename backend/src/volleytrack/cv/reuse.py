"""Results kept between runs, found again by what they were worked out from.

After a manual correction most of a match is the same as before. The slow steps (jumps,
touches, serve speeds) therefore ask here first: the key is a hash of everything the result
follows from, so only what a correction really touches is worked out again, and nobody has to
list which correction affects what. The code of ``cv/`` is part of every key: after an update
of the program nothing old is taken over.
DE: Ergebnisse, die zwischen Läufen bleiben und über ihre Eingaben wiedergefunden werden. Nach
einer Korrektur ist das meiste eines Spiels wie vorher. Der Schlüssel ist ein Hash von allem,
woraus das Ergebnis folgt; neu gerechnet wird nur, was eine Korrektur wirklich betrifft. Der
Code von ``cv/`` gehört zu jedem Schlüssel: nach einem Update gilt nichts Altes mehr.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import scipy

# Results no run has asked for in this many runs are dropped; until then an undo is instant.
# DE: So viele Läufe lang ungenutzte Ergebnisse fallen weg; bis dahin ist ein Undo sofort da.
KEEP_RUNS = 5


@lru_cache(maxsize=1)
def _code_key() -> bytes:
    digest = hashlib.blake2b(f"{np.__version__} {scipy.__version__}".encode())
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.name.encode() + path.read_bytes())
    return digest.digest()


def key_of(*parts: Any) -> str:
    """Key of a result that follows from ``parts`` (arrays or anything with a clear ``repr``).

    DE: Schlüssel eines Ergebnisses, das aus ``parts`` folgt (Arrays oder Werte mit ``repr``).
    """
    digest = hashlib.blake2b(_code_key(), digest_size=20)
    for part in parts:
        if isinstance(part, np.ndarray) and part.dtype != object:
            digest.update(f"{part.dtype}{part.shape}".encode())
            digest.update(np.ascontiguousarray(part))
        else:
            value = part.tolist() if isinstance(part, np.ndarray) else part
            digest.update(repr(value).encode() + b"\0")
    return digest.hexdigest()


class Kept:
    """JSON values by key in one file. A missing or broken file only means more work.

    DE: JSON-Werte je Schlüssel in einer Datei. Fehlt sie oder ist sie defekt, wird nur
    mehr gerechnet.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._entries: dict[str, list] = {}  # key → [runs since last use, value]
        self._used: set[str] = set()
        self.hits = self.misses = 0
        try:
            entries = json.loads(gzip.decompress(path.read_bytes()))
            if isinstance(entries, dict):
                self._entries = entries
        except (OSError, EOFError, ValueError, zlib.error):
            pass

    def __contains__(self, key: str) -> bool:
        found = key in self._entries
        self.hits += found
        self.misses += not found
        return found

    def __getitem__(self, key: str) -> Any:
        self._used.add(key)
        return self._entries[key][1]

    def __setitem__(self, key: str, value: Any) -> None:
        self._used.add(key)
        self._entries[key] = [0, value]

    def save(self) -> None:
        kept = {}
        for key, (age, value) in self._entries.items():
            age = 0 if key in self._used else age + 1
            if age <= KEEP_RUNS:
                kept[key] = [age, value]
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.write_bytes(gzip.compress(json.dumps(kept).encode(), compresslevel=1))
        tmp.replace(self._path)
