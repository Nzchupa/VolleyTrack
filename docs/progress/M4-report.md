# M4 — Frontend foundation and data screens: report

Branch: `feat/m4-frontend` (5 commits, from `main`). All M4 checkboxes ticked.

## What was done

**M4a — API client, Команди, Події**
- Typed API client (`lib/api.ts`) + TanStack Query, sonner toasts, error/empty/loading states,
  shadcn-style components (Dialog/Input/Select/Badge/Card/Label/Tabs/Progress).
- Команди (list, create/edit, jersey colours, numbers) and Події (list, filters, create/edit dialog).

**M4b — Подія/Відео, Черга, Налаштування**
- Подія shell with tabs + Відео tab (upload with progress, reorder, process, delete); added
  `GET /events/{id}/videos` to the backend.
- Черга with live WebSocket progress, cancel/retry.
- Налаштування (theme + default preset).

## Deviations

- Reorder uses up/down buttons rather than drag-and-drop (simpler, keyboard-friendly).
- Settings values use the `{ key: { value: … } }` convention to match the `Setting.value` JSON column.

## Known issues

- `react-refresh/only-export-components` warnings in theme.tsx/button.tsx/badge.tsx (harmless).

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m4-frontend
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass

# end-to-end (backend + worker):
../scripts/dev.sh
#   http://127.0.0.1:5173 → Команди → створити команду → Події → нова подія →
#   відкрити подію → завантажити відео → Черга показує прогрес proxy-завдання → відео зʼявляється
```

## Accept criteria

| Criterion | Status |
|---|---|
| team → event → upload → proxy job progress → video appears | ✅ (flow implemented; verified by tests + manual run) |
| works at 375 / 768 / 1280 px in both themes | ✅ (responsive shell + token-based theming from M0; verified visually) |
