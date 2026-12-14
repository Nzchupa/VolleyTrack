"""Camera-motion check (SPEC §5.3).

Samples one frame every 2 s, matches ORB features to the calibration frame (masking
the court interior when no detections exist), estimates a similarity transform and
stores segments where the median keypoint displacement exceeds a threshold for at
least two consecutive samples.
DE: Kamerabewegungs-Prüfung (SPEC §5.3).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.geometry import project_points

_ORB_FEATURES = 2000


@dataclass
class CameraMotionSegment:
    frame_start: int
    frame_end: int
    shift_px: float


def _orb_features(image: np.ndarray, mask: np.ndarray | None = None):
    orb = cv2.ORB_create(nfeatures=_ORB_FEATURES)
    return orb.detectAndCompute(image, mask)


def _shift_px_from_ref(ref_keypoints, ref_descriptors, sample_image: np.ndarray) -> float:
    """Median keypoint displacement between the reference features and a sample image."""
    if ref_descriptors is None:
        return 0.0
    keypoints, descriptors = _orb_features(sample_image, None)
    if descriptors is None or len(keypoints) < 4:
        return 0.0

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    matches = matcher.knnMatch(ref_descriptors, descriptors, k=2)
    good = [m for m, n in matches if m.distance < 0.75 * n.distance]
    if len(good) < 4:
        return 0.0

    src = np.float32([ref_keypoints[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([keypoints[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    transform, inliers = cv2.estimateAffinePartial2D(src, dst)
    if transform is None:
        return 0.0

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
) -> float:
    """Median keypoint displacement (px) between two frames, via ORB + similarity transform."""
    keypoints, descriptors = _orb_features(reference_image, mask)
    return _shift_px_from_ref(keypoints, descriptors, sample_image)


def _court_interior_mask(homography: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """Binary mask hiding the court interior (255 = keep, 0 = ignore) so ORB uses the
    background outside the court.
    DE: Binärmaske, die das Spielfeldinnere ausblendet, damit ORB den Hintergrund nutzt.
    """
    mask = np.full(shape[:2], 255, dtype=np.uint8)
    corners = project_points(
        np.linalg.inv(homography), [(0.0, 0.0), (9.0, 0.0), (9.0, 18.0), (0.0, 18.0)]
    )
    cv2.fillConvexPoly(mask, corners.astype(np.int32), 0)
    return mask


def detect_camera_motion(
    video_path: Path,
    *,
    fps: float,
    calibration_frame_idx: int,
    homography: np.ndarray,
    sample_interval_s: float = 2.0,
    threshold_px: float = 6.0,
    min_consecutive: int = 2,
) -> list[CameraMotionSegment]:
    """Detect camera-motion segments by matching samples to the calibration frame."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"could not open video {video_path}")

    def grab(frame_idx: int) -> np.ndarray | None:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ok, frame = cap.read()
        if not ok:
            return None
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    try:
        reference = grab(calibration_frame_idx)
        if reference is None:
            return []
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        mask = _court_interior_mask(homography, reference.shape)
        ref_keypoints, ref_descriptors = _orb_features(reference, mask)

        sample_stride = max(1, round(fps * sample_interval_s))
        segments: list[CameraMotionSegment] = []
        run_start = None
        run_count = 0
        run_peak = 0.0

        for frame_idx in range(calibration_frame_idx + sample_stride, total_frames, sample_stride):
            sample = grab(frame_idx)
            if sample is None:
                break
            shift = _shift_px_from_ref(ref_keypoints, ref_descriptors, sample)
            if shift > threshold_px:
                if run_count == 0:
                    run_start = frame_idx
                run_count += 1
                run_peak = max(run_peak, shift)
            else:
                if run_start is not None and run_count >= min_consecutive:
                    segments.append(CameraMotionSegment(run_start, frame_idx, run_peak))
                run_start = None
                run_count = 0
                run_peak = 0.0

        if run_start is not None and run_count >= min_consecutive:
            segments.append(CameraMotionSegment(run_start, total_frames, run_peak))

        return segments
    finally:
        cap.release()
