# CLAUDE.md — VolleyTrack

Rules for Claude Code working in this repository. Read this file fully at the start of every session,
then read `docs/SPEC.md`, `docs/ROADMAP.md`, `docs/DESIGN.md` and `docs/DECISIONS.md`.

## 1. What this project is

VolleyTrack is a web app that tracks volleyball players in **recorded** match/training videos and turns
the tracks into statistics: heatmaps, distance and speed, zone occupancy, serve formations, rallies,
and comparisons across matches.

- v1 runs **locally on the owner's laptop** (WSL2 Ubuntu, RTX 4050), single user, optional app password (D69).
- The code must already be **multi-user ready** (see §5) because v2 adds accounts for testers.
- UI language: **Ukrainian** (German comes in v2). All UI strings go through i18n.
- Players are identified **by team + jersey number only**. No personal names are stored anywhere.

`docs/SPEC.md` is the source of truth for behaviour. `docs/ROADMAP.md` is the source of truth for scope
and order. Do not build features from a later milestone or version.

## 2. Tech stack (fixed — do not swap without asking)

| Layer | Choice |
|---|---|
| Env | WSL2 Ubuntu 24.04, NVIDIA driver on Windows side, CUDA via WSL |
| Python | 3.12, **uv** for deps/venv, **ruff** (lint+format), **pytest**, mypy-light (optional) |
| API | **FastAPI**, Pydantic v2, pydantic-settings, Uvicorn |
| DB | **SQLite** via **SQLAlchemy 2.x** (typed ORM) + **Alembic** migrations |
| Worker | separate Python process polling the `jobs` table |
| CV | **ultralytics** (person detection + pose keypoints, D30), **supervision** ByteTrack (tracking), OpenCV, NumPy, SciPy (Savitzky–Golay), PyAV / ffmpeg + ffprobe |
| Data files | Parquet via **pyarrow** (per-frame data), JSON for small artefacts |
| Excel | **openpyxl** |
| Frontend | **Vite + React 18 + TypeScript**, **pnpm**, Tailwind CSS, **shadcn/ui**, **TanStack Query**, React Router, **react-i18next**, **Recharts** (charts), Canvas 2D for court/overlay, **Vitest** + Testing Library |
| Licence | Repo is public, **AGPL-3.0** (because of ultralytics) |

## 3. Repository layout

```
volleytrack/
├─ CLAUDE.md
├─ LICENSE                      AGPL-3.0
├─ README.md
├─ .env.example
├─ docs/                        SPEC, ROADMAP, DESIGN, DECISIONS, SETUP, progress/
├─ backend/
│  ├─ pyproject.toml            uv project (package name: volleytrack)
│  ├─ alembic.ini
│  ├─ src/volleytrack/
│  │  ├─ api/                   FastAPI routers (thin: validation + call services)
│  │  ├─ core/                  config, auth (get_current_user), storage, logging, errors
│  │  ├─ db/                    models, session, repositories (owner-scoped), migrations/
│  │  ├─ services/              business logic (events, videos, stats, export, edits)
│  │  ├─ worker/                job loop, Processor interface, LocalGPUProcessor
│  │  ├─ cv/                    PURE pipeline code — no FastAPI, no DB imports
│  │  │  ├─ ingest.py           ffprobe, proxy transcode
│  │  │  ├─ detect.py           Detector protocol + UltralyticsDetector + FakeDetector
│  │  │  ├─ track.py            ByteTrack wrapper
│  │  │  ├─ geometry.py         homography, court model, visible polygon
│  │  │  ├─ camera_motion.py
│  │  │  ├─ teams.py            jersey colour assignment
│  │  │  ├─ postprocess.py      filtering, interpolation, smoothing
│  │  │  ├─ rallies.py
│  │  │  ├─ stats.py
│  │  │  └─ cli.py              `vt` command (Typer)
│  │  └─ main.py                FastAPI app factory
│  └─ tests/                    unit/, integration/, fixtures/ (synthetic only)
├─ frontend/
│  ├─ package.json
│  └─ src/
│     ├─ app/                   router, providers, layout
│     ├─ pages/                 one folder per screen (see SPEC §9)
│     ├─ features/              court/, overlay/, heatmap/, timeline/, tracks/ …
│     ├─ components/ui/         shadcn components
│     ├─ lib/                   api client, query keys, formatters
│     ├─ i18n/                  uk.json (de.json later)
│     └─ styles/                tokens.css (from DESIGN.md)
├─ scripts/                     dev.sh, check-gpu.py, create-sample-video.py
├─ data/                        runtime data — in .gitignore, never commit
└─ .github/workflows/ci.yml
```

## 4. Commands

Backend (from `backend/`):
```
uv sync --extra gpu --extra cloud         # install (core + dev + CUDA/CV + Modal SDK)
uv run alembic upgrade head               # migrate
uv run uvicorn volleytrack.main:app --reload --host 127.0.0.1 --port 8000
uv run python -m volleytrack.worker       # worker
uv run vt --help                          # CV CLI
uv run ruff check . && uv run ruff format --check .
uv run pytest                             # fast tests (no GPU)
uv run pytest -m e2e                      # whole path on a drawn match (2-3 min, no GPU)
uv run pytest -m gpu                      # GPU/real-model tests, run manually
uv run modal deploy -m volleytrack.cloud.modal_app   # cloud preset (docs/CLOUD.md)
```
Frontend (from `frontend/`):
```
pnpm install
pnpm dev                                  # http://127.0.0.1:5173, proxies /api to :8000
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```
All together: `./scripts/dev.sh` (starts api, worker, frontend; Ctrl+C stops all).

## 5. Architecture rules (non-negotiable)

1. **Owner scoping everywhere.** Every user-owned table has `owner_id`. Every repository method takes
   the current user and filters by `owner_id`. Routers never query the DB directly.
2. **`get_current_user()`** is a FastAPI dependency. In v1 (`MODE=local`) it returns the single
   `local` user created by migration/seed. Never bypass it, even though there is one user.
3. **No static file serving of user media.** Videos, frames and exports are served only through
   endpoints that check ownership. Video streaming supports HTTP Range.
4. **Bind to 127.0.0.1 only** in v1. Never `0.0.0.0` (the optional password of D69 is not meant for a network).
5. **`cv/` is pure.** It takes paths + parameters, returns/writes files. No imports from `api`, `db`,
   `services`, `worker`. This lets it run from the CLI, the worker, or Modal later.
6. **Interfaces for future swaps**: `Detector`, `Processor`, `Storage`, `LLMProvider` (stub only in v1).
   Implement only what v1 needs behind them.
7. **Raw data is immutable.** Detections and raw tracks are never rewritten after the pass that made them.
   Manual corrections live in `track_edits` (an append-only log with undo) and are applied on read.
   Stats are derived and can always be recomputed.
8. **Long jobs are resumable.** Detection writes Parquet chunks with a checkpoint; a restarted job
   continues from the last complete chunk.
9. **IDs are UUID v4** (stored as TEXT in SQLite). Timestamps UTC, ISO 8601.
10. **Time comes from frame timestamps** (pts), never from `frame_index / nominal_fps`
    (phones record variable frame rate). The proxy is constant-fps to keep this simple downstream.
11. **i18n:** no hard-coded UI text. Keys in `frontend/src/i18n/uk.json`. Numbers/dates via `Intl` with `uk-UA`.
12. **Design tokens only.** No raw hex colours in components; use CSS variables from `tokens.css`.
13. **Secrets** only in `.env` (gitignored). `.env.example` lists every variable with a safe default.

## 6. Code style

- Comments and docstrings: **English first, then German** on the next line, prefixed `DE:`.
  Only comment the *why* and non-obvious parts; don't narrate trivial code.
  ```python
  # Smooth positions before differentiating, otherwise jitter inflates distance.
  # DE: Positionen vor dem Ableiten glätten, sonst bläht Rauschen die Distanz auf.
  ```
- Identifiers, commit messages, PR texts, log messages: **English**.
- Python: type hints everywhere, ruff default rules + `I`, `B`, `UP`; max line 100.
- TypeScript: `strict: true`; no `any` without a comment explaining why.
- Physical units in names: `distance_m`, `speed_mps`, `duration_s`, `x_m`, `frame_idx`, `t_s`.

## 7. Git workflow

- One branch per milestone: `feat/m<N>-<slug>` (e.g. `feat/m1-cv-core`), branched from `main`.
- **Conventional Commits**: `feat(cv): add ByteTrack pass`, `fix(api): …`, `test: …`, `docs: …`, `chore: …`.
- Commit after each finished ROADMAP task (small, green commits). Never commit `data/`, `*.pt`,
  videos, `.env`.
- After the last part of the milestone open a PR to `main` with `gh pr create` (title = milestone name,
  body = the milestone report). Do not merge it yourself.

## 8. How to work on a milestone (one part per session)

Each milestone in `docs/ROADMAP.md` is split into **parts** (`#### Part M<N>a`, `M<N>b`, …).
The owner starts one session per part ("Виконай M1a"). Do **exactly that part**, then stop.
All parts of a milestone share one branch and one PR.

**First part of a milestone** (`M<N>a`):
1. Check out a fresh branch from `main` (`feat/m<N>-…`).
2. Write `docs/progress/M<N>-plan.md`: all tasks of the milestone grouped by part, files you'll
   touch, risks. No approval needed — then start.

**Later parts** (`M<N>b`, `M<N>c`, …):
1. Check out the existing milestone branch and pull it. Read `docs/progress/M<N>-plan.md` and
   `docs/progress/M<N>-log.md` to see what earlier parts did. Do not redo finished tasks.

**Every part:**
3. For each task of the part: implement → add/extend tests → run all checks (§4) → tick the
   checkbox in `docs/ROADMAP.md` → commit. Every part leaves all checks green.
4. When something in SPEC is ambiguous, choose the option most consistent with SPEC + DECISIONS,
   implement it, and record it under **Assumptions** in `docs/progress/M<N>-log.md`. Keep going.
5. **Stop and ask the owner instead of deciding** when a choice would: add a heavy dependency not listed
   in §2, change the DB schema beyond SPEC, change scope/version of a feature, delete user data,
   or require paid services/accounts.
6. End the part by appending a section `## Part M<N>x` to `docs/progress/M<N>-log.md`: what was
   done, assumptions, known issues, how the owner can check this part (exact commands). Commit,
   push the branch, print a short summary and **stop**. Do not start the next part.

**Last part of a milestone** additionally:
7. Write `docs/progress/M<N>-report.md` (from the log): what was done, assumptions, deviations,
   known issues, **how the owner can verify the whole milestone manually** (exact commands + what to
   look at), numbers measured (e.g. processing fps), and check the milestone's **Accept** criteria.
   Then open the PR to `main` and **stop**. Do not start the next milestone.

## 9. Definition of Done (every task)

- Acceptance criteria from ROADMAP for that task are met.
- `ruff check`, `ruff format --check`, `pytest` pass; frontend `lint`, `typecheck`, `test`, `build` pass.
- New logic has tests. CV math is tested with **synthetic data** (generated tracks/videos), never with
  committed real videos.
- No TODOs without a linked note in the milestone report.
- UI work: checked at 375 px, 768 px and 1280 px widths, in dark and light theme.

## 10. Testing rules

- Default test run needs **no GPU, no network, no large files**. Use `FakeDetector` and
  `scripts/create-sample-video.py` (draws moving rectangles on a court image) for pipeline tests.
- Real-model tests are marked `@pytest.mark.gpu` and skipped by default.
- Real sample videos live in `data/samples/` (gitignored); the owner provides them.
  SportsMOT volleyball clips are the public benchmark (see `docs/SETUP.md`).

## 11. Never

- Never store player names or any personal data beyond team name + jersey number.
- Never send video or images to external services in v1, except the opt-in cloud preset (D39):
  the proxy goes to the owner's own Modal account and is deleted there after processing.
- Never expose the server beyond localhost in v1.
- Never silently change SPEC/ROADMAP scope; propose changes in the milestone report.
- Never rewrite raw detection/track files in place.
