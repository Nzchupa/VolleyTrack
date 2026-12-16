"""Worker entry point: `python -m volleytrack.worker`.

DE: Worker-Einstiegspunkt: `python -m volleytrack.worker`.
"""

from __future__ import annotations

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
    processor = ModalProcessor(LocalStorage(settings.DATA_DIR))
    run_worker(processor)


if __name__ == "__main__":
    main()
