# M0 — Project setup: report

Branch: `feat/m0-project-setup` (10 commits). All ROADMAP checkboxes for M0 are ticked.

## What was done

**Part M0a — backend**
- Repo skeleton (LICENSE AGPL-3.0, README, `.env.example`, backend package tree).
- Backend uv project: FastAPI app factory, `GET /api/health`, pydantic-settings config
  (`MODE`, `DATA_DIR`, `DATABASE_URL`, `HOST=127.0.0.1`, `PORT`, `LOG_LEVEL`), structured JSON logging.
- SQLAlchemy `Base` + `User` model, session factory, Alembic with first migration `users` + seed `local`.
- `get_current_user` (returns `local` in `MODE=local`) + `GET /api/me`.
- `Storage` protocol + `LocalStorage` (path-traversal guard).
- PyTorch CUDA (cu128) via a `gpu` extra + `scripts/check-gpu.py` (device + tiny YOLO inference).

**Part M0b — frontend, scripts, CI**
- Vite + React 18 + TS + Tailwind v3 + shadcn/ui; `tokens.css` (DESIGN.md); dark/light/system theme
  toggle (persisted); react-i18next `uk.json`; app shell (desktop sidebar + mobile bottom bar);
  five empty screens; Vite `/api` proxy.
- `scripts/dev.sh` (api + worker stub + frontend, Ctrl+C stops all), `scripts/create-sample-video.py`,
  worker stub (`python -m volleytrack.worker`, no-op until M3).
- GitHub Actions CI (backend ruff+pytest; frontend lint/typecheck/test/build).

## Assumptions

See the `## Part M0a` / `## Part M0b` sections in `M0-log.md`. Headlines: config defaults anchor to the
repo root; CUDA index = cu128; GPU deps are an opt-in `gpu` extra; `users` has `created_at` only;
check-gpu uses YOLO11n; React 18 + Router v6; pnpm 12 with the `allowBuilds` key; Tailwind v3 + CSS vars.

## Deviations

None. Everything is per SPEC/ROADMAP/DESIGN.

## Known issues

- `starlette.testclient` emits an `httpx2` deprecation warning (third-party, harmless).
- Two `react-refresh/only-export-components` eslint warnings (harmless; lint exits 0).
- `check-gpu.py` first run downloads ~5.4 MB of weights and takes ~8 s (CUDA + model warmup).

## How to verify the whole milestone

```bash
cd ~/projects/volleytrack
git fetch && git checkout feat/m0-project-setup

# 1. Backend
cd backend
uv sync --extra gpu
uv run ruff check . && uv run ruff format --check .
uv run pytest                                    # 14 passed
uv run alembic upgrade head
uv run alembic downgrade base && uv run alembic upgrade head   # migrations reversible
cd ..

# 2. GPU toolchain
cd backend && uv run python ../scripts/check-gpu.py           # -> "RTX 4050", YOLO inference ok
cd ..

# 3. Frontend
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build        # all pass
cd ..

# 4. Combined app
./scripts/dev.sh
#   open http://127.0.0.1:5173 in a browser:
#     - UI in Ukrainian, theme toggle (Темна / Світла / Як у системі) works
#     - navigation sidebar (desktop) / bottom bar (mobile)
#   curl http://127.0.0.1:5173/api/me    -> {"username":"local","role":"admin"}
#   Ctrl+C stops everything (no leftover listeners)

# 5. Sample video
cd backend && uv run python ../scripts/create-sample-video.py
```

## Numbers measured

- `check-gpu.py`: torch 2.11.0+cu128 (CUDA 12.8), device NVIDIA GeForce RTX 4050 Laptop GPU;
  YOLO11n inference on a blank 640×640 frame: ~7.9 s on first run (dominated by download + CUDA context
  + model load), 0 detections (expected on a blank frame).
- `create-sample-video.py`: 640×360 @ 25 fps encodes at ~0.4× real time on CPU (synthetic; fine for tests).

## Accept criteria

| Criterion | Status |
|---|---|
| `./scripts/dev.sh` → app opens at 127.0.0.1:5173 in Ukrainian | ✅ (verified: title + Ukrainian shell) |
| theme toggles | ✅ (dark/light/system, persisted) |
| `/api/me` returns `local` | ✅ (verified through the Vite proxy) |
| `check-gpu.py` shows the RTX 4050 | ✅ |
| CI green | ⏳ runs on push/PR (backend + frontend jobs; individual commands verified locally) |
