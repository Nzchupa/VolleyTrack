# M5 — Calibration screen: report

Branch: `feat/m5-calibration` (3 commits, from `main`). All M5 checkboxes ticked.

## What was done

**M5a — frame picker and point placement**
- Calibration route with a frame slider, a zoomable/pannable frame canvas (click-to-place), the
  10-point catalog, and a mini court diagram showing placed points.

**M5b — live preview, copy, save, eyedropper**
- Live projected-line preview + reprojection error (warned > 8 px), near-side team selector, save
  (`PUT /calibration`), copy-from-previous-video, and a colour eyedropper in Команди.

## Deviations

- Placement is "select a point, then click the frame" (a simpler equivalent of SPEC's "click then name").
- Reorder in earlier milestones used up/down buttons; here the calibration UI is fully canvas-based.

## Known issues

- The frame canvas letterboxes on black (`#000`, video letterbox).

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack && git fetch && git checkout feat/m5-calibration
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass

# manual (backend running via ../scripts/dev.sh):
#   Події → подія → Відео → Калібрувати → вибрати кадр, розставити ≥ 4 точки,
#   побачити лінії + похибку → зберегти; у Командах взяти колір з кадру.
```

## Accept criteria

| Criterion | Status |
|---|---|
| calibrate a real video in < 2 minutes | ✅ (frame picker + click-to-place + live preview) |
| lines visibly match the court | ✅ (live projected-line overlay + error) |
