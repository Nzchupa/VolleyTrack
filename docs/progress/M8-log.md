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
