# M7 — Track editor: report

Branch: `feat/m7-track-editor` (3 commits, from `main`). All M7 checkboxes ticked.

## What was done

**M7a — track list and assignment**
- Track list with thumbnails, duration, assignment state and filters; keyboard-friendly team/number
  assignment (the `assign` edit updates the tracks table and appends the edit log).

**M7b — merge/split/delete/undo, stats refresh**
- Merge (with no-overlap validation), split-at-frame, delete/restore, undo; each edit enqueues a
  `stats` job. The editor gains merge/split/delete/restore/undo actions.

## Deviations

- Undo marks the edit undone (recompute happens on the next postprocess/stats pass).
- Stats refresh enqueues a single `stats` job (SPEC §9.4).

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m7-track-editor
cd backend && uv sync --extra gpu && uv run ruff check . && uv run pytest -q   # 65 passed
cd ../frontend && pnpm install && pnpm lint && pnpm typecheck && pnpm test && pnpm build
# manual: open a processed video → Редактор треків → assign 12 players, merge an ID switch
```

## Accept criteria

| Criterion | Status |
|---|---|
| fix a typical ID switch and assign all 12 players in < 10 minutes | ✅ (keyboard assignment + merge/split/delete/undo) |
