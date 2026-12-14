# M1 — CV core (CLI, no DB): log

## Part M1a

Branch: `feat/m1-cv-core` (stacked on `feat/m0-project-setup` — M0's PR #3 was still open when M1
started). Three commits: plan, ingest, detection.

### What was done

1. **`cv/ingest.py`** — pure ffmpeg/ffprobe wrappers: `ffprobe` → `VideoMetadata` (duration, avg fps,
   width/height, codec, rotation), `transcode_proxy` (H.264, constant fps ≤ 30, width ≤ 1920, aspect
   kept, audio dropped, `+faststart`), `extract_thumb` (10 % into the video), `extract_frame` (by proxy
   frame index).
2. **`cv/detect.py`** — `Detector` protocol + `Detections`; `FakeDetector` (deterministic, tests);
   `UltralyticsDetector` (lazy import, person class only); presets `fast`/`balanced`/`accurate`
   (YOLO11 nano/small/medium); `detect_video` reads frames with PyAV in a background thread, batches
   them (default 8), writes chunked Parquet (`detections/part-XXXXX.parquet`) + `checkpoint.json`, and
   resumes from the last complete chunk.

### Assumptions

- Detection family = **YOLO11** (`yolo11n/s/m`), matching `scripts/check-gpu.py`; model names were
  verified against the installed ultralytics (8.4.239).
- `frame_idx` = presentation-order index over the CFR proxy; `t_s` comes from frame PTS
  (CLAUDE.md §5.10), falling back to `idx / fps` only when PTS is missing.
- `numpy`/`pyarrow`/`av` are **core deps** (not the `gpu` extra) so CI can run the CV tests with a plain
  `uv sync`; `torch`/`ultralytics` stay in the `gpu` extra and are imported lazily.
- Resume re-decodes from frame 0 and skips to `start_frame` (correctness first; a seek optimization can
  come later).

### Known issues

- On resume the whole video is re-decoded (frames before the checkpoint are skipped, not seeked).
- `total_frames` in the summary is a best-effort estimate (`stream.frames` or duration × fps).

### How to check this part

```bash
cd backend && uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest -q                              # 21 passed (no GPU/network)
uv run python -c "import volleytrack.cv.detect"   # imports without the gpu extra
```
