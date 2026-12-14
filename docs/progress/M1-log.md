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

## Part M1b

Same branch (`feat/m1-cv-core`). Three commits: ByteTrack+render, CLI, tests.

### What was done

1. **`cv/track.py`** — `track_video` runs supervision ByteTrack over `detections/part-*.parquet` and
   writes `tracks_raw.parquet` (SPEC §5.5). **`cv/render.py`** — `debug_render` draws boxes + track IDs
   over a video (dev-only).
2. **`cv/cli.py`** — Typer `vt` command: `vt ingest`, `vt detect --preset`, `vt track --frame-rate`,
   `vt debug-render`; registered as a console script in `pyproject.toml`.
3. **Tests** — `test_track.py` (FakeDetector → ByteTrack stable-ID + debug-render smoke), `test_cli.py`
   (Typer CliRunner), VFR ingest test in `test_ingest.py`.

### Assumptions / deviations

- **supervision pinned to `>=0.24,<0.25`.** supervision ≥ 0.25 removed ByteTrack entirely; 0.24.x is the
  last release that ships it, so this keeps the documented "supervision ByteTrack" stack. Verified
  0.24.0's ByteTrack works with the current numpy/opencv.
- `frame_rate` passed to ByteTrack is `proxy fps / stride` (SPEC §5.5). A processed frame with zero
  detections is absent from the parquet and is not fed as an empty frame — a minor accuracy limitation
  for heavily occluded clips.
- `debug-render` writes via OpenCV `VideoWriter` (tries `avc1` then `mp4v`).

### Known issues

- ultralytics 8.4 prints `'half' is deprecated, use 'quantize'` (harmless; fp16 still applied).
- `detect_video` timer includes first-batch CUDA warmup, so short clips under-report steady-state fps.

### Measured fps per preset (synthetic 640×360 video, 0 persons, cold start)

| Preset | Model | imgsz | stride | frames | fps |
|---|---|---|---|---|---|
| fast | yolo11n | 960 | 2 | 188 | 13.4 |
| balanced | yolo11s | 1280 | 1 | 375 | 19.8 |
| accurate | yolo11m | 1280 | 1 | 375 | 16.8 |

Real-video (SportsMOT + owner clip) numbers are part of the manual Accept check.

### How to check this part

```bash
cd backend && uv sync --extra gpu
uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 27 passed
uv run vt --help
uv run python ../scripts/create-sample-video.py                          # data/samples/sample.mp4
uv run vt ingest data/samples/sample.mp4 /tmp/proxy.mp4
uv run vt detect /tmp/proxy.mp4 /tmp/det --preset balanced
uv run vt track /tmp/det /tmp/tracks.parquet --frame-rate 25
uv run vt debug-render /tmp/proxy.mp4 /tmp/tracks.parquet /tmp/annotated.mp4
```
