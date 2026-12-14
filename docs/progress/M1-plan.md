# M1 — CV core (CLI, no DB): plan

Milestone M1 builds the pure CV pipeline in `backend/src/volleytrack/cv/` — no FastAPI, no DB. It runs
from the CLI (`vt`) and is consumed later by the worker (M3). Branch: `feat/m1-cv-core` (stacked on
`feat/m0-project-setup`, since M0's PR #3 was still open when M1 started).

## Part M1a — ingest and detection (this session)

1. **`cv/ingest.py`** — ffprobe metadata (`duration_s`, `fps`, `width`, `height`, `codec`, `rotation`),
   proxy transcode (SPEC §5.1: H.264, CFR, width ≤ 1920, rotation applied, audio dropped, `+faststart`),
   thumb extraction (10 % into the video), frame extraction for calibration.
   - Files: `cv/ingest.py`, `tests/unit/test_ingest.py`.
2. **`cv/detect.py`** — `Detector` protocol (`detect(frames) -> list[Detections]`), `UltralyticsDetector`
   (lazy ultralytics import; person class only), `FakeDetector` (deterministic, for tests), presets table
   (fast/balanced/accurate per SPEC §5.4), batched PyAV reading thread, chunked Parquet
   (`detections/part-*.parquet`) + `checkpoint.json` resume.
   - Files: `cv/detect.py`, `tests/unit/test_detect.py`, `backend/pyproject.toml` (add numpy/pyarrow/av
     to core deps so `uv sync` in CI can run the tests).

## Part M1b — tracking, CLI, end-to-end tests (next session)

3. `cv/track.py` — supervision ByteTrack pass over `detections/part-*.parquet` → `tracks_raw.parquet`.
4. `vt` CLI (Typer): `vt ingest`, `vt detect --preset`, `vt track`, `vt debug-render` (dev-only).
5. Tests: synthetic video + FakeDetector end-to-end; resume after simulated crash; VFR input.

## Risks / notes

- `cv/` must stay pure (no `api`/`db`/`services`/`worker` imports) — CLAUDE.md §5.5.
- `UltralyticsDetector` imports `ultralytics`/`torch` lazily so `cv.detect` imports in CI (no `gpu` extra).
- Tests use `ffmpeg`'s built-in `testsrc` to generate a tiny source video (no network, no committed media).
- `t_s` comes from frame PTS (CLAUDE.md §5.10), not `frame_idx / nominal_fps`.

## Verification for M1a

```
cd backend && uv sync                 # core deps now include numpy/pyarrow/av
uv run ruff check . && uv run ruff format --check .
uv run pytest                          # no GPU/network
uv run python -c "import volleytrack.cv.detect"   # imports without the gpu extra
```
