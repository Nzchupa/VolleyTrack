# M4 — Frontend foundation and data screens: log

## Part M4a

Branch: `feat/m4-frontend` (from `main`, which includes M0–M3). Two commits: foundation, screens.

### What was done

1. **API client + toasts** — `lib/api.ts` (typed fetch wrapper + `teamsApi`/`playersApi`/`eventsApi`),
   TanStack Query hooks used inline, `sonner` toast notifications, error/empty/loading states.
   shadcn-style components (Dialog, Input, Select, Badge, Card, Label) written against the design tokens.
2. **Команди** — list teams (colour dot, `is_mine` badge), create/edit dialog (name, primary/libero
   colour pickers, `is_mine`), delete, and inline jersey-number add/remove (SPEC §9.5, no eyedropper).
3. **Події** — list (date, title, kind badge, teams) with kind filter + search, create/edit dialog
   (kind, title, date, location, team A/B), delete (SPEC §9.1).

### Assumptions

- shadcn-style components use native elements (no Radix) to avoid extra dependencies; they follow the
  DESIGN tokens and are themed via CSS variables.
- Forms use simple controlled state (no react-hook-form); toasts via `sonner`.

### Known issues

- Three `react-refresh/only-export-components` warnings (theme.tsx, button.tsx, badge.tsx) — harmless.

### How to check this part

```bash
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass
# against the backend (./scripts/dev.sh), create a team and an event in the UI
```

## Part M4b

Same branch (`feat/m4-frontend`). Two commits: API+components, screens.

### What was done

1. **Подія/Відео** — `EventPage` (header + tabs: Відео/Гравці/Розстановка/Розіграші) with a video tab:
   list, upload with XHR progress bar, up/down reorder (`order_index`), process (preset) and delete.
   Added `GET /events/{id}/videos` to the backend.
2. **Черга** — jobs list with status badges, progress bar + stage text, cancel/retry, live updates via
   the `/api/ws/jobs` WebSocket (falls back to the query cache).
3. **Налаштування** — theme select + default preset (persisted via the settings API).

### Assumptions

- Reorder uses up/down buttons (not drag-and-drop) — a simpler, keyboard-friendly equivalent.
- Upload uses `XMLHttpRequest` (fetch has no upload progress); the Vite proxy has `ws: true`.
- Settings are stored with the convention `{ key: { value: … } }` to match the `Setting.value` JSON dict.

### Known issues

- Three `react-refresh/only-export-components` warnings (theme.tsx, button.tsx, badge.tsx) — harmless.

### How to check this part

```bash
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass (3 tests)
# end-to-end (./scripts/dev.sh): team → event → upload → Черга shows the proxy job → video appears
```
