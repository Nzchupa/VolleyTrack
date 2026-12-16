"""Cloud preset services: is Modal set up, and what would a run cost (D39).

DE: Cloud-Preset-Services: ist Modal eingerichtet, und was kostet ein Lauf (D39).
"""

from __future__ import annotations

import importlib.util

from volleytrack.cloud.client import modal_configured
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
    return {"status": cloud_status(), "estimate": result.to_dict()}
