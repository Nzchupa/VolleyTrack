#!/usr/bin/env bash
# API smoke test over HTTP: upload → calibrate → process → export (SPEC M3 Accept).
# DE: API-Smoke-Test über HTTP: Upload → Kalibrierung → Verarbeitung → Export.
set -euo pipefail
cd "$(dirname "$0")/.."

(cd backend && uv run alembic upgrade head)

API_PID=""
WORKER_PID=""
cleanup() {
  [ -n "$API_PID" ] && kill "$API_PID" 2>/dev/null || true
  [ -n "$WORKER_PID" ] && kill "$WORKER_PID" 2>/dev/null || true
}
trap cleanup EXIT

(cd backend && exec ./.venv/bin/uvicorn volleytrack.main:app --host 127.0.0.1 --port 8000) &
API_PID=$!
(cd backend && exec ./.venv/bin/python -m volleytrack.worker) &
WORKER_PID=$!

for _ in $(seq 1 30); do
  curl -sf http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 1
done

BASE=http://127.0.0.1:8000/api
[ -f data/samples/sample.mp4 ] || (cd backend && uv run python ../scripts/create-sample-video.py)

event_id=$(curl -sf -X POST "$BASE/events" -H 'Content-Type: application/json' \
  -d '{"title":"smoke","kind":"training"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
video_id=$(curl -sf -X POST "$BASE/events/$event_id/videos" \
  -F "file=@data/samples/sample.mp4" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# Wait for the proxy job, then calibrate with the whole frame as the court.
for _ in $(seq 1 60); do
  status=$(curl -sf "$BASE/videos/$video_id" | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])')
  [ "$status" = "proxy_ready" ] && break
  sleep 1
done

curl -sf -X PUT "$BASE/videos/$video_id/calibration" -H 'Content-Type: application/json' \
  -d '{"frame_idx":0,"width":1280,"height":720,"points":{"corner_bl":[0,720],"corner_br":[1280,720],"corner_tl":[0,0],"corner_tr":[1280,0]}}'

curl -sf -X POST "$BASE/videos/$video_id/process" -H 'Content-Type: application/json' -d '{"preset":"fast"}'

# Wait for the stats job to finish.
for _ in $(seq 1 120); do
  status=$(curl -sf "$BASE/videos/$video_id" | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])')
  [ "$status" = "processed" ] && break
  sleep 1
done

curl -sf -o /tmp/volleytrack-event.xlsx "$BASE/events/$event_id/export.xlsx"
echo "smoke OK: event=$event_id video=$video_id"
