# M5 — Calibration screen: plan

Milestone M5 builds the calibration UI (SPEC §9.3) on top of the M3b calibration endpoints. Branch:
`feat/m5-calibration` (from `main`, which includes M0–M4).

## Part M5a — frame picker and point placement (this session)

1. **Calibration screen** — route from the Відео tab ("Калібрувати"); frame picker (slider over the
   proxy frame index), zoom/pan canvas showing `/videos/{id}/frame?idx=`, click-to-place a selected
   catalog point, and a mini court diagram showing the catalog + placed points.
   - Files: `frontend/src/pages/CalibrationPage.tsx`, `frontend/src/features/calibration/`
     (court canvas + catalog), `frontend/src/lib/court.ts` (court geometry/rendering helpers),
     `frontend/src/app/App.tsx` (route), `frontend/src/pages/EventPage.tsx` ("Калібрувати" link).

## Part M5b — live preview, copy, save, eyedropper (next session)

2. Live preview (projected lines via `POST /calibration/preview`, reprojection error), near-side team,
   copy-from-previous-video, save (`PUT /calibration`), and the colour eyedropper (Команди + calibration).

## Risks / notes

- Canvas rendering must read colours from CSS variables (`getComputedStyle`) and redraw on theme change.
- Zoom/pan is manual (wheel + drag); points are stored in image pixel coordinates.
- Court geometry constants (9×18 m, net y=9) are duplicated in `lib/court.ts` (mirror of backend).

## Verification for M5a

```
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
