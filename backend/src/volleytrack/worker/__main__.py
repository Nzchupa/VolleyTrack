"""Worker entry point (stub).

The real job loop (poll ``jobs``, claim, run via ``Processor``) arrives in M3. This
stub lets ``scripts/dev.sh`` start the worker process without doing any work.
DE: Der echte Job-Loop (Polling, Claim, Ausführung über ``Processor``) kommt in M3.
"""

from __future__ import annotations

import logging
import time

from volleytrack.core.config import get_settings
from volleytrack.core.logging import configure_logging

logger = logging.getLogger("volleytrack.worker")


def main() -> None:
    configure_logging(get_settings().LOG_LEVEL)
    logger.info("worker stub running (no-op until M3)")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
