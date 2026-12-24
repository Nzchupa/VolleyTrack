"""Camera-motion check (SPEC §5.3).

Samples one frame every 2 s, matches ORB features to the calibration frame (masking
the court interior when no detections exist), estimates a similarity transform and
stores segments where the median keypoint displacement exceeds a threshold for at
least two consecutive samples.
DE: Kamerabewegungs-Prüfung (SPEC §5.3).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.geometry import Court, CourtMap

_ORB_FEATURES = 2000
# Raise when the check changes, so stored results are computed again.
# DE: Erhöhen, wenn sich die Prüfung ändert, damit gespeicherte Ergebnisse neu entstehen.
CAMERA_MOTION_VERSION = 2

# Fewer features than this outside the court (blank wall, dark hall) cannot tell anything.
# DE: Weniger Merkmale außerhalb des Feldes (leere Wand, dunkle Halle) sagen nichts aus.
MIN_REFERENCE_FEATURES = 20


@dataclass
class CameraMotionSegment:
    frame_start: int
    frame_end: int
    shift_px: float


def _orb_features(image: np.ndarray, mask: np.ndarray | None = None):
    orb = cv2.ORB_create(nfeatures=_ORB_FEATURES)
    return orb.detectAndCompute(image, mask)


def _shift_px_from_ref(ref_keypoints, ref_descriptors, sample_image: np.ndarray) -> float | None:
    """Median keypoint displacement between the reference features and a sample image.

    ``None`` when the pictures cannot be matched: the camera shows something else.
    DE: Mediane Verschiebung; ``None``, wenn die Bilder nicht zusammenpassen.
    """
    return shift_between((ref_keypoints, ref_descriptors), _orb_features(sample_image, None))


def shift_between(reference: tuple, sample: tuple) -> float | None:
    """The same for features (keypoints, descriptors) that were found before.

    DE: Dasselbe für bereits gefundene Merkmale (Keypoints, Deskriptoren).
    """
    ref_keypoints, ref_descriptors = reference
    keypoints, descriptors = sample
    if descriptors is None or len(keypoints) < 4:
        return None

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    matches = matcher.knnMatch(ref_descriptors, descriptors, k=2)
    good = [p[0] for p in matches if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(good) < 4:
        return None

    src = np.float32([ref_keypoints[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([keypoints[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    transform, inliers = cv2.estimateAffinePartial2D(src, dst)
    if transform is None:
        return None

    # Median raw displacement of the RANSAC inliers (matches consistent with the
    # dominant motion), not the residual after the transform.
    if inliers is not None:
        keep = inliers.ravel().astype(bool)
    else:
        keep = np.ones(len(src), dtype=bool)
    displacement = np.linalg.norm(dst[keep].reshape(-1, 2) - src[keep].reshape(-1, 2), axis=1)
    return float(np.median(displacement))


def compute_shift_px(
    reference_image: np.ndarray, sample_image: np.ndarray, mask: np.ndarray | None = None
) -> float | None:
    """Median keypoint displacement (px) between two frames, via ORB + similarity transform."""
    keypoints, descriptors = _orb_features(reference_image, mask)
    if descriptors is None or len(keypoints) < MIN_REFERENCE_FEATURES:
        return 0.0
    return _shift_px_from_ref(keypoints, descriptors, sample_image)


def _court_interior_mask(homography: Court, shape: tuple[int, int]) -> np.ndarray:
    """Binary mask hiding the court interior (255 = keep, 0 = ignore) so ORB uses the
    background outside the court.
    DE: Binärmaske, die das Spielfeldinnere ausblendet, damit ORB den Hintergrund nutzt.
    """
    mask = np.full(shape[:2], 255, dtype=np.uint8)
    corners = CourtMap.of(homography).to_image([(0.0, 0.0), (9.0, 0.0), (9.0, 18.0), (0.0, 18.0)])
    cv2.fillConvexPoly(mask, corners.astype(np.int32), 0)
    return mask


# Shift from which the camera counts as moved (SPEC §5.3).
# DE: Verschiebung, ab der die Kamera als bewegt gilt.
MOVED_PX = 6.0


def detect_camera_motion(
    video_path: Path,
    *,
    fps: float,
    calibration_frame_idx: int,
    homography: Court,
    sample_interval_s: float = 2.0,
    threshold_px: float = MOVED_PX,
    min_consecutive: int = 2,
    progress_callback: Callable[[int, int], None] | None = None,
) -> list[CameraMotionSegment]:
    """Detect camera-motion segments by matching samples to the calibration frame.

    The whole video is checked, also before the calibration frame. A sample that cannot be
    matched at all (camera turned away or covered) counts as moved.
    DE: Geprüft wird das ganze Video, auch vor dem Kalibrier-Frame. Ein Sample ohne
    Übereinstimmung (Kamera weggedreht oder verdeckt) gilt als bewegt.

    Apart from one jump to the calibration frame, reads the video once, front to back
    (``grab`` skips decoding to an image); seeking per sample is ~100× slower on long-GOP
    H.264. ``progress_callback(frame_idx, total)``
    is called per sample and may raise to stop early.
    DE: Kamerabewegung durch Abgleich mit dem Kalibrier-Frame; Video wird einmal
    sequenziell gelesen (Suchen ist bei H.264 ~100× langsamer).
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"could not open video {video_path}")

    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.set(cv2.CAP_PROP_POS_FRAMES, calibration_frame_idx)
        ok, frame = cap.read()
        if not ok:
            return []
        reference = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        mask = _court_interior_mask(homography, reference.shape)
        ref_keypoints, ref_descriptors = _orb_features(reference, mask)
        if ref_descriptors is None or len(ref_keypoints) < MIN_REFERENCE_FEATURES:
            return []
    finally:
        cap.release()

    sample_stride = max(1, round(fps * sample_interval_s))
    segments: list[CameraMotionSegment] = []
    run_start = 0
    run_count = 0
    run_peak = 0.0
    # A fresh reader: seeking back is not frame-exact in every file.
    # DE: Neuer Leser: Zurückspringen ist nicht in jeder Datei framegenau.
    cap = cv2.VideoCapture(str(video_path))
    try:
        frame_idx = 0
        while cap.grab():
            if (frame_idx - calibration_frame_idx) % sample_stride == 0:
                ok, frame = cap.retrieve()
                if not ok:
                    break
                sample = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                shift = _shift_px_from_ref(ref_keypoints, ref_descriptors, sample)
                if shift is None:
                    shift = float(sample.shape[1])  # not the same view at all
                if shift > threshold_px:
                    if run_count == 0:
                        run_start = frame_idx
                    run_count += 1
                    run_peak = max(run_peak, shift)
                else:
                    if run_count >= min_consecutive:
                        segments.append(CameraMotionSegment(run_start, frame_idx, run_peak))
                    run_count = 0
                    run_peak = 0.0
                if progress_callback is not None:
                    progress_callback(frame_idx, total_frames)
            frame_idx += 1

        if run_count >= min_consecutive:
            segments.append(CameraMotionSegment(run_start, max(total_frames, frame_idx), run_peak))
        return segments
    finally:
        cap.release()
