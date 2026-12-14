# M0 — Project setup: log

## Part M0a

Branch: `feat/m0-project-setup`. Six commits, one per ROADMAP task. Checks green at every commit.

### What was done

1. **Repo skeleton** — `LICENSE` (AGPL-3.0 full text), `README.md` (what + how to run), `.env.example`,
   and the backend package tree (`backend/src/volleytrack/{api,core,db,services,worker,cv}`) plus
   `backend/tests/{unit,integration}`. `frontend/` is left to M0b.
2. **Backend uv project** — `backend/pyproject.toml` (package `volleytrack`, src layout), FastAPI app
   factory (`create_app`) in `main.py`, `GET /api/health`, config via pydantic-settings (`MODE`,
   `DATA_DIR`, `DATABASE_URL`, `HOST=127.0.0.1`, `PORT`, `LOG_LEVEL`), structured JSON logging
   (`core/logging.py`).
3. **SQLAlchemy + Alembic** — `Base` + `User` model (`db/models.py`), session factory (`db/session.py`),
   `alembic.ini`, migrations env, first migration `f2618479268f` creating `users` + seeding `local`
   (role `admin`).
4. **`get_current_user` + `/api/me`** — `core/auth.py` dependency returns `local` in `MODE=local`
   (500 with a clear message if missing; 501 in future server mode); `GET /api/me` returns id/username/role.
5. **`Storage`** — `core/storage.py` with `Storage` protocol and `LocalStorage` (`save`, `open`,
   `path_for`, `delete_tree`, `exists`), keys confined to the storage root (path-traversal guard).
6. **PyTorch CUDA + check-gpu** — `gpu` extra pinning `torch`/`torchvision` to the PyTorch `cu128`
   index; `scripts/check-gpu.py` prints the CUDA device and runs a tiny YOLO11n inference.

### Assumptions

- **Config defaults are anchored to the repo root.** `DATA_DIR`/`DATABASE_URL` defaults are derived
  from the config file location (not the cwd), and `.env` is read from `<repo>/.env`, so commands work
  from `backend/` or anywhere else. SPEC §4.2 places `data/` at the repo root.
- **CUDA index = cu128.** ROADMAP says "cu12x"; cu128 is chosen because the driver (581.29) supports it
  and it resolves the current torch (2.11.0+cu128).
- **GPU deps are an optional extra (`uv sync --extra gpu`).** Dev tools (ruff/pytest/httpx) are a
  default group, so a plain `uv sync` still runs all checks and CI won't have to pull CUDA wheels.
- **`users` has `created_at` only** (no `updated_at`), matching SPEC §4.1 which lists only `created_at`.
- **`check-gpu.py` uses YOLO11 nano** (`yolo11n.pt`), downloaded once into `data/models/` (gitignored);
  a blank frame yields 0 detections — the point is to prove the GPU forward pass works.

### Known issues

- `starlette.testclient` emits a deprecation warning ("install httpx2") when importing `TestClient`.
  Harmless and third-party; revisit if FastAPI ships a replacement.
- `check-gpu.py` first run downloads ~5.4 MB and takes ~8 s (CUDA context + model warmup).

### How to check this part

```bash
cd backend
uv sync --extra gpu                # core + dev tools + torch CUDA + ultralytics
uv run ruff check . && uv run ruff format --check .
uv run pytest                      # 14 tests, no GPU/network needed
uv run alembic upgrade head        # creates data/app.db and seeds 'local'
uv run uvicorn volleytrack.main:app --reload --host 127.0.0.1 --port 8000
#   curl http://127.0.0.1:8000/api/health  -> {"status":"ok","version":"0.1.0"}
#   curl http://127.0.0.1:8000/api/me      -> {"id":"…","username":"local","role":"admin"}
uv run python ../scripts/check-gpu.py      # RTX 4050 + tiny YOLO inference
```

## Part M0b

Same branch (`feat/m0-project-setup`). Three commits, one per ROADMAP task.

### What was done

1. **Frontend** — Vite + React 18 + TypeScript + Tailwind v3 + shadcn/ui (Button). `tokens.css`
   (DESIGN.md §1, dark default + light via `data-theme`). Theme toggle `dark/light/system` persisted in
   localStorage; `react-i18next` with `uk.json`; app shell with desktop sidebar + mobile bottom bar;
   five empty screens (`/`, `/teams`, `/compare`, `/queue`, `/settings`); Vite `/api` proxy.
   Tests: `App.test.tsx` renders the Ukrainian shell (with a jsdom `matchMedia`/`localStorage` stub).
2. **Scripts** — `scripts/dev.sh` (alembic upgrade → api + worker stub + frontend, Ctrl+C stops all);
   `scripts/create-sample-video.py` (moving rectangles on a court → H.264 MP4 via ffmpeg, stdlib-only);
   `backend/src/volleytrack/worker/__main__.py` (no-op stub until M3).
3. **CI** — `.github/workflows/ci.yml`: backend (uv sync --locked → ruff + pytest, no CUDA) and
   frontend (pnpm install --frozen-lockfile → lint/typecheck/test/build).

### Assumptions

- **React 18 / React Router v6** (per CLAUDE.md §2), not React 19 / Router v7.
- **pnpm 12.29.0** pinned via `packageManager` (matches the owner's env); pnpm 12 reads the
  `allowBuilds` key from `pnpm-workspace.yaml` (not `onlyBuiltDependencies`), so esbuild is approved there.
- **Tailwind v3 + CSS variables** for a stable non-interactive shadcn setup; shadcn semantic colours
  (primary/background/destructive/…) map to the DESIGN tokens in `tailwind.config.ts`.
- **Theme** = `data-theme` on `<html>`; `system` resolves via `prefers-color-scheme`.
- **create-sample-video.py** is stdlib + ffmpeg only (no numpy/opencv), so it runs on the core venv.
- **CI Node 22** (LTS), matching pnpm 12's requirements.

### Known issues

- Two `react-refresh/only-export-components` warnings (theme.tsx mixes a Provider+hook; button.tsx
  exports `buttonVariants`). Harmless — lint passes.
- react-router v6 prints future-flag warnings in tests.

### How to check this part

```bash
cd frontend && pnpm install
pnpm lint && pnpm typecheck && pnpm test && pnpm build

./scripts/dev.sh                 # starts api + worker + frontend; Ctrl+C stops all
#   open http://127.0.0.1:5173  -> Ukrainian shell, theme toggle works
#   curl http://127.0.0.1:5173/api/me  -> {"username":"local",...}

cd backend && uv run python ../scripts/create-sample-video.py   # -> data/samples/sample.mp4
```
