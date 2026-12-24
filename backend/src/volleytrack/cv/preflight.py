"""Quick look at a video before the long run: light, and does the camera stand still?

A few key frames spread over the video are enough to hear about a problem within seconds;
the full camera check (``camera_motion``) still runs during the processing.
DE: Schneller Blick auf ein Video vor dem langen Lauf: Licht, und steht die Kamera still?
Wenige Schlüsselbilder genügen; die volle Kameraprüfung läuft weiterhin in der Verarbeitung.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.camera_motion import (
    MIN_REFERENCE_FEATURES,
    MOVED_PX,
    _court_interior_mask,
    _orb_features,
    shift_between,
)
from volleytrack.cv.decode import open_video
from volleytrack.cv.geometry import Court

SAMPLES = 24
_SMALL = (320, 180)

# Mean brightness (0–255) of the court. Five halls recorded normally had 102–179. Pictures
# darkened by computer lost about one player in five at 45 (YOLO11s-pose, 10 pictures).
# DE: Mittlere Helligkeit (0–255) des Feldes. Fünf normal gefilmte Hallen hatten 102–179; am
# Rechner abgedunkelte Bilder verloren bei 45 etwa jeden fünften Spieler.
DARK_LUMA = 50.0
# A single dark or shifted picture may be a person in front of the lens.
# DE: Ein einzelnes dunkles oder verschobenes Bild kann eine Person vor der Linse sein.
MIN_IN_A_ROW = 2


@dataclass(frozen=True)
class Sample:
    frame_idx: int
    t_s: float
    size: tuple[int, int]  # width, height
    small: np.ndarray  # grey, enough for the light (DE: Graubild, genügt fürs Licht)
    features: tuple


@dataclass(frozen=True)
class View:
    """What the calibration frame shows outside the court (DE: Ansicht der Kalibrierung)."""

    features: tuple
    court_mask: np.ndarray  # 255 inside the court

    @property
    def usable(self) -> bool:
        """Enough background to recognise the view (DE: genug Hintergrund zum Erkennen)."""
        keypoints, descriptors = self.features
        return descriptors is not None and len(keypoints) >= MIN_REFERENCE_FEATURES


@dataclass(frozen=True)
class Finding:
    """Share of the samples with a problem and the time of the first one.

    DE: Anteil der Stichproben mit dem Problem und Zeitpunkt der ersten.
    """

    share: float
    at_s: float


def _frame_at(container, t_s: float, *, exact: bool = False):
    stream = container.streams.video[0]
    container.seek(int(t_s * 1_000_000))
    frame = None
    for frame in container.decode(stream):
        # Half a frame of tolerance (DE: halbes Bild Toleranz).
        if not exact or frame.time >= t_s - 0.5 / float(stream.average_rate or 25):
            break
    return frame


def take_samples(proxy: Path, *, fps: float, count: int = SAMPLES) -> list[Sample]:
    """Key frames spread evenly over the video: seeking to them needs no long decoding.

    DE: Gleichmäßig verteilte Schlüsselbilder: sie brauchen kein langes Decodieren.
    """
    samples: dict[int, Sample] = {}
    with open_video(proxy) as container:
        duration_s = (container.duration or 0) / 1_000_000
        for i in range(count):
            frame = _frame_at(container, (i + 0.5) / count * duration_s)
            if frame is None:
                continue
            frame_idx = round(frame.time * fps)
            if frame_idx not in samples:
                image = frame.to_ndarray(format="gray")
                samples[frame_idx] = Sample(
                    frame_idx,
                    frame.time,
                    (frame.width, frame.height),
                    cv2.resize(image, _SMALL, interpolation=cv2.INTER_AREA),
                    _orb_features(image),
                )
    return [samples[idx] for idx in sorted(samples)]


def calibrated_view(proxy: Path, *, fps: float, frame_idx: int, court: Court) -> View | None:
    """The view a calibration was made on; ``None`` when the frame cannot be read.

    DE: Die Ansicht, auf der kalibriert wurde; ``None``, wenn das Bild nicht lesbar ist.
    """
    with open_video(proxy) as container:
        frame = _frame_at(container, frame_idx / fps, exact=True)
    if frame is None:
        return None
    image = frame.to_ndarray(format="gray")
    outside = _court_interior_mask(court, image.shape)
    return View(_orb_features(image, outside), cv2.bitwise_not(outside))


def _runs(flags: list[bool]) -> list[bool]:
    """Keep only flags with enough neighbours (DE: nur Treffer mit genug Nachbarn behalten)."""
    kept = [False] * len(flags)
    start = 0
    for i in range(len(flags) + 1):
        if i == len(flags) or not flags[i]:
            if i - start >= MIN_IN_A_ROW:
                kept[start:i] = [True] * (i - start)
            start = i + 1
    return kept


def _finding(samples: list[Sample], flags: list[bool]) -> Finding | None:
    hits = [sample for sample, flag in zip(samples, flags, strict=True) if flag]
    return Finding(len(hits) / len(samples), hits[0].t_s) if hits else None


def _same_view(view: View, sample: Sample) -> bool:
    keypoints, descriptors = sample.features
    height, width = view.court_mask.shape
    if sample.size != (width, height):
        # Another resolution of the same camera (DE: andere Auflösung derselben Kamera).
        scale_x, scale_y = width / sample.size[0], height / sample.size[1]
        keypoints = [cv2.KeyPoint(p.pt[0] * scale_x, p.pt[1] * scale_y, p.size) for p in keypoints]
    shift = shift_between(view.features, (keypoints, descriptors))
    return shift is not None and shift <= MOVED_PX


def matching(view: View, samples: list[Sample]) -> list[bool]:
    """Per sample: does it show the calibrated view? (DE: zeigt sie die Ansicht?)"""
    return [_same_view(view, sample) for sample in samples]


def moved(samples: list[Sample], same_view: list[bool]) -> Finding | None:
    """Where the camera does not stand as it was calibrated.

    DE: Wo die Kamera nicht so steht, wie sie kalibriert wurde.
    """
    return _finding(samples, _runs([not same for same in same_view]))


def dark(samples: list[Sample], view: View) -> Finding | None:
    """Where the court is too dark to find the players well.

    DE: Wo das Feld zu dunkel ist, um die Spieler gut zu finden.
    """
    # A court outside the picture has no pixels: then the whole picture counts.
    # DE: Liegt das Feld außerhalb des Bildes, zählt das ganze Bild.
    mask = cv2.resize(view.court_mask, _SMALL, interpolation=cv2.INTER_NEAREST)
    area = mask if mask.any() else None
    flags = [cv2.mean(sample.small, area)[0] < DARK_LUMA for sample in samples]
    return _finding(samples, _runs(flags))
