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

## Part M2b

Same branch (`feat/m2-geometry-stats`). Three commits: post-processing+teams, rallies+stats, CLI+tests.

### What was done

1. **`cv/postprocess.py`** — `filter_tracks` (≥70 % foot points in play area, ≥1 s, referee hiding),
   `apply_edits` (merge/split/delete/restore), `compute_positions` (foot-point projection, gap
   interpolation ≤0.5 s, Savitzky–Golay 0.5 s window, speed, visibility), `write_positions`
   (positions.parquet). **`cv/teams.py`** — `hex_to_lab`/`bgr_to_lab`, `delta_e_2000`, `assign_teams`,
   `sample_jersey_colors`.
2. **`cv/rallies.py`** — `activity_signal` (median visible-player speed, 1 s smoothed), `detect_rallies`
   (hysteresis, min 3 s, gap merge). **`cv/stats.py`** — `player_stats` (visible time, distance,
   distance/min, avg/max speed, sprints, zones), `heatmap` (0.25 m cells, σ 0.5 m, normalised),
   `render_heatmap`, `serve_formation`, `compute_stats`.
3. **`cv/cli.py`** — `vt calibrate`, `vt postprocess`, `vt stats` + an end-to-end CLI test.

### Assumptions / deviations

- **Zone convention**: right/left as seen by the team facing the net → the x axis is mirrored for the
  far side; front = within 3 m of the net; points behind the end line fall into the nearest back-row zone.
- **"Valid"** sample = visible AND speed ≤ 9 m/s (used for distance/speed/sprints/zones).
- **Not implemented** (documented, future refinements): serve detection (moving the rally start back to
  the serve), the k-means + libero + side-consistency fallback in team assignment, and person-box
  masking in camera-motion. `assign_teams` covers the primary colour-comparison path.
- `positions.parquet` `t_s = frame_idx / fps` (constant-fps proxy).

### Known issues

- `sample_jersey_colors` is implemented but only exercised via the colour-comparison tests (no real
  jersey footage in the synthetic suite).
- `serving_team` is always `None` (serve detection deferred).

### How to check this part

```bash
cd backend && uv sync
uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 49 passed
uv run vt --help          # lists calibrate / postprocess / stats
# end-to-end on synthetic data (see tests/unit/test_cli.py::test_full_chain_produces_stats)
```
