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
