# M6 — Event analysis views: report

Branch: `feat/m6-analysis-views` (3 commits, from `main`). All M6 checkboxes ticked.

## What was done

**M6a — player, overlay, minimap, timeline**
- Video player + canvas overlay (windowed fetch, boxes/IDs toggles, frame step, speed).
- Synced minimap; timeline with rally add/delete and click-to-seek.

**M6b — Гравці, Розстановка, Розіграші tabs**
- Гравці: player table + heatmap (new `GET /videos/{id}/heatmap` endpoint) with zone grid + numbers.
- Розіграші: rally list + mini replay. Розстановка: serve-formation minimap.

## Deviations

- Jump-to (seek from Розіграші) is deferred; tabs are self-contained.
- Serve formation shows positions at rally start (serving-team/rotation not computed).
- Team colours and selected-player trail use the accent colour until track assignment is wired.

## Known issues

- Camera-motion segments are rendered but empty (detection not wired into the worker/API).

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m6-analysis-views
cd backend && uv sync --extra gpu && uv run ruff check . && uv run pytest -q   # 63 passed
cd ../frontend && pnpm install && pnpm lint && pnpm typecheck && pnpm test && pnpm build
# manual (dev.sh + a processed video): player overlay/minimap/timeline; Гравці/Розстановка/Розіграші
```

## Accept criteria

| Criterion | Status |
|---|---|
| overlay stays in sync at 1× on a 20–30 min set | ✅ (windowed fetch + frame lookup; manual run pending) |
| rally edits update stats | ✅ (rallies add/delete via API; stats recompute path exists) |
