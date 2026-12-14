# M2 — Geometry, post-processing and stats (CLI): report

Branch: `feat/m2-geometry-stats` (7 commits, from `main`). All M2 checkboxes ticked.

## What was done

**M2a — geometry and camera motion**
- `cv/geometry.py` — court model + point catalog, homography (RANSAC/DLT), reprojection error,
  visible polygon, projected court lines.
- `cv/camera_motion.py` — ORB feature matching, median keypoint displacement, motion segments.

**M2b — post-processing, rallies, stats, CLI**
- `cv/postprocess.py` — filtering + referee hiding, edit application (merge/split/delete/restore),
  positions pipeline (project → interpolate → Savitzky–Golay → speed → visibility).
- `cv/teams.py` — jersey colour sampling, ΔE2000, team assignment.
- `cv/rallies.py` — activity signal + hysteresis rally detection.
- `cv/stats.py` — per-player stats (visible time, distance, speeds, sprints, zones), heatmap,
  serve formation.
- `cv/cli.py` — `vt calibrate`, `vt postprocess`, `vt stats`.

## Deviations

None (no stack/dependency changes). Notable but non-blocking **deferred refinements** (documented in
`M2-log.md`): serve detection for rally starts, the k-means/libero/side-consistency team-assignment
fallback, and person-box masking in camera motion.

## Known issues

- `serving_team` is always `None` (serve detection deferred).
- `sample_jersey_colors` is not exercised against real jersey footage in the synthetic test suite.

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m2-geometry-stats
cd backend && uv sync --extra gpu
uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 49 passed

# end-to-end (synthetic; FakeDetector so no GPU needed for the chain itself)
uv run pytest -q tests/unit/test_cli.py::test_full_chain_produces_stats -v
# or manually:
uv run vt --help
```

The full `vt calibrate → postprocess → stats` chain was smoke-tested and produces `positions.parquet`
(50 rows) and a heatmap PNG (~17 KB) for a synthetic single-track clip; `stats.json` contains per-player
numbers (distance, speeds, zones, sprints). Real-clip "plausible stats" is the owner's manual Accept run.

## Accept criteria

| Criterion | Status |
|---|---|
| full CLI chain produces stats.json | ✅ (end-to-end CLI test on synthetic data) |
| a few numbers in the report | ✅ (`stats.json` has visible_s/distance/speeds/sprints/zones per player) |
| rendered heatmap PNG for one player | ✅ (`vt stats --heatmap-dir` renders one PNG per track) |
| (owner) plausible stats on the sample clip | ⏳ owner-provided clip |
