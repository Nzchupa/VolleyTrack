# VolleyTrack

VolleyTrack turns recorded volleyball match/training videos into player and team statistics:
heatmaps, distance and speed, zone occupancy, serve formations, rallies, and cross-match comparisons.

v1 runs **locally on the owner's laptop** (WSL2 Ubuntu, NVIDIA RTX 4050), single user, with an optional app password.
Players are identified by **team + jersey number only** — no personal names are stored.

The codebase is already **multi-user ready** (owner-scoped everywhere) because v2 adds accounts.

- Behaviour: [`docs/SPEC.md`](docs/SPEC.md) (source of truth)
- Scope and order: [`docs/ROADMAP.md`](docs/ROADMAP.md)
- Visual design: [`docs/DESIGN.md`](docs/DESIGN.md)
- Decisions: [`docs/DECISIONS.md`](docs/DECISIONS.md)

**Українською:** інструкція є в самій програмі, сторінка «Довідка». Там само кнопка «Відкрити демо-матч»:
короткий намальований матч, на якому можна спробувати все без власного відео й без відеокарти.

## Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, SQLite |
| CV | ultralytics (detection), supervision ByteTrack (tracking), OpenCV, NumPy, SciPy, PyAV |
| Frontend | Vite + React 18 + TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, Recharts |
| Data | Parquet (pyarrow) for per-frame data, JSON for small artefacts |

## Run (backend)

One-time environment setup is in [`docs/SETUP.md`](docs/SETUP.md) (WSL2 + CUDA driver + uv + Node).

```bash
cd backend
uv sync --extra gpu        # install core deps + dev tools + PyTorch CUDA
uv run alembic upgrade head
uv run uvicorn volleytrack.main:app --reload --host 127.0.0.1 --port 8000
```

- `GET http://127.0.0.1:8000/api/health` → `{"status": "ok"}`
- `GET http://127.0.0.1:8000/api/me` → the local user (`local`)

Verify the GPU toolchain:

```bash
uv run python ../scripts/check-gpu.py
```

On Windows the whole app (API, worker, frontend) starts with a double click on
[`scripts/windows/start.bat`](scripts/windows/start.bat) and stops with `stop.bat`;
see [`docs/SETUP.md`](docs/SETUP.md) §6 for the desktop shortcut.
A forgotten app password (optional, set in the settings) is removed by `reset-password.bat`.

Checks:

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

The frontend and the combined `scripts/dev.sh` launcher arrive in milestone M0 part b.
