# M0 — Project setup: plan

Milestone M0 sets up the repository skeleton, the backend project (FastAPI + SQLAlchemy + Alembic),
the local single-user auth dependency, the `Storage` abstraction, and the GPU/CUDA toolchain. Frontend,
dev scripts and CI are a separate part (M0b).

Branch: `feat/m0-project-setup`. PR is opened only after M0b.

## Part M0a — backend (this session)

Tasks (from `docs/ROADMAP.md`, ticked as each is finished):

1. **Repo skeleton** — directory layout per CLAUDE.md §3 (backend tree now, frontend in M0b),
   AGPL-3.0 `LICENSE`, `README.md` (what it is + how to run), `.env.example`.
   - Files: `LICENSE`, `README.md`, `.env.example`, `backend/src/volleytrack/{api,core,db,services,worker,cv}/`,
     `backend/tests/`.
   - Risk: none.
2. **Backend uv project** — `pyproject.toml` (package `volleytrack`, src layout), FastAPI app factory,
   `GET /api/health`, config via pydantic-settings (`MODE`, `DATA_DIR`, `DATABASE_URL`, `HOST=127.0.0.1`,
   `PORT`, `LOG_LEVEL`), structured (JSON) logging.
   - Files: `backend/pyproject.toml`, `backend/src/volleytrack/__init__.py`,
     `core/config.py`, `core/logging.py`, `api/__init__.py`, `api/router.py`, `api/health.py`, `main.py`.
   - Tests: `backend/tests/unit/test_config.py`, `backend/tests/integration/test_health.py`.
   - Risk: none.
3. **SQLAlchemy + Alembic** — `Base` + `User` model, session factory, `alembic.ini`,
   migrations env, first migration creating `users` + seeding `local` (role `admin`).
   - Files: `backend/alembic.ini`, `db/__init__.py`, `db/models.py`, `db/session.py`,
     `db/migrations/{env.py,script.py.mako,versions/*_create_users.py}`.
   - Tests: migration applies cleanly on a temp DB and seeds `local`.
   - Risk: migration ↔ model drift (mitigate: keep the `users` DDL in sync with SPEC §4.1).
4. **`get_current_user`** — FastAPI dependency returning the `local` user in `MODE=local`;
   `GET /api/me`.
   - Files: `core/auth.py`, `api/me.py`, wire into `api/router.py`.
   - Tests: `/api/me` returns `local` with the DB overridden in tests.
   - Risk: none.
5. **`Storage` protocol + `LocalStorage`** — `save`, `open`, `path_for`, `delete_tree`, `exists`;
   paths confined to the storage root.
   - Files: `core/storage.py`.
   - Tests: `backend/tests/unit/test_storage.py`.
   - Risk: path-traversal outside root (mitigate: resolve + assert within root).
6. **PyTorch CUDA + check-gpu** — `gpu` extra in `pyproject.toml` pinning `torch`/`torchvision` to the
   PyTorch CUDA (cu12x) index; `scripts/check-gpu.py` prints the device and runs a tiny YOLO inference.
   - Files: `backend/pyproject.toml` (extra + index + sources), `scripts/check-gpu.py`.
   - Risk: large CUDA wheel download; exact index version (cu128 chosen). Script is manual, not part of
     the default test run.

## Part M0b — frontend, scripts, CI (next session)

7. Frontend Vite + React + TS + Tailwind + shadcn/ui; `tokens.css` from DESIGN.md; dark/light toggle;
   react-i18next `uk.json`; app shell + navigation; empty pages; `/api` proxy.
8. `scripts/dev.sh` (api + worker stub + frontend), `scripts/create-sample-video.py`.
9. GitHub Actions CI (ruff, pytest, pnpm lint/typecheck/test/build).
10. `docs/progress/M0-report.md`, open PR to `main`.

## Verification for M0a

```
cd backend && uv sync --extra gpu        # install core + dev + GPU
uv run ruff check . && uv run ruff format --check .
uv run pytest
uv run alembic upgrade head && uv run alembic downgrade base && uv run alembic upgrade head
uv run python ../scripts/check-gpu.py    # needs RTX 4050 + network for yolo11n.pt
```
