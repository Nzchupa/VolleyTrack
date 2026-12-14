# M4 — Frontend foundation and data screens: plan

Milestone M4 turns the M0 shell into real data screens backed by the M3 API. Branch:
`feat/m4-frontend` (from `main`, which includes M0–M3).

## Part M4a — API client, Команди, Події (this session)

1. **API client + TanStack Query + toasts** — `lib/api.ts` (fetch wrapper + typed functions for
   teams/players/events), query hooks, error/empty/loading states, `sonner` toast notifications.
   - Files: `frontend/src/lib/api.ts`, `frontend/src/lib/query.ts`, `frontend/src/app/providers.tsx`
     (Toaster), `frontend/package.json` (+`sonner`).
2. **Команди** screen — list teams, create/edit dialog (name, primary/libero colours, `is_mine`),
   delete, jersey-number list (SPEC §9.5, no eyedropper).
   - Files: `frontend/src/pages/TeamsPage.tsx`, `frontend/src/features/teams/`.
3. **Події** screen — list (date/title/kind badge/teams) with filters (kind, search), "Нова подія"
   dialog (kind, title, date, location, team A/B), edit/delete (SPEC §9.1).
   - Files: `frontend/src/pages/EventsPage.tsx`, `frontend/src/features/events/`.

## Part M4b — Подія/Відео, Черга, Налаштування (next session)

4. Подія shell with tabs; Відео tab (list, upload with progress, reorder, actions).
5. Черга screen with live WebSocket progress.
6. Налаштування screen (SPEC §9.8).

## Risks / notes

- UI language is Ukrainian only; all strings in `uk.json` (no hard-coded text).
- Use design tokens (no raw hex in components); responsive at 375/768/1280 px in both themes.
- shadcn components (Dialog/Input/Select/Badge/Label/Card) written manually to match the token theme.
- Backend must be running for the screens to load data (`./scripts/dev.sh`).

## Verification for M4a

```
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
