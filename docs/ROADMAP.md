# VolleyTrack — Roadmap

Rules: work milestones in order. One branch + PR per milestone (CLAUDE.md §7–8).
Each milestone is split into **parts** (M0a, M0b, …). One Claude Code session does exactly one part,
then stops (CLAUDE.md §8). The PR is opened only after the last part of the milestone.
Tick `[x]` when a task meets its acceptance criteria and all checks pass.

---

## v1 — local, single user (owner's laptop)

### M0 — Project setup
#### Part M0a — backend
- [x] Repo skeleton exactly as CLAUDE.md §3; AGPL-3.0 `LICENSE`; README (what, how to run).
- [x] Backend uv project, FastAPI app factory, `/api/health`, config via pydantic-settings
      (`MODE`, `DATA_DIR`, `DATABASE_URL`, `HOST=127.0.0.1`, `PORT`), structured logging.
- [x] SQLAlchemy base, Alembic initialised, first migration with `users` + seed user `local`.
- [x] `get_current_user` dependency (returns `local` in `MODE=local`), `/api/me`.
- [x] `Storage` protocol + `LocalStorage`.
- [x] PyTorch with CUDA wheels via uv index (cu12x); `scripts/check-gpu.py` prints device + runs a
      tiny YOLO inference.
#### Part M0b — frontend, scripts, CI
- [x] Frontend Vite + React + TS + Tailwind + shadcn/ui; tokens.css from DESIGN.md; dark/light toggle
      (persisted); react-i18next with `uk.json`; app shell with navigation (desktop sidebar, mobile
      bottom bar); empty pages for all screens; `/api` proxy.
- [x] `scripts/dev.sh` runs api + worker stub + frontend; `scripts/create-sample-video.py`.
- [x] GitHub Actions CI: ruff, pytest, pnpm lint/typecheck/test/build.
**Accept:** `./scripts/dev.sh` → app opens at 127.0.0.1:5173 in Ukrainian, theme toggles, `/api/me`
returns `local`; `check-gpu.py` shows the RTX 4050; CI green.

### M1 — CV core (CLI, no DB)
#### Part M1a — ingest and detection
- [x] `cv/ingest.py`: ffprobe metadata, proxy transcode (SPEC §5.1), thumb, frame extraction.
- [x] `cv/detect.py`: `Detector` protocol, `UltralyticsDetector`, `FakeDetector` (for tests);
      presets table (SPEC §5.4); batched reading thread; chunked Parquet + checkpoint/resume.
#### Part M1b — tracking, CLI, end-to-end tests
- [x] `cv/track.py`: ByteTrack pass from detection parts → `tracks_raw.parquet`.
- [x] `vt` CLI (Typer): `vt ingest`, `vt detect --preset`, `vt track`, `vt debug-render`
      (dev-only annotated MP4 to eyeball tracking; not a product feature).
- [x] Tests: synthetic video + FakeDetector end-to-end; resume after simulated crash; VFR input.
**Accept:** on one SportsMOT volleyball clip and one owner video: proxy plays in Chrome, detection
resumes after Ctrl+C, debug render shows stable IDs; report includes measured fps per preset.

### M2 — Geometry, post-processing and stats (CLI)
#### Part M2a — geometry and camera motion
- [x] `cv/geometry.py`: court model + point catalog, homography (DLT/RANSAC), reprojection error,
      projected court lines image, visible polygon (SPEC §5.2).
- [x] `cv/camera_motion.py` (SPEC §5.3).
#### Part M2b — post-processing, rallies, stats, CLI
- [x] Filtering + referee hiding + jersey colour sampling + team assignment (SPEC §5.6).
- [x] `cv/postprocess.py`: edits application (pure function), interpolation, Savitzky–Golay, speed cap,
      visibility (SPEC §5.7).
- [x] `cv/rallies.py` (SPEC §5.8). `cv/stats.py` all definitions of SPEC §5.9 incl. heatmap arrays,
      zones, serve formation.
- [x] CLI: `vt calibrate --points points.json`, `vt postprocess`, `vt stats` → `stats.json`.
- [x] Tests with synthetic tracks: known homography recovered (< 0.5 px), distance within 2 %,
      zones correct for scripted paths, rally detection on scripted activity, team assignment with
      known colours, edits (merge/split/delete) correctness.
**Accept:** full CLI chain on the sample clip produces plausible stats.json (report shows a few
numbers and a rendered heatmap PNG for one player).

### M3 — Backend API, DB and worker
#### Part M3a — models, CRUD, upload, streaming
- [x] All models + migrations (SPEC §4.1); owner-scoped repositories; services layer.
- [x] Teams/players, events, videos CRUD (SPEC §6) with tests incl. "other owner → 404".
- [x] Streaming multipart upload to Storage; creates video + `proxy` job.
- [x] `/videos/{id}/stream` with HTTP Range; `/frame`, `/thumb`.
#### Part M3b — calibration endpoints and worker
- [x] Calibration endpoints incl. `preview` and `copy-from`.
- [x] Worker: job loop, atomic claim, `LocalGPUProcessor` calling `cv/`, chained jobs, cancel, retry,
      stuck-job recovery, progress; `/ws/jobs`.
#### Part M3c — overlay/tracks/edits/stats endpoints, Excel export
- [x] Overlay + positions windowed endpoints; tracks list + thumbs; track edits + undo; rallies CRUD;
      stats endpoints; settings.
- [x] Excel export (SPEC §5.11).
**Accept:** using only HTTP (pytest integration + a short `scripts/api-smoke.sh`), a sample video can be
uploaded, calibrated, processed and exported to xlsx.

### M4 — Frontend foundation and data screens
#### Part M4a — API client, Команди, Події
- [x] API client + TanStack Query hooks; error/empty/loading states; toast notifications.
- [x] **Команди** screen (SPEC §9.5) without eyedropper.
- [x] **Події** list + create/edit dialog (SPEC §9.1).
#### Part M4b — Подія/Відео, Черга, Налаштування
- [x] **Подія** shell with tabs; **Відео** tab list, upload with progress, reorder, actions.
- [x] **Черга** screen with live progress via WebSocket.
- [x] **Налаштування** screen (SPEC §9.8).
**Accept:** create team → event → upload video → see proxy job progress → video appears; works on
375 / 768 / 1280 px in both themes.

### M5 — Calibration screen
#### Part M5a — frame picker and point placement
- [x] Frame picker, zoom/pan, point placement + catalog naming with mini court diagram (SPEC §9.3).
#### Part M5b — live preview, copy, save, eyedropper
- [x] Live preview (projected lines, error), near-side team, copy from previous video, save.
- [x] Eyedropper for team colours from the calibration frame (Команди + calibration).
**Accept:** owner calibrates a real video in < 2 minutes; lines visibly match the court.

### M6 — Event analysis views
#### Part M6a — player, overlay, minimap, timeline
- [x] Video player with canvas overlay (windowed overlay fetch + prefetch), toggles, frame step, speed.
- [x] Synced minimap (court in theme colours, team colours, selected player trail).
- [x] Timeline: rallies (drag/add/delete), camera-motion segments, seek.
#### Part M6b — Гравці, Розстановка, Розіграші tabs
- [x] **Гравці** tab: table + heatmap with masked invisible area + zone grid + numbers.
- [x] **Розстановка** tab (SPEC §9.2). **Розіграші** tab with jump-to and mini replay.
**Accept:** on a processed 20–30 min set the overlay stays in sync at 1×, rally edits update stats.

### M7 — Track editor
#### Part M7a — track list and assignment
- [x] Track list with thumbnails, filters, keyboard assignment (team + number).
#### Part M7b — merge/split/delete/undo, stats refresh
- [x] Merge, split at frame, delete/restore, undo; validation (no overlapping merges).
- [x] Edits trigger `stats` job; UI shows updated numbers.
**Accept:** owner fixes a typical ID switch and assigns all 12 players of a set in < 10 minutes.

### M8 — Comparison, export, media cleanup
#### Part M8a — comparison screen
- [x] **Порівняння** screen with charts (SPEC §9.6, §5.10).
#### Part M8b — Excel download, media cleanup
- [x] Excel export button + download.
- [x] "Видалити медіа, залишити статистику" with confirmation; storage usage in settings.
**Accept:** two processed events compare correctly; xlsx opens in Excel/LibreOffice with all 5 sheets.

### V1 addition — rendered MP4 export (moved from V2.3 by the owner, 2026-12-15, D33)
- [x] Export job renders a video (whole, one rally or a from–to range) with the overlay burned in:
      boxes and/or skeletons, labels (number → slot) in team colours, optional mini court map;
      resolution source/720p/480p; NVENC with libx264 fallback; progress, cancel, download (SPEC §5.12).
**Accept:** a 2-minute range of a processed match exports on the laptop and plays in a normal player
with the same boxes and labels as in the app.
### B — Ball (moved from v3 on 2026-12-15, D34)
- [x] `cv/ball.py`: `UltralyticsBallDetector` (COCO "sports ball" or own weights), resumable ball
      pass via the shared detection loop, raw candidates in `ball_detections/` (immutable).
- [x] Trajectory: static false-positive filter, tracklet linking, gap interpolation (≤ 0.4 s),
      Savitzky–Golay smoothing → `ball_track.parquet` (derived).
- [x] Worker job `ball` (detect → ball → track → postprocess → stats) with progress; "Знайти м'яч"
      for already processed videos; `vt ball` CLI; `scripts/train-ball.py` for fine-tuning.
- [x] Nine-frame volleyball network instead of stock YOLO, trained further on the owner's hall without
      labelling by hand (D53, numbers in docs/BALL.md §1).
- [x] Rally hints: auto rally bounds moved to serve toss / landing; landing point, in/out, winner hint
      per rally in `ball_hints.json` and the rallies API.
- [x] Player draws the ball with a short trail; Розіграші tab shows the point hint.
- [ ] Owner: run "Знайти м'яч" on a whole match and record the fps on the laptop here.
**Accept:** on an owner video the ball marker follows the ball in most of the rally, and most rally
ends get a landing side.

### C — Cloud processing (moved from V2.4 on 2026-12-16, D39)
- [x] `cloud/`: Modal app (`run_pass` on a GPU, volumes for data and weights), pure remote pass,
      client with upload / spawn / progress / attach after restart / cancel / download / cleanup.
- [x] `ModalProcessor`: `detect` and `ball` of the `cloud` preset on Modal, rest local; preset
      «Точний (хмара)» in the UI with Modal status and a time/cost estimate before starting.
- [ ] Owner: deploy (`docs/CLOUD.md`), run a 2-minute clip, record cloud fps and cost here, and
      compare far-side players and ball with `accurate`.
**Accept:** a calibrated clip processed with «Точний (хмара)» ends with the same screens filled as a
local run, more far-side players found, and the cost shown before the start matches Modal's bill
within ~±50 %.

### D — Preset «Економний» (added by the owner, 2026-12-23, D41)
- [x] Play search, thinned breaks, one pass for players and ball, tracking through thinned breaks.
- [x] Optional TensorRT engines with fallback, NVDEC, pauses when the GPU is hot.
- [x] Preset in the UI; benchmark command.
- [ ] Owner: run the benchmark on the RTX 4050 and record time, temperature and energy here.
**Accept:** on the owner's laptop `eco` needs clearly less time and energy than `accurate` on the same
clip and finds nearly all of its players; every rally of the clip still has its ball.

### E — End-to-end tests and backup (added by the owner, 2026-12-23, D46, D47)
- [x] End-to-end tests of the whole path on a drawn match (`uv run pytest -m e2e`, own CI job).
- [x] Backup and restore from the settings; a restore saves the present state first (SPEC §5.13).

### F — Rallies only and tagged actions (added by the owner, 2026-12-23, D48)
- [x] Player skips the pauses between rallies.
- [x] Tag actions with keys 1–9 and a click; numbers per player for the event, a set or a rally; Excel.

### G — For the team: notes, video of moments, profile, report, guide (added by the owner, 2026-12-23)
- [x] Notes on moments; selected rallies and notes as one MP4 (D49).
- [x] Player profile over a season (SPEC §5.10a).
- [x] PDF report of a match for the coach (D50).
- [x] Guide in Ukrainian and a demo event for the first start (D51).

### H — Actions, landing and winner by the program (moved from v3 by the owner, 2026-12-23, D54)
- [x] Ball flight in metres from the calibrated camera; touches and who made them.
- [x] Serve, reception, set, attack, tip, block, dig by the rules of the game; counted per player.
- [x] Landing in, out, out off the block; winner checked with the next serve.
- [x] Found actions shown next to the owner's tags, confirmed or corrected with one click.
- [x] Doubtful rallies one after the other, settled with one click; answers kept next to what the program had
      seen, for training (D57).

### I — Attack map and reception quality (added by the owner, 2026-12-23)
- [x] Where attacks and serves started and where the ball went, per team, player and result.
- [x] Reception quality from the place where the next touch found the ball, per player.

### J — Highlights cut by the program (added by the owner, 2026-12-23, D58)
- [x] Best rallies chosen with a reason; all attacks or other actions of one player as short clips; one MP4.

### M9 — Hardening and v1.0
#### Part M9a — 2-hour run, error and empty states
- [ ] Process a full 2-hour match end-to-end; fix memory/performance issues; record timings.
- [ ] Error states (corrupt video, no GPU, disk full), empty states, confirmations.
#### Part M9b — responsive/a11y pass, README, v1.0.0
- [ ] Responsive + theme pass on every screen; basic accessibility (focus, contrast, labels).
- [ ] README usage guide (Ukrainian section), docs updated; tag `v1.0.0`.
**Accept:** owner uses v1 on a real match without developer help.

---

## v2 — several participants (order = priority)

- **V2.1 Accounts and access** — login (username + password, argon2), accounts created by admin
  (`vt create-user` + admin page), httpOnly session cookie, login rate limiting, roles; per-user data
  isolation already in place; LAN access and remote access via Cloudflare Tunnel; per-user job limits
  (1 active job, max upload size/duration).
- **V2.2 AI analysis** — `LLMProvider` (DeepSeek, Claude), input = stats JSON only (no video, no
  names), answer language = UI language, "Згенерувати розбір" + Q&A chat; API keys per user in
  settings (never in the repo or the build).
- **V2.3 OneDrive** — Microsoft Graph import/export (per-user OAuth, encrypted tokens). The
  rendered MP4 export moved to v1 (D33).
- **V2.4 Cloud processing** — moved to v1 (preset «Точний (хмара)», D39). Left for v2: parallel
  segments for long videos, SAM 2 click-tracking on the cloud GPU, per-user Modal limits.
- **V2.5 German UI** — `de.json`, language switcher.
- **V2.6 Moving camera, part 1** — split video into segments with separate calibrations using the
  camera-motion detector.

## v3 — later

automatic court-line calibration, continuous moving-camera compensation, pose (jump count), desktop app (Tauri)
with ONNX Runtime, mobile apps.
