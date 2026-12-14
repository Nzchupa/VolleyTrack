# M8 — Comparison, export, media cleanup: log

## Part M8a

Branch: `feat/m8-comparison` (from `main`, which includes M0–M7). One commit.

### What was done

1. **Comparison backend** — `GET /compare` aggregates per-track stats (distance/min, max speed,
   sprints, zones) across the selected events.
2. **Порівняння screen** — event picker + Recharts: distance/min per event (line), max speed (bar) and
   zone distribution (stacked bar); empty state under 2 events.

### Assumptions

- Comparison is per-track (player→track matching across events is a refinement for later).

### How to check this part

```bash
cd backend && uv run ruff check . && uv run pytest -q      # 66 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

## Part M8b

Same branch (`feat/m8-comparison`). One commit.

### What was done

1. **Excel download** — the event header gains an Excel button that downloads
   `GET /events/{id}/export.xlsx` (blob download).
2. **Media cleanup** — `DELETE /videos/{id}/media` removes original/proxy/thumb/calib frame and sets
   `media_deleted`; a video-card action with confirmation.
3. **Storage usage** — `GET /settings/storage` returns total + per-event disk usage; shown in Settings.

### How to check this part

```bash
cd backend && uv run ruff check . && uv run pytest -q      # 66 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
