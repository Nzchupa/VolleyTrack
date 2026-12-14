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
