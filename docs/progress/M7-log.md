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
