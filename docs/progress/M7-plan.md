# M7 — Track editor: plan

Milestone M7 builds the track editor (SPEC §9.4) to fix tracker mistakes and assign players.
Branch: `feat/m7-track-editor` (from `main`, which includes M0–M6).

## Part M7a — track list and assignment (this session)

1. **Track list** — list tracks for a video (`GET /videos/{id}/tracks`) with thumbnails
   (`/tracks/{id}/thumb`), duration, hidden flag and assignment state; filters (all/unassigned/assigned).
2. **Assignment** — keyboard-friendly assign of team + number; the backend `assign` edit updates the
   tracks table (`team_id`, `player_id`) and appends the edit log entry.
   - Files: `services/track_edits.py`, `api/track_edits.py`, `frontend/src/pages/TrackEditorPage.tsx`,
     `features/editor/`, `lib/api.ts` (track editor helpers), `App.tsx` + `EventPage.tsx` wiring.

## Part M7b — merge/split/delete/undo, stats refresh (next session)

3. Merge (no overlapping merges), split at frame, delete/restore, undo; edits trigger a `stats` job.

## Risks / notes

- Assignment is the only edit that mutates the `tracks` table (for display); the append-only edit log
  remains the source of truth for recomputation.
- Thumbnails need a proxy; the editor is for calibrated/processed videos.

## Verification for M7a

```
cd backend && uv run ruff check . && uv run pytest -q
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
