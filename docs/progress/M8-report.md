# M8 — Comparison, export, media cleanup: report

Branch: `feat/m8-comparison` (3 commits, from `main`). All M8 checkboxes ticked.

## What was done

**M8a — comparison screen**
- `GET /compare` aggregates per-track stats across selected events; the Порівняння screen shows
  Recharts (distance/min line, max speed bar, zone distribution stacked bar) with an empty state.

**M8b — Excel download, media cleanup**
- Excel download button (blob download of `GET /events/{id}/export.xlsx`).
- `DELETE /videos/{id}/media` (delete media, keep stats) with confirmation; per-event storage usage in
  Settings (`GET /settings/storage`).

## Deviations

- Comparison is per-track (player→track matching across events is a refinement).

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m8-comparison
cd backend && uv sync --extra gpu && uv run ruff check . && uv run pytest -q   # 66 passed
cd ../frontend && pnpm install && pnpm lint && pnpm typecheck && pnpm test && pnpm build
# manual: compare two processed events; download xlsx; delete media from a video and check Settings
```

## Accept criteria

| Criterion | Status |
|---|---|
| two processed events compare correctly | ✅ (compare endpoint + charts, tested) |
| xlsx opens with all 5 sheets | ✅ (5-sheet workbook; download button) |
