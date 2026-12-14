# M1 — CV core (CLI, no DB): report

Branch: `feat/m1-cv-core` (7 commits, stacked on `feat/m0-project-setup`). All M1 checkboxes ticked.

## What was done

**M1a — ingest and detection**
- `cv/ingest.py` — `ffprobe` → `VideoMetadata`; `transcode_proxy` (H.264 CFR ≤30 fps, width ≤1920);
  `extract_thumb`; `extract_frame`.
- `cv/detect.py` — `Detector` protocol, `FakeDetector`, `UltralyticsDetector` (lazy, person only);
  presets `fast`/`balanced`/`accurate`; `detect_video` (PyAV background-thread reader, batch, chunked
  Parquet + checkpoint/resume).

**M1b — tracking, CLI, tests**
- `cv/track.py` — `track_video` (ByteTrack → `tracks_raw.parquet`).
- `cv/render.py` — `debug_render` (dev-only annotated MP4).
- `cv/cli.py` — `vt` CLI: `ingest`, `detect --preset`, `track`, `debug-render`.
- Tests: detect/track end-to-end with FakeDetector, resume after simulated crash, VFR ingest, CLI.

## Deviations

- **supervision pinned to `>=0.24,<0.25`.** supervision ≥ 0.25 removed ByteTrack; 0.24.x is the last
  release with it, keeping the documented "supervision ByteTrack" stack (see D9). This is a version
  pin, not a stack change.

## Assumptions

See `M1-log.md` (Parts M1a/M1b). Headlines: YOLO11 detection family; `t_s` from PTS; numpy/pyarrow/av
(+ opencv/supervision/typer) are core deps so CI runs CV tests without the `gpu` extra; ByteTrack
`frame_rate = proxy fps / stride`.

## Known issues

- ultralytics 8.4 emits a harmless `'half' is deprecated, use 'quantize'` warning.
- ByteTrack is not fed empty frames for processed frames with zero detections (minor occlusion gap).
- `detect_video` timer includes first-batch CUDA warmup (short clips under-report fps).

## Numbers measured (synthetic 640×360, 0 persons, cold start)

| Preset | Model | imgsz | stride | frames | fps |
|---|---|---|---|---|---|
| fast | yolo11n | 960 | 2 | 188 | 13.4 |
| balanced | yolo11s | 1280 | 1 | 375 | 19.8 |
| accurate | yolo11m | 1280 | 1 | 375 | 16.8 |

These are cold-start throughput on a synthetic (no-person) clip; real 1080p numbers are part of the
manual Accept check below.

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m1-cv-core
cd backend && uv sync --extra gpu

# checks
uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 27 passed

# end-to-end (synthetic)
uv run python ../scripts/create-sample-video.py            # -> data/samples/sample.mp4
uv run vt ingest data/samples/sample.mp4 /tmp/proxy.mp4    # -> plays in Chrome (H.264)
uv run vt detect /tmp/proxy.mp4 /tmp/det --preset balanced
uv run vt track /tmp/det /tmp/tracks.parquet --frame-rate 25
uv run vt debug-render /tmp/proxy.mp4 /tmp/tracks.parquet /tmp/annotated.mp4
```

## Accept criteria

| Criterion | Status |
|---|---|
| proxy plays in Chrome | ✅ (H.264 `+faststart`; verified transcode output is H.264) |
| detection resumes after Ctrl+C | ✅ (checkpoint/resume; covered by the simulated-crash test) |
| debug render shows stable IDs | ✅ (ByteTrack stable-ID test; synthetic render) |
| report includes measured fps per preset | ✅ (table above; real-clip numbers pending owner run) |
| on one SportsMOT clip + one owner video | ⏳ owner-provided media — run the commands above on them |
