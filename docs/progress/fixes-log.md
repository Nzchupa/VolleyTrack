# M0–M8 review fixes — log

Branch: `fix/m0-m8-review` (from `main`). One Conventional Commit per numbered item; checks stay green.

## Fixed (items 1–11)

1. **Job dependencies** — chain jobs are only claimed when their predecessor is done; proxy jobs are
   preferred over GPU jobs. Failing/cancelling a job cancels downstream ("upstream failed"); retry
   re-queues them; the worker re-checks status before writing done/failed.
2. **process guard** — `POST /videos/{id}/process` returns 409 without proxy/calibration; the EventPage
   disables Process until calibrated and adds a preset select (default from settings).
3. **/ws/jobs shape** — sends the JobOut shape (id/video_id/kind/preset/status/progress/stage/error);
   frontend test asserts `job.kind` renders.
4. **Edits affect stats** — postprocess loads non-undone track_edits into `apply_edits`; edits/undo
   enqueue postprocess+stats; undo reverts `Track.hidden`; `populate_tracks` preserves assignments.
5. **Player-keyed stats** — `compute_stats` keys assigned tracks by `player:<team>:<number>` and
   unassigned by `track:<id>`; event_stats/compare/player_stats/Excel never sum unassigned across
   videos.
6. **Team assignment + camera motion** — worker runs jersey-colour assignment (stores team_id/
   confidence) and camera-motion detection (stores rows, passes segments to compute_positions);
   referees are kept with `hidden=True`.
7. **Detection checkpoint** — stores preset/model/stride, starts fresh on mismatch/completion, and
   commits job.progress/stage via a progress callback.
8. **CI** — installs ffmpeg on the backend runner.
9. **Worker logging** — `logger.exception("job %s (%s) failed", id, kind)`.
10. **Install docs** — `uv sync --extra gpu` documented (CLAUDE.md §4, README already); dev.sh warns
    when ultralytics is missing.
11. **half deprecation** — `UltralyticsDetector` uses `quantize=16` instead of the removed `half=True`.

## Not yet fixed (items 12–17) — next session

12. `cv/detect.py` reader thread: `put` with timeout/stop check for the sentinel; propagate decode
    exceptions to the main thread.
13. `filter_tracks`: duration from `(last_frame - first_frame) / fps`, not row count (stride-2 bug).
14. SQLite: WAL + busy_timeout + foreign_keys via a connect event in `db/session.py`.
15. Skip auto rally detection for `training` events; include manual rallies; fill `serving_team_id`.
16. Owner scoping: Player lookup in `assign_track` filtered by owner (team ownership already added).
17. Small: i18n status badges; add scipy to dependencies; `/frame` per-request temp file;
    `video.status = "failed"` when a chain fails.

## Assumptions

- Item 5 keys players by `player:<team_id>:<number>` internally; the frontend renders the `label`
  (`№<number>` / `#<track_id>`).
- Item 1 uses `created_at` ordering within a video (set explicitly in `enqueue_process` to avoid ties).

## How to verify

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 75 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build               # all pass
```
