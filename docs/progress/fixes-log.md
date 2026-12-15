# M0–M8 review fixes — log

Branches: `fix/m0-m8-review` (items 1–11), `claude/project-thread-wigure` (items 12–17, A, B). One Conventional Commit per numbered item; checks stay green.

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

## Fixed (items 12–17 + real-video bugs A/B) — branch `claude/project-thread-wigure`

A. **Track job `IndexError: index 19 is out of bounds for axis 0 with size 19`** — supervision's
   `ByteTrack.update_with_detections` returns only the matched detections, in its own order.
   `track_video` indexed the input arrays with those positions, which crashed whenever a box
   stayed unmatched and could also attach the wrong box to an id. Boxes/conf are now read from the
   tracker output. Regression test: `test_track_video_handles_unmatched_detections`.
B. **Detect "done" with `0 frames @ 0.0 fps`** — the resume heuristic (`last_frame_idx <
   container frame count - 1`) resumed passes that had already finished when the container
   over-reports its frame count, so the "resumed" run decoded nothing. The checkpoint now stores
   `complete` and `frames_done`; only an explicitly incomplete pass with the same config is
   resumed (old checkpoints start fresh). The job stage shows total frames (resumed included) and
   boxes; progress is stride-aware. A detect job with 0 frames or 0 detections now fails instead
   of being marked done.
   Also found: `LocalGPUProcessor.process` called `db.refresh(job)` before committing, which
   (autoflush off) threw away the `done`/`failed` status and the final stage. It now reads the
   stored status with a query and keeps pending changes. Tests: `test_detect_job_status_reflects_result`.
12. **Reader thread** — sentinel is sent with bounded waits (no deadlock when the detector raises);
    decode errors are handed to the main thread and fail the job (last chunk stays resumable).
13. **filter_tracks duration** — from the `t_s` span + one frame, not the row count.
14. **SQLite** — `busy_timeout=5000`, `journal_mode=WAL`, `synchronous=NORMAL` per connection.
    **`foreign_keys` NOT enabled** (see Known issues).
15. **Rallies** — trainings skip auto detection; manual rallies are kept and appear in stats.json,
    event stats and Excel; `serving_team_id` = team (assigned player, else jersey colour) of the
    track behind an end line within ±1 s of the rally start. Excel rally sheet uses the video fps
    and shows video + serving team.
16. **Owner scoping** — `assign_track` returns 404 for a team of another owner.
17. **Small** — job/video status badges translated (`job.status.*`, `event.videoStatus.*`);
    `scipy` declared directly; `/frame` uses a per-request temp file; `video.status = "failed"`
    when any job of the chain fails.

## Known issues / not done

- **SQLite `foreign_keys=ON`** is deferred: no FK has `ON DELETE`, and deleting an event/video/team
  just removes the row today. Turning enforcement on would make those deletes fail (500) until the
  delete paths cascade (jobs, tracks, track_edits, rallies, calibration, camera_motion, players).
  That needs a decision on what deleting a team/event should remove (user data) — ask the owner.
- SPEC §5.8 "rally detection can be enabled manually per video" for trainings needs a new column;
  not added (schema change). Trainings get manual rallies only.
- `serving_team_id` is not resolved for merged tracks (`m<N>` ids) — no single raw track behind them.
- `job.stage` texts ("detecting 120/3000", "N frames @ X fps") are still English from the backend.
- ByteTrack still is not fed frames that had zero detections (documented limitation in `track.py`).

## Assumptions

- Item 5 keys players by `player:<team_id>:<number>` internally; the frontend renders the `label`
  (`№<number>` / `#<track_id>`).
- Item 1 uses `created_at` ordering within a video (set explicitly in `enqueue_process` to avoid ties).

## How to verify

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 90 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build               # all pass
```
