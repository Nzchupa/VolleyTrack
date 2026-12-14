# M5 — Calibration screen: log

## Part M5a

Branch: `feat/m5-calibration` (from `main`, which includes M0–M4).

### What was done

1. **Calibration screen** — route `/events/:eventId/videos/:videoId/calibrate` (linked from the Відео
   tab). Frame picker (slider over `duration_s × fps`), a zoomable/pannable `FrameCanvas` showing
   `/videos/{id}/frame?idx=` with click-to-place, the 10-point catalog (chips), and a `CourtDiagram`
   mini court canvas showing the catalog + placed points.
   - Files: `pages/CalibrationPage.tsx`, `features/calibration/{FrameCanvas,CourtDiagram}.tsx`,
     `lib/court.ts` (court geometry mirror), plus a `videosApi.get` helper.

### Assumptions

- Placement is "select a catalog point, then click the frame" (a simpler equivalent of SPEC's
  "click then name"); placing a point clears the selection for the next one.
- The frame canvas lettersboxes on black (`#000`), per DESIGN.md §5's video-player convention.
- Zoom/pan is manual (wheel + drag) in CSS-pixel space; points are stored in image pixel coordinates.

### Known issues

- The frame canvas background is hardcoded black (video letterbox, not a theme colour).

### How to check this part

```bash
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass
# with the backend running: open a video → Калібрувати → pick a frame, place ≥ 4 points
```

## Part M5b

Same branch (`feat/m5-calibration`). One commit.

### What was done

1. **Live preview + save/copy** — the calibration page calls `POST /calibration/preview` once ≥ 4
   points are placed, draws the projected court lines on the frame, and shows the reprojection error
   (warned above 8 px). Added a near-side team selector, `PUT /calibration` save, and copy-from a
   previous video (`POST /calibration/copy-from/{other}`).
2. **Eyedropper** — a dialog to pick a team colour from a video frame (select video + frame, click to
   sample the pixel), wired into the Команди colour field.

### Assumptions

- Preview uses the stored proxy `video.width`/`height`; the frame canvas draws lines in image px.
- The eyedropper samples the top-left pixel under the cursor (nearest-neighbour, no averaging).

### Known issues

- The frame canvas letterboxes on black (`#000`) — video letterbox, not a theme colour.

### How to check this part

```bash
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # all pass
# manual: place ≥ 4 points → lines overlay + error appear → save; pick a colour from a frame in Команди
```
