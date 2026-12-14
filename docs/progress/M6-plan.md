# M6 — Event analysis views: plan

Milestone M6 builds the event "player view" (SPEC §9.2): video + overlay + synced minimap + timeline.
Branch: `feat/m6-analysis-views` (from `main`, which includes M0–M5).

## Part M6a — player, overlay, minimap, timeline (this session)

1. **Video player** — HTML5 video (proxy stream) with a canvas overlay; windowed overlay fetch
   (`/videos/{id}/overlay`) + prefetch; toggles (boxes, IDs); frame step; playback speed.
   - Files: `frontend/src/features/player/VideoPlayer.tsx`.
2. **Synced minimap** — court canvas in theme colours showing `/videos/{id}/positions` at the current
   time, team colours, selected-player trail.
   - Files: `frontend/src/features/player/Minimap.tsx`.
3. **Timeline** — rallies (add/delete, seek), camera-motion segments (rendered when available), click
   to seek the player.
   - Files: `frontend/src/features/player/Timeline.tsx`, `frontend/src/lib/api.ts` (`ralliesApi`).

Integrate into the EventPage's Відео tab (select a video → player view below the list).

## Part M6b — Гравці, Розстановка, Розіграші tabs (next session)

4. Гравці tab (table + heatmap with masked invisible area + zone grid). 5. Розстановка tab. 6. Розіграші
tab (jump-to + mini replay).

## Risks / notes

- The overlay and minimap must stay in sync with the video at 1× (windowed fetch + prefetch).
- Camera-motion segments are rendered but currently empty (detection is not yet wired into the worker).
- Canvas colours come from CSS variables and redraw on theme change.

## Verification for M6a

```
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
