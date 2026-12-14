# M8 — Comparison, export, media cleanup: plan

Milestone M8 adds the cross-event comparison screen and the remaining export/cleanup actions.
Branch: `feat/m8-comparison` (from `main`, which includes M0–M7).

## Part M8a — comparison screen (this session)

1. **Comparison backend** — implement `GET /compare` (SPEC §5.10): aggregate per-track stats
   (distance/min, max speed, sprints, zones) across the selected events.
   - Files: `backend/src/volleytrack/services/stats.py`.
2. **Comparison screen** — event picker + charts via Recharts: distance/min per event (line), max
   speed (bar), zone distribution (stacked bar); empty state when < 2 events (SPEC §9.6).
   - Files: `frontend/src/pages/ComparePage.tsx`, `frontend/package.json` (+`recharts`),
     `frontend/src/lib/api.ts` (compare types).

## Part M8b — Excel download, media cleanup (next session)

3. Excel export button + download. 4. "Видалити медіа" with confirmation; storage usage in settings.
5. `docs/progress/M8-report.md` + PR.

## Risks / notes

- Comparison is per-track (player→track matching across events is a refinement).
- Recharts must be themed from tokens and responsive.

## Verification for M8a

```
cd backend && uv run ruff check . && uv run pytest -q
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
