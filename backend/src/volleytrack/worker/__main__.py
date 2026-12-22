"""Worker entry point: `python -m volleytrack.worker`.

DE: Worker-Einstiegspunkt: `python -m volleytrack.worker`.
"""

from __future__ import annotations

import fcntl
import sys

from volleytrack.core.config import get_settings
from volleytrack.core.logging import configure_logging
from volleytrack.core.storage import LocalStorage
from volleytrack.worker.cloud_processor import ModalProcessor
from volleytrack.worker.loop import run_worker


def main() -> None:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    # Local GPU for every preset except the cloud one, which runs detection on Modal; the
    # Modal client is only created when a cloud job runs, so offline use is unchanged.
    # DE: Lokale GPU für alle Presets außer Cloud; der Modal-Client entsteht erst beim
    # ersten Cloud-Job, offline ändert sich nichts.
    # One worker per data folder: a second one would take over the running job.
    # The lock is released by the OS, also after a crash.
    # DE: Ein Worker je Datenordner; ein zweiter würde den laufenden Job übernehmen.
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = (settings.DATA_DIR / "worker.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("another worker is already running for this data folder")
    processor = ModalProcessor(LocalStorage(settings.DATA_DIR))
    run_worker(processor)


if __name__ == "__main__":
    main()
