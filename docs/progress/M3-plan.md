# M3 — Backend API, DB and worker: plan

Milestone M3 exposes the CV pipeline over HTTP: full DB schema, owner-scoped repositories and a
services layer, CRUD + upload/streaming endpoints, then the worker and calibration/overlay/stats
endpoints. Branch: `feat/m3-api-db` (from `main`, which includes M0–M2).

## Part M3a — models, CRUD, upload, streaming (this session)

1. **Models + migration** — all tables from SPEC §4.1 (users, teams, players, events, videos,
   calibrations, jobs, tracks, track_edits, rallies, camera_motion, settings), UUID TEXT PKs,
   `created_at`/`updated_at` UTC; one Alembic migration.
   - Files: `db/models.py`, `db/migrations/versions/*_create_tables.py`.
2. **Owner-scoped repositories + services** — repositories for teams/players/events/videos (every
   method filters by `owner_id`, child tables via the parent's owner); a thin services layer.
   - Files: `db/repositories/{teams,players,events,videos}.py`, `services/{teams,events,videos}.py`.
3. **CRUD endpoints** — `GET/POST /teams`, `GET/PATCH/DELETE /teams/{id}`, `GET/POST /teams/{id}/players`,
   `DELETE /players/{id}`, `GET/POST /events`, `GET/PATCH/DELETE /events/{id}` (SPEC §6); "other owner →
   404" tests.
   - Files: `api/schemas.py`, `api/{teams,events}.py`, wire into `api/router.py`.
4. **Upload + streaming** — `POST /events/{id}/videos` (multipart streaming to Storage, creates video +
   `proxy` job), `GET/PATCH/DELETE /videos/{id}`, `GET /videos/{id}/stream` (HTTP Range via FileResponse),
   `GET /videos/{id}/frame?idx=`, `GET /videos/{id}/thumb`.
   - Files: `api/videos.py`, `core/deps.py` (`get_storage`), `services/videos.py`.

## Part M3b — calibration endpoints and worker (next session)

5. Calibration endpoints (`GET/PUT /videos/{id}/calibration`, `preview`, `copy-from`).
6. Worker: job loop, atomic claim, `LocalGPUProcessor` (calls `cv/`), chained jobs, cancel/retry,
   stuck-job recovery, progress, `/ws/jobs`.

## Part M3c — overlay/tracks/edits/stats endpoints, Excel export (last session)

7. Overlay + positions windowed endpoints; tracks list + thumbs; track edits + undo; rallies CRUD;
   stats endpoints; settings.
8. Excel export (SPEC §5.11).
9. `docs/progress/M3-report.md` + PR to `main`.

## Risks / notes

- Keep the DDL in sync with SPEC §4.1 (all tables, exact columns).
- Owner-scoping: no repository method may query without the owner filter; child tables resolve via parent.
- Upload must stream to disk (never load whole videos into memory); Storage `open(..., "wb")` streams.
- HTTP Range is handled by Starlette `FileResponse`; ownership is checked first.
- JSON columns use SQLAlchemy `JSON` (TEXT under SQLite).

## Verification for M3a

```
cd backend && uv sync
uv run ruff check . && uv run ruff format --check .
uv run alembic upgrade head
uv run pytest -q
```
