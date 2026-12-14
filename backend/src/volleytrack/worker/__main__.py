"""Worker entry point: `python -m volleytrack.worker`.

DE: Worker-Einstiegspunkt: `python -m volleytrack.worker`.
"""

from __future__ import annotations

from volleytrack.core.config import get_settings
from volleytrack.core.logging import configure_logging
from volleytrack.core.storage import LocalStorage
from volleytrack.worker.loop import run_worker
from volleytrack.worker.processor import LocalGPUProcessor


def main() -> None:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    processor = LocalGPUProcessor(LocalStorage(settings.DATA_DIR))
    run_worker(processor)


if __name__ == "__main__":
    main()
