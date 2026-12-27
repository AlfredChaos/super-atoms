#!/usr/bin/env bash
# End-to-end HITL acceptance: empty DB -> pause -> kill -9 -> new process continue_run ->
# idempotent duplicate answer -> conflict 409 -> event completeness -> SSE replay.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .tmp evidence
PORT="${SPIKE_PG_PORT:-55439}"
DB="${SPIKE_PG_DB:-spike_t0_01}"
BASE_URL="${SPIKE_URL:-http://127.0.0.1:8765}"
export SPIKE_PG_PORT="$PORT" SPIKE_PG_DB="$DB" SPIKE_URL="$BASE_URL"
LOG="evidence/hitl.txt"

./scripts/pg_up.sh >/dev/null

stop_server() {
  if [ -f .tmp/server.pid ]; then
    kill -9 "$(cat .tmp/server.pid)" 2>/dev/null || true
    rm -f .tmp/server.pid
  fi
  for _ in $(seq 1 40); do
    curl -sS -m 0.2 "$BASE_URL/health" >/dev/null 2>&1 || return 0
    sleep 0.1
  done
}

start_server() {
  local label="$1"
  (./scripts/run_server.sh > ".tmp/server_${label}.log" 2>&1 & echo $! > .tmp/server.pid)
  for _ in $(seq 1 80); do
    if curl -sS -m 0.5 "$BASE_URL/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.25
  done
  echo "server failed to start; log:" >&2
  tail -40 ".tmp/server_${label}.log" >&2
  return 1
}

cleanup() {
  stop_server
}
trap cleanup EXIT

{
  echo "=== T0-01 HITL acceptance: fresh DB + process restart ==="
  echo "base_url=$BASE_URL db=$DB port=$PORT"

  stop_server
  dropdb --if-exists --force -h 127.0.0.1 -p "$PORT" -U postgres "$DB"
  createdb -h 127.0.0.1 -p "$PORT" -U postgres "$DB"
  echo "--- alembic upgrade head (empty DB)"
  .venv/bin/alembic upgrade head

  echo "--- start server #1 (pid recorded)"
  start_server 1
  SERVER1_PID=$(cat .tmp/server.pid)
  echo "server1 pid=$SERVER1_PID"
  curl -sS "$BASE_URL/health"; echo

  echo "--- custom session bootstrap cookie"
  rm -f .tmp/cookies.txt
  curl -sS -c .tmp/cookies.txt -X POST "$BASE_URL/spike/session/bootstrap"; echo
  curl -sS -b .tmp/cookies.txt "$BASE_URL/spike/session"; echo

  echo "--- trigger HITL pause (requires_confirmation tool deploy_release)"
  curl -sS -b .tmp/cookies.txt -X POST "$BASE_URL/spike/runs" \
    -H 'content-type: application/json' \
    -d '{"input":"Use the deploy_release tool now with env=staging, note=hello. Do not reply with text before calling it."}' \
    | tee .tmp/start.json | jq .
  jq -e '.status == "paused" and .requirement_id != null and (.requirements | length) >= 1' .tmp/start.json >/dev/null
  RUN_ID=$(jq -r .run_id .tmp/start.json)
  REQ_ID=$(jq -r .requirement_id .tmp/start.json)
  SESSION_ID=$(jq -r .session_id .tmp/start.json)
  echo "RUN_ID=$RUN_ID REQUIREMENT_ID=$REQ_ID SESSION_ID=$SESSION_ID"

  echo "--- kill -9 server #1 (simulate crash while paused)"
  kill -9 "$SERVER1_PID"
  sleep 0.5
  if curl -sS -m 1 "$BASE_URL/health" >/dev/null 2>&1; then
    echo "ERROR: server still up after kill -9" >&2
    exit 1
  fi
  echo "server1 down (connection refused as expected)"

  echo "--- start server #2 (new process, same DB/session/run)"
  start_server 2
  SERVER2_PID=$(cat .tmp/server.pid)
  echo "server2 pid=$SERVER2_PID"
  curl -sS "$BASE_URL/health"; echo

  echo "--- continue_run via respond approve (new process)"
  curl -sS -b .tmp/cookies.txt -X POST "$BASE_URL/spike/requirements/$REQ_ID/respond" \
    -H 'content-type: application/json' -d '{"action":"approve","note":"approved in spike"}' \
    | tee .tmp/respond1.json | jq .
  jq -e '.accepted == true and .idempotent == false and .status == "completed" and .tool_calls == 1' .tmp/respond1.json >/dev/null

  echo "--- duplicate answer (same requirement/action) must be idempotent"
  curl -sS -b .tmp/cookies.txt -X POST "$BASE_URL/spike/requirements/$REQ_ID/respond" \
    -H 'content-type: application/json' -d '{"action":"approve","note":"approved in spike"}' \
    | tee .tmp/respond2.json | jq .
  jq -e '.accepted == true and .idempotent == true and .tool_calls == 1' .tmp/respond2.json >/dev/null

  echo "--- conflicting answer must be 409"
  CONFLICT_CODE=$(curl -sS -o .tmp/respond3.json -w '%{http_code}' -b .tmp/cookies.txt \
    -X POST "$BASE_URL/spike/requirements/$REQ_ID/respond" \
    -H 'content-type: application/json' -d '{"action":"deny"}')
  echo "http_status=$CONFLICT_CODE body=$(cat .tmp/respond3.json)"
  [ "$CONFLICT_CODE" = "409" ]

  echo "--- persisted run/requirements/events/tool_calls"
  curl -sS "$BASE_URL/spike/runs/$RUN_ID" | tee .tmp/run_detail.json \
    | jq '{run: (.run | {status, content, requirement_id}), requests: [.requests[] | {id,status,decision}], event_types: [.events[].event_type], tool_calls: [.tool_calls[] | {run_id, tool_name, tool_args}]}' | tee .tmp/run_summary.txt
  jq -e '.run.status == "completed"' .tmp/run_detail.json >/dev/null
  jq -e '[.events[].event_type] | index("RunPaused") != null and index("RunContinued") != null and index("ToolCallCompleted") != null and index("RunCompleted") != null' .tmp/run_detail.json >/dev/null
  jq -e '(.tool_calls | length) == 1' .tmp/run_detail.json >/dev/null

  echo "--- custom SSE replay using Last-Event-ID (from seq 3)"
  curl -sS -N -H 'Last-Event-ID: 3' "$BASE_URL/spike/runs/$RUN_ID/events" -o .tmp/sse.txt
  grep -q '^event: RunContinued$' .tmp/sse.txt
  grep -q '^event: RunCompleted$' .tmp/sse.txt
  echo "sse lines=$(wc -l < .tmp/sse.txt | tr -d ' '); first events:"
  grep '^event:' .tmp/sse.txt | head -8
  echo "sse excerpt:"
  sed -n '1,14p' .tmp/sse.txt

  echo "--- server #2 log tail"
  tail -12 .tmp/server_2.log

  echo "HITL_ACCEPTANCE=PASS"
} 2>&1 | tee "$LOG"
