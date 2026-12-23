"""Open a video for decoding on the GPU's own video unit (NVDEC) when that works.

DE: Ein Video zum Decodieren auf der Videoeinheit der GPU (NVDEC) öffnen, wenn es geht.
"""

from __future__ import annotations

import logging
from itertools import islice
from pathlib import Path

import av
import numpy as np

logger = logging.getLogger("volleytrack.cv")

# Mean difference of 8-bit pixels; both decoders give the same picture up to rounding.
# DE: Mittlere Differenz der 8-Bit-Pixel; beide Decoder liefern bis auf Rundung dasselbe.
_MAX_MEAN_DIFF = 2.0


def open_video(src: Path) -> av.container.InputContainer:
    """Software decoding on all CPU cores."""
    container = av.open(str(src))
    container.streams.video[0].codec_context.thread_type = "AUTO"
    return container


def open_video_gpu(src: Path) -> av.container.InputContainer:
    """Decoding by NVDEC, a separate block of the card that leaves the compute units free.

    Raises when the driver, the FFmpeg build or the codec does not support it.
    DE: Decodieren per NVDEC, einem eigenen Block der Karte. Fehler, wenn nicht unterstützt.
    """
    from av.codec.hwaccel import HWAccel

    return av.open(str(src), hwaccel=HWAccel(device_type="cuda", allow_software_fallback=False))


def gpu_decoding_works(src: Path, frames: int = 5) -> bool:
    """Decode the first frames both ways and compare picture and time stamps.

    DE: Die ersten Frames auf beide Arten decodieren und Bild und Zeitstempel vergleichen.
    """
    try:
        with open_video(src) as cpu, open_video_gpu(src) as gpu:
            pairs = zip(cpu.decode(video=0), gpu.decode(video=0), strict=False)
            seen = 0
            for a, b in islice(pairs, frames):
                diff = np.abs(
                    a.to_ndarray(format="bgr24").astype(np.int16) - b.to_ndarray(format="bgr24")
                )
                if a.pts != b.pts or float(diff.mean()) > _MAX_MEAN_DIFF:
                    logger.warning("GPU decoding gives other frames; decoding on the CPU")
                    return False
                seen += 1
            return seen > 0
    except Exception as exc:  # noqa: BLE001 - any problem means: use the CPU
        logger.info("GPU decoding not available (%s); decoding on the CPU", exc)
        return False
