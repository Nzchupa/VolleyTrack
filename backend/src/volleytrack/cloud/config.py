"""Names shared by the Modal app and the worker client (no Modal import).

DE: Namen, die Modal-App und Worker-Client teilen (ohne Modal-Import).
"""

from __future__ import annotations

APP_NAME = "volleytrack"
FUNCTION_NAME = "run_pass"
DATA_VOLUME = "volleytrack-data"  # uploaded proxies and pass outputs, cleaned after download
MODELS_VOLUME = "volleytrack-models"  # downloaded YOLO weights, kept between runs
PROGRESS_DICT = "volleytrack-progress"
DATA_MOUNT = "/data"
MODELS_MOUNT = "/models"
DEFAULT_GPU = "L40S"
# Longest single call; a longer video simply continues from its checkpoint in a new call.
# DE: Längster einzelner Aufruf; ein längeres Video setzt in einem neuen Aufruf fort.
TIMEOUT_S = 24 * 3600
