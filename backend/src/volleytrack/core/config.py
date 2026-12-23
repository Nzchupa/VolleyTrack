"""Application settings loaded from environment variables / .env.

DE: Einstellungen aus Umgebungsvariablen / .env geladen.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> core -> volleytrack -> src -> backend -> repo root
# DE: parents[4] zeigt vom Paketpfad aus auf das Repo-Wurzelverzeichnis.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_DATA_DIR = _REPO_ROOT / "data"


class Settings(BaseSettings):
    """Runtime configuration for the backend.

    DE: Laufzeitkonfiguration des Backends.
    """

    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    MODE: str = "local"  # "local" (single user) or "server" (multi-user, v2)
    DATA_DIR: Path = _DEFAULT_DATA_DIR
    DATABASE_URL: str = f"sqlite:///{_DEFAULT_DATA_DIR / 'app.db'}"
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"

    # Recognise players by looks and jersey number after tracking (SPEC §5.5a, D52). The first
    # run downloads two networks (105 MB) into DATA_DIR/models.
    # DE: Spieler nach dem Tracking an Aussehen und Rückennummer erkennen; der erste Lauf
    # lädt zwei Netze (105 MB) nach DATA_DIR/models.
    PLAYER_LOOKS: bool = True

    # Ball pass (SPEC §5.4b). Empty BALL_MODEL = the bundled network; a path = own weights,
    # .npz for the same network or .pt for a YOLO model (class BALL_CLASS_ID).
    # DE: Ball-Durchlauf. Leeres BALL_MODEL = mitgeliefertes Netz; ein Pfad = eigene Gewichte,
    # .npz für dasselbe Netz oder .pt für ein YOLO-Modell (Klasse BALL_CLASS_ID).
    BALL_ENABLED: bool = True
    BALL_MODEL: str = ""
    BALL_CLASS_ID: int = 0
    BALL_IMGSZ: int = 0  # 0 = size of the preset

    # Preset "eco" (D41). TensorRT is used when installed (scripts/setup-tensorrt.sh); the
    # GPU rests at GPU_PAUSE_C until it is down to GPU_RESUME_C (0 = no pauses).
    # DE: Preset "eco". TensorRT wird genutzt, wenn installiert; die GPU pausiert ab
    # GPU_PAUSE_C bis GPU_RESUME_C (0 = keine Pausen).
    ECO_TENSORRT: bool = True
    ECO_GPU_DECODE: bool = True
    GPU_PAUSE_C: float = 80.0
    GPU_RESUME_C: float = 70.0

    # Cloud preset on Modal (D39). The token is read by Modal from ~/.modal.toml
    # (`modal setup`), never from this file. GPU: T4, L4, A10, L40S, A100-40GB, A100-80GB.
    # DE: Cloud-Preset auf Modal. Das Token liest Modal aus ~/.modal.toml, nie von hier.
    MODAL_GPU: str = "L40S"

    @property
    def is_local_mode(self) -> bool:
        """True when running as the single-user local app.

        DE: True im lokalen Einzelbenutzer-Betrieb.
        """
        return self.MODE == "local"


@lru_cache
def get_settings() -> Settings:
    """Return the cached process-wide settings.

    DE: Gepufferte, prozessweite Einstellungen zurückgeben.
    """
    return Settings()
