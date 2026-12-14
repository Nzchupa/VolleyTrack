# M6 — Event analysis views: log

## Part M6a

Branch: `feat/m6-analysis-views` (from `main`, which includes M0–M5). One commit.

### What was done

1. **Video player** — HTML5 video (proxy stream) + canvas overlay with a windowed overlay fetch
   (`/videos/{id}/overlay`, 20 s windows), boxes/IDs toggles, frame step and playback speed.
2. **Synced minimap** — court canvas in theme colours showing `/videos/{id}/positions` at the current
   time.
3. **Timeline** — rally bars with add/delete (via `ralliesApi`) and click-to-seek; the playhead tracks
   the video. Wired into the EventPage Відео tab (select a video → player view).

### Assumptions

- Overlay/positions are fetched in 20 s windows keyed by the window start (prefetch is implicit via
  the query cache); the overlay draws the boxes for the frame nearest `round(t × fps)`.
- Player dots use the accent colour for now (team colours arrive once track assignment is wired).
- Camera-motion segments are rendered as empty (detection is not yet wired into the worker/API).

### Known issues

- Camera-motion segments are empty (see above). Selected-player trail is not implemented yet.

### How to check this part

```bash
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass
# with the backend + a processed video: open a video → player with overlay + minimap + timeline
```

## Part M6b

Same branch (`feat/m6-analysis-views`). One commit.

### What was done

1. **Гравці tab** — player table from `GET /events/{id}/stats`; selecting a player renders a heatmap
   (new `GET /videos/{id}/heatmap?track_id=` endpoint) with court lines, a 3×2 zone grid and zone
   numbers (SPEC §5.9 layout).
2. **Розіграші tab** — rally list (no., start, duration) with a mini replay (positions at rally start
   via the synced minimap).
3. **Розстановка tab** — serve-formation minimap (positions at the selected rally's start).

### Assumptions

- Jump-to (seek the player from the Розіграші tab) is deferred — the tabs are self-contained.
- Serve formation shows positions at rally start; serving-team/rotation key is not computed yet.

### Known issues

- Camera-motion segments are still empty; team colours/trail still default to accent.

### How to check this part

```bash
cd backend && uv run ruff check . && uv run pytest -q      # 63 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
