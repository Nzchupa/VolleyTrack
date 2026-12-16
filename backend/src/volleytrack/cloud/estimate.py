"""Rough time and cost of a cloud run, shown before it starts (D39).

Assumed speeds are for the cloud preset on an L4 and are replaced by the speed measured
on the owner's own runs as soon as there is one.
DE: Grobe Zeit und Kosten eines Cloud-Laufs, vor dem Start angezeigt. Angenommene
Geschwindigkeiten gelten für L4 und werden durch gemessene ersetzt, sobald es welche gibt.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

# Modal list prices, USD per GPU-second (modal.com/pricing, December 2026).
# DE: Modal-Listenpreise in USD je GPU-Sekunde (Dezember 2026).
GPU_PRICE_USD_PER_S: dict[str, float] = {
    "T4": 0.000150,
    "L4": 0.000206,
    "A10": 0.000275,
    "A10G": 0.000275,
    "L40S": 0.000553,
    "A100-40GB": 0.000608,
    "A100-80GB": 0.000747,
}
# Speed relative to an L4 for these YOLO passes (rough).
# DE: Geschwindigkeit relativ zu einer L4 für diese YOLO-Läufe (grob).
GPU_SPEED: dict[str, float] = {
    "T4": 0.5,
    "L4": 1.0,
    "A10": 1.3,
    "A10G": 1.3,
    "L40S": 2.5,
    "A100-40GB": 3.0,
    "A100-80GB": 3.0,
}
# Assumed frames per second on an L4: yolo11x-pose at 1920 + far-half crop; yolo11x at 1920.
# DE: Angenommene Bilder/s auf einer L4.
ASSUMED_FPS_L4 = {"person": 12.0, "ball": 20.0}
# Container start + model load per pass, and an assumed upload speed (40 Mbit/s).
# DE: Containerstart + Modell laden je Lauf und angenommene Upload-Geschwindigkeit.
STARTUP_S = 90.0
UPLOAD_BYTES_PER_S = 5e6
# CPU and memory of the container are billed on top of the GPU (a few percent).
# DE: CPU und Speicher des Containers kommen zur GPU hinzu (wenige Prozent).
OVERHEAD = 1.1


@dataclass(frozen=True)
class CloudEstimate:
    gpu: str
    frames: int
    passes: list[str]
    fps: dict[str, float]
    measured: bool  # True when every fps comes from an earlier run
    gpu_minutes: float
    upload_minutes: float
    total_minutes: float
    cost_usd: float

    def to_dict(self) -> dict:
        return asdict(self)


def _measured(path: Path) -> dict[str, float]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return {str(k): float(v) for k, v in data.items() if isinstance(v, int | float) and v > 0}


def record_fps(path: Path, kind: str, gpu: str, fps: float) -> None:
    """Remember the speed of a finished pass (mean with the last value).

    DE: Geschwindigkeit eines fertigen Laufs merken (Mittel mit dem letzten Wert).
    """
    if fps <= 0:
        return
    data = _measured(path)
    key = f"{kind}:{gpu}"
    data[key] = round((data[key] + fps) / 2 if key in data else fps, 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def estimate(
    *,
    frames: int,
    video_bytes: int,
    gpu: str,
    ball: bool,
    stride: int = 1,
    measured_path: Path | None = None,
) -> CloudEstimate:
    """Estimate one cloud processing run (person pass, plus the ball pass when on).

    DE: Einen Cloud-Lauf schätzen (Personen-Durchlauf, plus Ball, wenn aktiv).
    """
    measured = _measured(measured_path) if measured_path else {}
    passes = ["person", "ball"] if ball else ["person"]
    speed = GPU_SPEED.get(gpu, 1.0)
    fps: dict[str, float] = {}
    gpu_s = 0.0
    all_measured = True
    for kind in passes:
        value = measured.get(f"{kind}:{gpu}")
        if value is None:
            all_measured = False
            value = ASSUMED_FPS_L4[kind] * speed
        fps[kind] = value
        kind_frames = -(-frames // stride) if kind == "person" else frames
        gpu_s += STARTUP_S + kind_frames / value
    upload_s = video_bytes / UPLOAD_BYTES_PER_S
    price = GPU_PRICE_USD_PER_S.get(gpu, GPU_PRICE_USD_PER_S["L4"])
    return CloudEstimate(
        gpu=gpu,
        frames=frames,
        passes=passes,
        fps={k: round(v, 1) for k, v in fps.items()},
        measured=all_measured,
        gpu_minutes=round(gpu_s / 60, 1),
        upload_minutes=round(upload_s / 60, 1),
        total_minutes=round((gpu_s + upload_s) / 60, 1),
        cost_usd=round(gpu_s * price * OVERHEAD, 2),
    )
