"""Cloud preset services: is Modal set up, and what would a run cost (D39).

DE: Cloud-Preset-Services: ist Modal eingerichtet, und was kostet ein Lauf (D39).
"""

from __future__ import annotations

import importlib.util

from volleytrack.cloud.client import CloudSetupError, ModalBackend, modal_configured
from volleytrack.cloud.estimate import estimate
from volleytrack.core.config import get_settings
from volleytrack.core.storage import Storage
from volleytrack.cv.detect import PRESETS
from volleytrack.db.models import Video
from volleytrack.services.videos import proxy_key

MEASURED_FPS_FILE = "cloud_fps.json"


def cloud_status() -> dict:
    """Local checks only (no network): SDK installed and a token configured.

    Whether the app is deployed is checked when the first cloud job starts.
    DE: Nur lokale Prüfungen (ohne Netz): SDK installiert und Token vorhanden. Ob die
    App deployt ist, prüft der erste Cloud-Job.
    """
    installed = importlib.util.find_spec("modal") is not None
    configured = modal_configured()
    if not installed:
        problem = "sdk_missing"
    elif not configured:
        problem = "token_missing"
    else:
        problem = None
    return {
        "installed": installed,
        "configured": configured,
        "ready": problem is None,
        "problem": problem,
        "gpu": get_settings().MODAL_GPU,
    }


def deploy_problem() -> str | None:
    """Ask Modal whether this version of the app is deployed (network, about a second).

    ``None`` also when Modal cannot be reached: the job reports that itself.
    DE: Modal fragen, ob diese App-Version deployt ist; ``None`` auch ohne Verbindung.
    """
    try:
        ModalBackend().check_deployed()
    except CloudSetupError as exc:
        return exc.code.removeprefix("cloud_")
    except Exception:  # noqa: BLE001 - offline or Modal down; not a setup problem
        return None
    return None


def video_estimate(storage: Storage, video: Video, *, preset: str = "cloud") -> dict:
    """Status plus the estimate for one video (frames from duration × proxy fps).

    DE: Status plus Schätzung für ein Video (Frames aus Dauer × Proxy-fps).
    """
    settings = get_settings()
    proxy = storage.path_for(proxy_key(video))
    frames = int(round((video.duration_s or 0.0) * (video.fps or 0.0)))
    result = estimate(
        frames=frames,
        video_bytes=proxy.stat().st_size if proxy.exists() else 0,
        gpu=settings.MODAL_GPU,
        ball=settings.BALL_ENABLED,
        stride=PRESETS[preset].stride,
        measured_path=storage.path_for(MEASURED_FPS_FILE),
    )
    status = cloud_status()
    if status["ready"] and (problem := deploy_problem()):
        status = {**status, "ready": False, "problem": problem}
    return {"status": status, "estimate": result.to_dict()}
