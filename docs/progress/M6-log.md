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
