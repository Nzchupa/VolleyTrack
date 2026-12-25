#!/usr/bin/env bash
# WSL-side helper for the Windows launcher (start.bat / stop.bat).
# DE: WSL-seitiger Helfer für den Windows-Starter (start.bat / stop.bat).
#
# Usage / DE: Aufruf:
#   vt-wsl.sh setup     install deps if they changed, apply migrations
#   vt-wsl.sh api|worker|frontend   run one service in the foreground
#   vt-wsl.sh wait      block until API and frontend answer (max ~120 s)
#   vt-wsl.sh status    exit 0 if API and worker run; a half-running app is stopped first
#   vt-wsl.sh stop      stop all three services
#   vt-wsl.sh reset-password   remove a forgotten password of the app

# Non-interactive WSL shells don't read ~/.bashrc, so uv (~/.local/bin) and Node (nvm)
# are not on PATH. Load them explicitly. nvm.sh breaks under `set -u`, so source it first.
# DE: Nicht-interaktive WSL-Shells lesen ~/.bashrc nicht; uv und Node (nvm) daher explizit laden.
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
if ! command -v node >/dev/null 2>&1 && [ -s "$NVM_DIR/nvm.sh" ]; then
  # shellcheck disable=SC1091
  . "$NVM_DIR/nvm.sh"
fi

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUN_DIR="$REPO/data/run"
API_URL="http://127.0.0.1:8000/api/health"
FRONTEND_URL="http://127.0.0.1:5173/"

log() { printf '\033[32m[VolleyTrack]\033[0m %s\n' "$*"; }
err() { printf '\033[31m[VolleyTrack] %s\033[0m\n' "$*" >&2; }

url_ok() {
  if command -v curl >/dev/null 2>&1; then
    curl -fs -o /dev/null --max-time 2 "$1"
  else
    python3 -c "import sys,urllib.request; urllib.request.urlopen(sys.argv[1], timeout=2)" \
      "$1" >/dev/null 2>&1
  fi
}

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    err "'$1' not found in WSL. See docs/SETUP.md ($2)."
    exit 1
  fi
}

deps_hash() { cat "$@" 2>/dev/null | sha256sum | cut -d' ' -f1; }

cmd_setup() {
  need uv "section 2, uv"
  need node "section 2, nvm"
  need pnpm "section 2, corepack enable"
  mkdir -p "$RUN_DIR"

  # Backend: the gpu extra (torch, ultralytics) is required for detection, the cloud
  # extra (Modal SDK) for the cloud preset. A plain `uv sync` removes both, so also
  # check that the packages are really there.
  # DE: Das gpu-Extra ist für die Detektion nötig; ein einfaches `uv sync` entfernt es,
  # DE: daher zusätzlich prüfen, ob die Pakete wirklich installiert sind.
  cd "$REPO/backend" || exit 1
  local want have gpu_ok=1
  want="$(deps_hash pyproject.toml uv.lock)"
  have="$(cat .venv/.vt-deps-hash 2>/dev/null || true)"
  if [ -x .venv/bin/python ]; then
    .venv/bin/python -c "import importlib.util as u, sys; \
sys.exit(0 if u.find_spec('torch') and u.find_spec('ultralytics') and u.find_spec('modal') else 1)" || gpu_ok=0
  else
    gpu_ok=0
  fi
  if [ "$want" != "$have" ] || [ "$gpu_ok" = 0 ]; then
    log "Installing backend dependencies (uv sync --extra gpu --extra cloud) ..."
    uv sync --extra gpu --extra cloud || { err "uv sync failed."; exit 1; }
    echo "$want" > .venv/.vt-deps-hash
    # `uv sync` removes the optional TensorRT; the app also works without it.
    # DE: `uv sync` entfernt das optionale TensorRT; die App läuft auch ohne.
    if [ -e "$REPO/data/tensorrt.enabled" ]; then
      "$REPO/scripts/setup-tensorrt.sh" || err "TensorRT could not be installed; using PyTorch."
    fi
  else
    log "Backend dependencies up to date."
  fi

  log "Applying database migrations ..."
  .venv/bin/alembic upgrade head || { err "alembic upgrade failed."; exit 1; }

  # Frontend
  # DE: Frontend
  cd "$REPO/frontend" || exit 1
  want="$(deps_hash package.json pnpm-lock.yaml)"
  have="$(cat node_modules/.vt-deps-hash 2>/dev/null || true)"
  if [ "$want" != "$have" ] || [ ! -x node_modules/.bin/vite ]; then
    log "Installing frontend dependencies (pnpm install) ..."
    pnpm install --frozen-lockfile || { err "pnpm install failed."; exit 1; }
    echo "$want" > node_modules/.vt-deps-hash
  else
    log "Frontend dependencies up to date."
  fi
}

# Runs one service in the foreground of its terminal tab. The inner `bash -c` writes its own
# PID and then `exec`s, so the pidfile holds the real server PID for `stop`, and Ctrl+C in the
# tab still reaches the server directly.
# DE: Startet einen Dienst im Vordergrund seines Tabs. Das innere `bash -c` schreibt seine PID
# DE: und ersetzt sich per `exec`, damit die PID-Datei die echte Server-PID enthält.
run_service() {
  local name="$1" dir="$2"
  shift 2
  mkdir -p "$RUN_DIR"
  cd "$REPO/$dir" || exit 1
  log "Starting $name ..."
  bash -c 'echo $$ > "$0"; exec "$@"' "$RUN_DIR/$name.pid" "$@"
  local code=$?
  rm -f "$RUN_DIR/$name.pid"
  echo
  if [ "$code" -ne 0 ] && [ "$code" -ne 130 ] && [ "$code" -ne 143 ]; then
    err "$name exited with code $code (see the log above)."
  else
    log "$name stopped."
  fi
  read -r -p "Press Enter to close this tab ... " _ || true
}

cmd_wait() {
  local i
  for i in $(seq 1 120); do
    if url_ok "$API_URL" && url_ok "$FRONTEND_URL"; then
      log "API and frontend are up."
      return 0
    fi
    [ $((i % 10)) -eq 0 ] && log "Still waiting ($i s) ..."
    sleep 1
  done
  err "Timed out after 120 s. Check the API / Frontend tabs for errors."
  return 1
}

worker_alive() { pgrep -f "python -m volleytrack.worker" >/dev/null 2>&1; }

# Start again from scratch when only one of the two is left: a dead worker leaves jobs
# queued forever, and a second worker cannot run next to a living one.
# DE: Komplett neu starten, wenn nur einer der beiden läuft: ohne Worker bleiben Jobs in der
# DE: Warteschlange, und ein zweiter Worker läuft nicht neben einem lebenden.
cmd_status() {
  local api=1 i
  url_ok "$API_URL" && api=0
  if [ "$api" = 0 ] && worker_alive; then return 0; fi
  if [ "$api" = 0 ] || worker_alive; then
    log "Only a part of VolleyTrack is running; restarting it ..."
    cmd_stop
    for i in $(seq 1 10); do
      url_ok "$API_URL" || worker_alive || break
      sleep 1
    done
  fi
  return 1
}

cmd_stop() {
  local name pid stopped=0
  for name in api worker frontend; do
    pid="$(cat "$RUN_DIR/$name.pid" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null && stopped=1 && log "Stopped $name (pid $pid)."
    fi
    rm -f "$RUN_DIR/$name.pid"
  done
  # Fallback for processes started another way (e.g. scripts/dev.sh), matched by command line.
  # DE: Rückfall für anders gestartete Prozesse (z. B. scripts/dev.sh), per Kommandozeile.
  pkill -TERM -f "uvicorn volleytrack.main:app" && stopped=1
  pkill -TERM -f "python -m volleytrack.worker" && stopped=1
  pkill -TERM -f "$REPO/frontend/node_modules/.*vite" && stopped=1
  if [ "$stopped" = 1 ]; then log "VolleyTrack stopped."; else log "Nothing was running."; fi
}

case "${1:-}" in
  setup) cmd_setup ;;
  api)
    # No --reload here: this launcher is for using the app. The reload watcher
    # watches backend/ incl. .venv (torch, ultralytics); seen at ~67 % CPU while idle on WSL.
    run_service api backend \
      .venv/bin/uvicorn volleytrack.main:app --host 127.0.0.1 --port 8000 ;;
  worker) run_service worker backend .venv/bin/python -m volleytrack.worker ;;
  frontend) need node "section 2, nvm"; run_service frontend frontend node_modules/.bin/vite ;;
  wait) cmd_wait ;;
  status) cmd_status ;;
  stop) cmd_stop ;;
  reset-password)
    cd "$REPO/backend" || exit 1
    .venv/bin/python -m volleytrack.reset_password ;;
  *) echo "usage: $0 {setup|api|worker|frontend|wait|status|stop|reset-password}" >&2; exit 2 ;;
esac
