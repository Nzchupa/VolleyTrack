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
