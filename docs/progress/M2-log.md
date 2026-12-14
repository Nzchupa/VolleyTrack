# M2 — Geometry, post-processing and stats (CLI): log

## Part M2a

Branch: `feat/m2-geometry-stats` (from `main`, which now includes M0 + M1). Three commits:
plan, geometry, camera motion.

### What was done

1. **`cv/geometry.py`** — court model (9×18 m, net at y=9), 10-point catalog (corners, attack-line ×
   sideline, centre-line × sideline; net posts excluded), `estimate_homography` (RANSAC threshold 3.0 px
   for ≥5 points, DLT for 4), `project_points`, `reprojection_error_px` (mean px), `visible_polygon`
   (image rect shrunk 2 % → court metres, clipped to extended court −4…13 × −8…26), `render_court_lines`.
2. **`cv/camera_motion.py`** — `compute_shift_px` (ORB + similarity transform + median keypoint
   displacement), `detect_camera_motion` (sample every 2 s, court-interior mask, segments where
   `shift_px > 6` for ≥2 consecutive samples).

### Assumptions

- Homography convention: `estimate_homography` returns **image → court** (pixels to metres), matching
  the §5.6 foot-point projection; `inv(H)` is court → image (used for reprojection error and rendering).
- `shift_px` = median **raw** keypoint displacement over RANSAC inliers (not the residual after the
  transform), per §5.3 "median keypoint displacement".
- Camera-motion masks the court interior before detections exist; person-box masking will be added once
  detections are wired in (M3).
- Segment `shift_px` stores the peak (max) sample shift in the run.

### Known issues

- ORB requires texture; featureless frames yield `shift_px = 0` (no motion reported).
- The static-video integration test uses a lossless H.264 (`-qp 0`) source so compression noise does
  not masquerade as motion.

### How to check this part

```bash
cd backend && uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest -q                              # 35 passed
```
