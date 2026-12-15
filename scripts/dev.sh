#!/usr/bin/env bash
# VolleyTrack dev launcher: API + worker stub + frontend. Ctrl+C stops everything.
# DE: Dev-Starter: API + Worker-Stub + Frontend. Strg+C beendet alles.
set -uo pipefail

cd "$(dirname "$0")/.."

# Ensure the DB exists and the local user is seeded before the API starts.
(cd backend && uv run alembic upgrade head)

# Warn if the GPU/CV toolchain is missing (the worker needs ultralytics).
if ! (cd backend && ./.venv/bin/python -c "import ultralytics" 2>/dev/null); then
  echo "WARNING: ultralytics is not installed; run 'cd backend && uv sync --extra gpu'" >&2
fi

API_PID=""
WORKER_PID=""
FRONTEND_PID=""

cleanup() {
  for pid in "$API_PID" "$WORKER_PID" "$FRONTEND_PID"; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  done
}
trap cleanup INT TERM EXIT

# `exec` replaces the subshell so $! is the real server process (clean Ctrl+C).
# Watch only src/: watching backend/ includes .venv (torch, ultralytics) and burns CPU.
(cd backend && exec ./.venv/bin/uvicorn volleytrack.main:app --reload --reload-dir src --host 127.0.0.1 --port 8000) &
API_PID=$!

(cd backend && exec ./.venv/bin/python -m volleytrack.worker) &
WORKER_PID=$!

(cd frontend && exec ./node_modules/.bin/vite) &
FRONTEND_PID=$!

echo "API       http://127.0.0.1:8000"
echo "Frontend  http://127.0.0.1:5173"
echo "Ctrl+C to stop."

wait
