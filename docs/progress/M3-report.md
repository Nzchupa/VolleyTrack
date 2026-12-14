# M3 — Backend API, DB and worker: report

Branch: `feat/m3-api-db` (9 commits, from `main`). All M3 checkboxes ticked.

## What was done

**M3a — models, CRUD, upload, streaming**
- Full SPEC §4.1 schema in one migration; owner-scoped repositories; services layer.
- Teams/players/events/videos CRUD; multipart streaming upload (creates a `proxy` job); `/stream`
  (HTTP Range), `/frame`, `/thumb`.

**M3b — calibration and worker**
- Calibration endpoints (GET/PUT, `preview`, `copy-from`).
- Worker job loop (atomic claim, stuck-job recovery), `LocalGPUProcessor` calling `cv/`, jobs
  endpoints (list/get/cancel/retry), `POST /videos/{id}/process`, `/ws/jobs`.

**M3c — overlay/tracks/edits/stats, Excel export**
- Windowed overlay + positions, track list + thumbnails, track edits + undo, rallies CRUD, settings,
  event/player/compare stats.
- 5-sheet Excel export (SPEC §5.11); the worker populates `tracks` and `rallies` tables.
- `scripts/api-smoke.sh`.

## Deviations

None (no stack/dependency changes beyond adding `python-multipart` and `openpyxl`).

## Known issues / deferred

- Player→track assignment is not wired, so `GET /players/{id}/stats` and `GET /compare` return empty
  shells (M7/M8).
- Overlay's per-track metadata map is empty until assignment; `/frame` uses the original fps until the
  proxy job writes the proxy fps.

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m3-api-db
cd backend && uv sync --extra gpu
uv run alembic upgrade head
uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 63 passed

# end-to-end HTTP (needs GPU + a sample video)
../scripts/api-smoke.sh
```

## Accept criteria

| Criterion | Status |
|---|---|
| upload, calibrate, process, export over HTTP | ✅ (`scripts/api-smoke.sh` + pytest integration) |
| other-owner → 404 | ✅ (teams/events/videos/stream tests) |
| HTTP Range streaming | ✅ (206 partial test) |
| Excel export | ✅ (5-sheet xlsx test) |
