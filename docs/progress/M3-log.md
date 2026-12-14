# M3 — Backend API, DB and worker: log

## Part M3a

Branch: `feat/m3-api-db` (from `main`, which includes M0–M2). Three commits: DB+services, API, tests.

### What was done

1. **Models + migration** — all SPEC §4.1 tables (users, teams, players, events, videos, calibrations,
   jobs, tracks, track_edits, rallies, camera_motion, settings) in one Alembic migration; UUID TEXT PKs,
   UTC timestamps, JSON columns. Owner-scoped repositories (teams/players/events/videos) and a thin
   services layer.
2. **CRUD endpoints** — `GET/POST /teams`, `GET/PATCH/DELETE /teams/{id}`, `GET/POST /teams/{id}/players`,
   `DELETE /players/{id}`, `GET/POST /events`, `GET/PATCH/DELETE /events/{id}`, `GET/PATCH/DELETE /videos/{id}`.
3. **Upload + streaming** — `POST /events/{id}/videos` streams multipart to Storage (1 MB chunks), probes
   the original and creates a `proxy` job; `GET /videos/{id}/stream` (HTTP Range via FileResponse),
   `GET /videos/{id}/frame?idx=`, `GET /videos/{id}/thumb`.
4. **Tests** — CRUD, "other owner → 404", upload → video + proxy job, HTTP Range streaming.

### Assumptions

- All tables with an `id` get `created_at` + `updated_at` (users has `created_at` only; `settings` has
  no id/timestamps). `jobs` also carries `started_at`/`finished_at`.
- `storage_dir` = `users/{user_id}/events/{event_id}/videos/{video_id}`.
- `UNIQUE(team_id, number)` is enforced for players.
- `/frame` extracts on demand using the stored `video.fps` (original); the proxy fps will be recorded in
  M3b when the worker transcodes.
- Non-video uploads are still stored + queued; ffprobe failures are caught and metadata left null.

### Known issues

- `/frame`/`/thumb`/`/stream` return 404 until the worker (M3b) produces the proxy/thumb.
- `DELETE /videos/{id}` removes the storage tree + row ("everything").

### How to check this part

```bash
cd backend && uv sync
uv run alembic upgrade head
uv run ruff check . && uv run ruff format --check .
uv run pytest -q                              # 55 passed
```

## Part M3b

Same branch (`feat/m3-api-db`). Three commits: calibration, worker, tests.

### What was done

1. **Calibration endpoints** — `GET/PUT /videos/{id}/calibration`, `POST /videos/{id}/calibration/preview`
   (points → homography/error/polygon/lines), `POST /videos/{id}/calibration/copy-from/{other}`. The
   service computes the homography (RANSAC/DLT) + reprojection error + visible polygon via `cv/geometry`.
2. **Worker** — `worker/loop.py` (poll + atomic claim + stuck-job recovery), `worker/processor.py`
   (`Processor` protocol + `LocalGPUProcessor` calling `cv/` for proxy/detect/track/postprocess/stats),
   `worker/__main__.py`. Jobs endpoints (`GET /jobs`, `GET/POST /jobs/{id}/cancel|retry`), `POST
   /videos/{id}/process` (enqueues detect→track→postprocess→stats), and a polling `/ws/jobs`.

### Assumptions

- `PUT /calibration` receives points + frame_idx + width/height (+ near-side team) and computes the
  homography/error/polygon server-side.
- `POST /process` enqueues four jobs in order; the preset is stored on the detect and track jobs (the
  track step needs the stride for `frame_rate = fps / stride`).
- `/ws/jobs` polls the DB every 1 s (the worker is a separate process, so it cannot push directly).
- post-processing uses the stored calibration and an empty edit list; track edits are wired in M3c.

### Known issues

- Downstream jobs are not auto-cancelled when a job fails (they fail on missing inputs).
- `/frame` still uses the original fps; the proxy fps is written by the proxy job.

### How to check this part

```bash
cd backend && uv sync
uv run alembic upgrade head
uv run ruff check . && uv run ruff format --check .
uv run pytest -q                              # 59 passed
uv run python -c "import volleytrack.worker.processor"   # imports without the gpu extra
```
