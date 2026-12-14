# M7 — Track editor: log

## Part M7a

Branch: `feat/m7-track-editor` (from `main`, which includes M0–M6). One commit.

### What was done

1. **Track list** — `GET /videos/{id}/tracks` now returns assignment state (team_id, player_id,
   confidence, number); the editor shows thumbnails (`/tracks/{id}/thumb`), duration, and an assigned/
   unassigned badge, with filters (all/unassigned/assigned).
2. **Assignment** — `POST /videos/{id}/track-edits {op:"assign", …}` creates the player if missing,
   updates the track row and appends the edit-log entry. The editor supports keyboard navigation
   (↑/↓, Enter) + team/number selection.

### Assumptions

- Assignment is the only edit that mutates the `tracks` table (for display); the append-only edit log
  remains the source of truth for recomputation (M7b).

### How to check this part

```bash
cd backend && uv run ruff check . && uv run pytest -q      # 64 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

## Part M7b

Same branch (`feat/m7-track-editor`). One commit.

### What was done

1. **Edits** — `POST /videos/{id}/track-edits` now dispatches merge (with no-overlap validation →
   409), split-at-frame, delete/restore (toggle `hidden`) and the generic append; each enqueues a
   `stats` job. Undo marks the edit's `undone` flag.
2. **Editor UI** — merge-with-next, split-at-middle, delete/restore and undo buttons.

### Assumptions

- "Undo" marks the edit undone; the actual recompute happens on the next postprocess/stats pass
  (the edit log is the source of truth).
- Stats refresh enqueues a single `stats` job (SPEC §9.4).

### How to check this part

```bash
cd backend && uv run ruff check . && uv run pytest -q      # 65 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
