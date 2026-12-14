# M2 — Geometry, post-processing and stats (CLI): plan

Milestone M2 adds the geometry layer (calibration), camera-motion check, post-processing, rallies and
stats — all pure `cv/` modules, exercised from the CLI. Branch: `feat/m2-geometry-stats` (from `main`,
which now includes M0 + M1).

## Part M2a — geometry and camera motion (this session)

1. **`cv/geometry.py`** — court model (9×18 m, x∈[0,9], y∈[0,18], net at y=9), named point catalog
   (10 points: 4 corners, 4 attack-line × sideline, 2 centre-line × sideline), homography estimation
   (RANSAC ransacReprojThreshold=3.0 for ≥5 points, plain DLT for 4), point projection, mean
   reprojection error (px), projected court lines image, visible polygon (image rect shrunk 2% →
   court metres via H⁻¹, clipped to the extended court −4…13 × −8…26). SPEC §5.2.
   - Files: `cv/geometry.py`, `tests/unit/test_geometry.py`.
2. **`cv/camera_motion.py`** — sample one frame every 2 s, ORB feature match to the calibration frame
   (masking the court interior when no detections exist), similarity transform, `shift_px` = median
   keypoint displacement, segments where `shift_px > 6` for ≥2 consecutive samples. SPEC §5.3.
   - Files: `cv/camera_motion.py`, `tests/unit/test_camera_motion.py`.

## Part M2b — post-processing, rallies, stats, CLI (next session)

3. Track filtering + referee hiding + jersey colour sampling + team assignment (SPEC §5.6).
4. `cv/postprocess.py` (edits, interpolation, Savitzky–Golay, speed cap, visibility; SPEC §5.7).
5. `cv/rallies.py` (SPEC §5.8) and `cv/stats.py` (SPEC §5.9 incl. heatmap arrays, zones, serve formation).
6. CLI: `vt calibrate --points points.json`, `vt postprocess`, `vt stats`.
7. Tests with synthetic tracks (homography < 0.5 px, distance < 2 %, zones, rallies, team assignment,
   edits).

## Risks / notes

- `cv/` stays pure (no DB/API imports). `cv2`/`numpy`/`scipy` are already core deps.
- Homography direction: `estimate_homography` returns image→court (used by §5.6 foot-point projection);
  inverse (court→image) is used for reprojection error and visible polygon.
- ORB needs texture; camera-motion tests use synthetic translated/static images rather than committed
  real videos.

## Verification for M2a

```
cd backend && uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest -q
```
