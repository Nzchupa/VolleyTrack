# VolleyTrack — Roadmap

Rules: work milestones in order. One branch + PR per milestone (CLAUDE.md §7–8).
Tick `[x]` when a task meets its acceptance criteria and all checks pass.

---

## v1 — local, single user (owner's laptop)

### M0 — Project setup
- [ ] Repo skeleton exactly as CLAUDE.md §3; AGPL-3.0 `LICENSE`; README (what, how to run).
- [ ] Backend uv project, FastAPI app factory, `/api/health`, config via pydantic-settings
      (`MODE`, `DATA_DIR`, `DATABASE_URL`, `HOST=127.0.0.1`, `PORT`), structured logging.
- [ ] SQLAlchemy base, Alembic initialised, first migration with `users` + seed user `local`.
- [ ] `get_current_user` dependency (returns `local` in `MODE=local`), `/api/me`.
- [ ] `Storage` protocol + `LocalStorage`.
- [ ] PyTorch with CUDA wheels via uv index (cu12x); `scripts/check-gpu.py` prints device + runs a
      tiny YOLO inference.
- [ ] Frontend Vite + React + TS + Tailwind + shadcn/ui; tokens.css from DESIGN.md; dark/light toggle
      (persisted); react-i18next with `uk.json`; app shell with navigation (desktop sidebar, mobile
      bottom bar); empty pages for all screens; `/api` proxy.
- [ ] `scripts/dev.sh` runs api + worker stub + frontend; `scripts/create-sample-video.py`.
- [ ] GitHub Actions CI: ruff, pytest, pnpm lint/typecheck/test/build.
**Accept:** `./scripts/dev.sh` → app opens at 127.0.0.1:5173 in Ukrainian, theme toggles, `/api/me`
returns `local`; `check-gpu.py` shows the RTX 4050; CI green.

### M1 — CV core (CLI, no DB)
- [ ] `cv/ingest.py`: ffprobe metadata, proxy transcode (SPEC §5.1), thumb, frame extraction.
- [ ] `cv/detect.py`: `Detector` protocol, `UltralyticsDetector`, `FakeDetector` (for tests);
      presets table (SPEC §5.4); batched reading thread; chunked Parquet + checkpoint/resume.
- [ ] `cv/track.py`: ByteTrack pass from detection parts → `tracks_raw.parquet`.
- [ ] `vt` CLI (Typer): `vt ingest`, `vt detect --preset`, `vt track`, `vt debug-render`
      (dev-only annotated MP4 to eyeball tracking; not a product feature).
- [ ] Tests: synthetic video + FakeDetector end-to-end; resume after simulated crash; VFR input.
**Accept:** on one SportsMOT volleyball clip and one owner video: proxy plays in Chrome, detection
resumes after Ctrl+C, debug render shows stable IDs; report includes measured fps per preset.

### M2 — Geometry, post-processing and stats (CLI)
- [ ] `cv/geometry.py`: court model + point catalog, homography (DLT/RANSAC), reprojection error,
      projected court lines image, visible polygon (SPEC §5.2).
- [ ] `cv/camera_motion.py` (SPEC §5.3).
- [ ] Filtering + referee hiding + jersey colour sampling + team assignment (SPEC §5.6).
- [ ] `cv/postprocess.py`: edits application (pure function), interpolation, Savitzky–Golay, speed cap,
      visibility (SPEC §5.7).
- [ ] `cv/rallies.py` (SPEC §5.8). `cv/stats.py` all definitions of SPEC §5.9 incl. heatmap arrays,
      zones, serve formation.
- [ ] CLI: `vt calibrate --points points.json`, `vt postprocess`, `vt stats` → `stats.json`.
- [ ] Tests with synthetic tracks: known homography recovered (< 0.5 px), distance within 2 %,
      zones correct for scripted paths, rally detection on scripted activity, team assignment with
      known colours, edits (merge/split/delete) correctness.
**Accept:** full CLI chain on the sample clip produces plausible stats.json (report shows a few
numbers and a rendered heatmap PNG for one player).

### M3 — Backend API, DB and worker
- [ ] All models + migrations (SPEC §4.1); owner-scoped repositories; services layer.
- [ ] Teams/players, events, videos CRUD (SPEC §6) with tests incl. "other owner → 404".
- [ ] Streaming multipart upload to Storage; creates video + `proxy` job.
- [ ] `/videos/{id}/stream` with HTTP Range; `/frame`, `/thumb`.
- [ ] Calibration endpoints incl. `preview` and `copy-from`.
- [ ] Worker: job loop, atomic claim, `LocalGPUProcessor` calling `cv/`, chained jobs, cancel, retry,
      stuck-job recovery, progress; `/ws/jobs`.
- [ ] Overlay + positions windowed endpoints; tracks list + thumbs; track edits + undo; rallies CRUD;
      stats endpoints; settings.
- [ ] Excel export (SPEC §5.11).
**Accept:** using only HTTP (pytest integration + a short `scripts/api-smoke.sh`), a sample video can be
uploaded, calibrated, processed and exported to xlsx.

### M4 — Frontend foundation and data screens
- [ ] API client + TanStack Query hooks; error/empty/loading states; toast notifications.
- [ ] **Команди** screen (SPEC §9.5) without eyedropper.
- [ ] **Події** list + create/edit dialog (SPEC §9.1).
- [ ] **Подія** shell with tabs; **Відео** tab list, upload with progress, reorder, actions.
- [ ] **Черга** screen with live progress via WebSocket.
- [ ] **Налаштування** screen (SPEC §9.8).
**Accept:** create team → event → upload video → see proxy job progress → video appears; works on
375 / 768 / 1280 px in both themes.

### M5 — Calibration screen
- [ ] Frame picker, zoom/pan, point placement + catalog naming with mini court diagram (SPEC §9.3).
- [ ] Live preview (projected lines, error), near-side team, copy from previous video, save.
- [ ] Eyedropper for team colours from the calibration frame (Команди + calibration).
**Accept:** owner calibrates a real video in < 2 minutes; lines visibly match the court.

### M6 — Event analysis views
- [ ] Video player with canvas overlay (windowed overlay fetch + prefetch), toggles, frame step, speed.
- [ ] Synced minimap (court in theme colours, team colours, selected player trail).
- [ ] Timeline: rallies (drag/add/delete), camera-motion segments, seek.
- [ ] **Гравці** tab: table + heatmap with masked invisible area + zone grid + numbers.
- [ ] **Розстановка** tab (SPEC §9.2). **Розіграші** tab with jump-to and mini replay.
**Accept:** on a processed 20–30 min set the overlay stays in sync at 1×, rally edits update stats.

### M7 — Track editor
- [ ] Track list with thumbnails, filters, keyboard assignment (team + number).
- [ ] Merge, split at frame, delete/restore, undo; validation (no overlapping merges).
- [ ] Edits trigger `stats` job; UI shows updated numbers.
**Accept:** owner fixes a typical ID switch and assigns all 12 players of a set in < 10 minutes.

### M8 — Comparison, export, media cleanup
- [ ] **Порівняння** screen with charts (SPEC §9.6, §5.10).
- [ ] Excel export button + download.
- [ ] "Видалити медіа, залишити статистику" with confirmation; storage usage in settings.
**Accept:** two processed events compare correctly; xlsx opens in Excel/LibreOffice with all 5 sheets.

### M9 — Hardening and v1.0
- [ ] Process a full 2-hour match end-to-end; fix memory/performance issues; record timings.
- [ ] Error states (corrupt video, no GPU, disk full), empty states, confirmations.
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
- **V2.3 Export & OneDrive** — rendered MP4 with overlay (ffmpeg), Microsoft Graph import/export
  (per-user OAuth, encrypted tokens).
- **V2.4 Cloud processing** — `ModalProcessor` ("Обробити в хмарі" button), same `cv/` code.
- **V2.5 German UI** — `de.json`, language switcher.
- **V2.6 Moving camera, part 1** — split video into segments with separate calibrations using the
  camera-motion detector.

## v3 — later

Ball tracking (TrackNet-style), action recognition (serve/attack/block), jersey-number OCR, automatic
court-line calibration, continuous moving-camera compensation, pose (jump count), desktop app (Tauri)
with ONNX Runtime, mobile apps.
