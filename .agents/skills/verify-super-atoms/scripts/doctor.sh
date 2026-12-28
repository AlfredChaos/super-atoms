#!/usr/bin/env bash
# Read-only health check for a verify-super-atoms run.
# Usage: scripts/doctor.sh [--run-id ID] [--json]
# Exits 0 only when every required check passes; exits 1 with actionable fixes otherwise.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"

RUN_ID=""
JSON_MODE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    --json) JSON_MODE=1; shift ;;
    -h|--help)
      sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

FAILS=0
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/verify-doctor.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

pass() { echo "PASS  $1: $2"; }
fail() {
  echo "FAIL  $1: $2"
  if [ -n "${3:-}" ]; then echo "      fix: $3"; fi
  FAILS=$((FAILS + 1))
}
warn() { echo "WARN  $1: $2"; }

echo "== verify-super-atoms doctor =="

# Resolve run directory without dying so an unlaunched instance still gets a useful report.
if [ -n "$RUN_ID" ]; then
  RUN_DIR_CANDIDATE="$VERIFY_ROOT/$RUN_ID"
elif [ -f "$CURRENT_POINTER" ]; then
  RUN_ID="$(cat "$CURRENT_POINTER" 2>/dev/null || true)"
  RUN_DIR_CANDIDATE="$VERIFY_ROOT/$RUN_ID"
else
  RUN_ID=""
  RUN_DIR_CANDIDATE=""
fi

REV_FULL="$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
REV_SHORT="$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
BRANCH="$(git -C "$REPO_ROOT" branch --show-current 2>/dev/null || echo unknown)"
echo "INFO  build: $REV_FULL ($REV_SHORT) branch=$BRANCH"

if [ -z "$RUN_DIR_CANDIDATE" ] || [ ! -f "$RUN_DIR_CANDIDATE/env.sh" ]; then
  fail "run_state" "no launched run directory/env found (${RUN_DIR_CANDIDATE:-none})" \
    "run: $SCRIPT_DIR/launch.sh (then doctor.sh --run-id <id>)"
  fail "postgres" "no run env; cannot verify PostgreSQL on default port $DEFAULT_PG_PORT" \
    "run: $SCRIPT_DIR/launch.sh"
  fail "web_port" "no run env; web port $DEFAULT_WEB_PORT is not owned by a verification run" \
    "run: $SCRIPT_DIR/launch.sh"
  fail "worker" "no worker pid recorded" "run: $SCRIPT_DIR/launch.sh"
  fail "sandbox" "no sandbox pid recorded" "run: $SCRIPT_DIR/launch.sh"
  fail "system_provider" "cannot verify provider seed without a running run" "run: $SCRIPT_DIR/launch.sh"
  fail "owner_session" "no owner session/bootstrap recorded" "run: $SCRIPT_DIR/launch.sh"
  echo "doctor: $FAILS check(s) failed"
  exit 1
fi

# shellcheck disable=SC1090
source "$RUN_DIR_CANDIDATE/env.sh"
RUN_DIR="$RUN_DIR_CANDIDATE"
pass "run_state" "run_id=$RUN_ID dir=$RUN_DIR"
echo "INFO  urls: web=http://localhost:$WEB_PORT sandbox=http://127.0.0.1:$SANDBOX_PORT postgres=127.0.0.1:$PG_PORT/$PG_DB"

# --- PostgreSQL reachable + migrations at head ------------------------------
if pg_isready -h 127.0.0.1 -p "$PG_PORT" -U postgres >/dev/null 2>&1 \
  && psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -d "$PG_DB" -X -tAc 'SELECT 1' >/dev/null 2>&1; then
  pass "postgres" "reachable at 127.0.0.1:$PG_PORT db=$PG_DB"
  DB_REV="$(psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -d "$PG_DB" -X -tAc 'SELECT version_num FROM alembic_version LIMIT 1' 2>/dev/null | tr -d '[:space:]' || true)"
  HEAD_REV="$(cd "$REPO_ROOT" && "$VENV_PY" -c 'from app.core.db import alembic_heads; print(sorted(alembic_heads())[0])' 2>/dev/null || true)"
  if [ -n "$DB_REV" ] && [ -n "$HEAD_REV" ] && [ "$DB_REV" = "$HEAD_REV" ]; then
    pass "migrations" "alembic at head ($DB_REV)"
  else
    fail "migrations" "database revision '${DB_REV:-missing}' != alembic head '${HEAD_REV:-unknown}'" \
      "run: (source $RUN_DIR/env.sh && $VENV_PY -m app.db setup) (log: $RUN_DIR/logs/db-setup.log)"
  fi
else
  fail "postgres" "PostgreSQL not reachable at 127.0.0.1:$PG_PORT/$PG_DB" \
    "start it again: PG_MODE=$PG_MODE; see $RUN_DIR/logs/postgres.log (or restart the run)"
  fail "migrations" "cannot verify migrations while PostgreSQL is down" "fix postgres first"
fi

# --- Web process / port ownership --------------------------------------------
WEB_PID="$(cat "$RUN_DIR/pids/web.pid" 2>/dev/null || true)"
WEB_LISTENERS="$(port_listener_pids "$WEB_PORT")"
if pid_alive "$WEB_PID" && pid_cmd "$WEB_PID" | grep -q "uvicorn app.main:app"; then
  pass "web_process" "uvicorn running (pid=$WEB_PID)"
else
  fail "web_process" "web pid '${WEB_PID:-none}' is not a live uvicorn app.main:app process" \
    "restart: $SCRIPT_DIR/start-service.sh web --run-id $RUN_ID (log: $RUN_DIR/logs/web.log)"
fi
if [ -n "$WEB_LISTENERS" ] && echo "$WEB_LISTENERS" | grep -qx "$WEB_PID"; then
  pass "web_port" "port $WEB_PORT is listening and owned by pid $WEB_PID"
else
  fail "web_port" "port $WEB_PORT is not listening by our web pid ${WEB_PID:-none} (listeners: ${WEB_LISTENERS:-none})" \
    "restart: $SCRIPT_DIR/start-service.sh web --run-id $RUN_ID"
fi

# --- Web health probes -------------------------------------------------------
LIVE_FILE="$TMP_DIR/live.json"
LIVE_CODE="$(curl -sS --max-time 4 -o "$LIVE_FILE" -w '%{http_code}' "http://127.0.0.1:$WEB_PORT/health/live" 2>/dev/null || true)"
LIVE_CODE="${LIVE_CODE:-000}"
if [ "$LIVE_CODE" = "200" ] && grep -q '"status":"alive"' "$LIVE_FILE" 2>/dev/null; then
  pass "web_live" "GET /health/live -> 200 alive"
else
  fail "web_live" "GET /health/live -> HTTP ${LIVE_CODE:-000} (port $WEB_PORT not up or wrong process)" \
    "restart: $SCRIPT_DIR/start-service.sh web --run-id $RUN_ID (log: $RUN_DIR/logs/web.log)"
fi

READY_FILE="$TMP_DIR/ready.json"
READY_CODE="$(curl -sS --max-time 8 -o "$READY_FILE" -w '%{http_code}' "http://127.0.0.1:$WEB_PORT/health/ready" 2>/dev/null || true)"
READY_CODE="${READY_CODE:-000}"
if [ "$READY_CODE" = "200" ] && grep -q '"status":"ready"' "$READY_FILE" 2>/dev/null; then
  pass "web_ready" "GET /health/ready -> 200 ready (database/migrations/system_provider/asset_store ok)"
else
  echo "      /health/ready response (HTTP $READY_CODE): $(cat "$READY_FILE" 2>/dev/null || echo '<empty>')"
  fail "web_ready" "GET /health/ready -> HTTP ${READY_CODE:-000} (not ready)" \
    "inspect checks above; common fixes: restart PostgreSQL, run app.db setup, seed SYSTEM_LLM_API_KEY"
fi

# --- FRONTEND_DIST_DIR + SPA served ------------------------------------------
if [ -n "${FRONTEND_DIST_DIR:-}" ] && [ -f "$FRONTEND_DIST_DIR/index.html" ]; then
  pass "frontend_dist" "SPA build exists at $FRONTEND_DIST_DIR/index.html"
else
  fail "frontend_dist" "FRONTEND_DIST_DIR/index.html missing (FRONTEND_DIST_DIR=${FRONTEND_DIST_DIR:-unset})" \
    "run: (cd $REPO_ROOT/frontend && pnpm install --frozen-lockfile && pnpm build) then relaunch"
fi
SPA_FILE="$TMP_DIR/index.html"
SPA_CODE="$(curl -sS --max-time 5 -o "$SPA_FILE" -w '%{http_code}' "http://127.0.0.1:$WEB_PORT/" 2>/dev/null || true)"
SPA_CODE="${SPA_CODE:-000}"
if [ "$SPA_CODE" = "200" ] && grep -q 'id="root"' "$SPA_FILE" 2>/dev/null; then
  pass "spa" "GET / -> 200 dashboard index.html"
else
  fail "spa" "GET / -> HTTP ${SPA_CODE:-000} without dashboard index.html" \
    "check FRONTEND_DIST_DIR and web logs ($RUN_DIR/logs/web.log)"
fi

# --- Sandbox process / healthz ----------------------------------------------
SB_PID="$(cat "$RUN_DIR/pids/sandbox.pid" 2>/dev/null || true)"
SB_LISTENERS="$(port_listener_pids "$SANDBOX_PORT")"
if pid_alive "$SB_PID" && pid_cmd "$SB_PID" | grep -q "lib/server.js"; then
  pass "sandbox_process" "builder-sandbox node server running (pid=$SB_PID)"
else
  fail "sandbox_process" "sandbox pid '${SB_PID:-none}' is not a live node lib/server.js process" \
    "restart: $SCRIPT_DIR/start-service.sh sandbox --run-id $RUN_ID (log: $RUN_DIR/logs/sandbox.log)"
fi
if [ -n "$SB_LISTENERS" ] && echo "$SB_LISTENERS" | grep -qx "$SB_PID"; then
  pass "sandbox_port" "port $SANDBOX_PORT is listening and owned by pid $SB_PID"
else
  fail "sandbox_port" "port $SANDBOX_PORT is not listening by our sandbox pid ${SB_PID:-none} (listeners: ${SB_LISTENERS:-none})" \
    "restart: $SCRIPT_DIR/start-service.sh sandbox --run-id $RUN_ID"
fi
SB_HEALTH="$TMP_DIR/sandbox-health.json"
SB_CODE="$(curl -sS --max-time 5 -o "$SB_HEALTH" -w '%{http_code}' "http://127.0.0.1:$SANDBOX_PORT/healthz" 2>/dev/null || true)"
SB_CODE="${SB_CODE:-000}"
if [ "$SB_CODE" = "200" ] && grep -q '"status":"ok"' "$SB_HEALTH" 2>/dev/null && grep -q '"chromium":"ok"' "$SB_HEALTH" 2>/dev/null; then
  pass "sandbox_healthz" "GET /healthz -> 200 ok (chromium ok)"
else
  echo "      /healthz response (HTTP $SB_CODE): $(cat "$SB_HEALTH" 2>/dev/null || echo '<empty>')"
  fail "sandbox_healthz" "builder-sandbox /healthz HTTP ${SB_CODE:-000} (process down or Chromium unavailable)" \
    "start: (cd $REPO_ROOT/builder_sandbox && npm ci --ignore-scripts && PORT=$SANDBOX_PORT SANDBOX_HOST=127.0.0.1 npm run start); if chromium unavailable set SANDBOX_CHROMIUM_PATH or install Playwright Chromium"
fi

# --- Worker process ----------------------------------------------------------
WORKER_PID="$(cat "$RUN_DIR/pids/worker.pid" 2>/dev/null || true)"
if pid_alive "$WORKER_PID" && pid_cmd "$WORKER_PID" | grep -q "app.worker"; then
  pass "worker" "procrastinate worker running (pid=$WORKER_PID)"
else
  fail "worker" "worker pid '${WORKER_PID:-none}' is not a live python -m app.worker process" \
    "restart: $SCRIPT_DIR/start-service.sh worker --run-id $RUN_ID (log: $RUN_DIR/logs/worker.log)"
fi

# --- System Provider seeded + usable ----------------------------------------
PROVIDER_COUNT="0"
if pg_isready -h 127.0.0.1 -p "$PG_PORT" -U postgres >/dev/null 2>&1; then
  PROVIDER_COUNT="$(psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -d "$PG_DB" -X -tAc \
    "SELECT count(*) FROM provider_configs WHERE scope='system' AND kind='llm' AND is_default AND enabled" 2>/dev/null | tr -d '[:space:]' || true)"
  PROVIDER_COUNT="${PROVIDER_COUNT:-0}"
  case "$PROVIDER_COUNT" in ''|*[!0-9]*) PROVIDER_COUNT=0 ;; esac
fi
if [ "$PROVIDER_COUNT" -ge 1 ] && [ "$READY_CODE" = "200" ] && grep -q '"system_provider":"ok"' "$READY_FILE" 2>/dev/null; then
  pass "system_provider" "system default LLM provider seeded and usable (rows=$PROVIDER_COUNT; key env=${SYSTEM_LLM_API_KEY:+present})"
elif [ "$PROVIDER_COUNT" -ge 1 ]; then
  fail "system_provider" "system Provider row present (rows=$PROVIDER_COUNT) but /health/ready could not confirm it (web not ready/up)" \
    "fix web readiness first: $SCRIPT_DIR/start-service.sh web --run-id $RUN_ID (then re-run doctor)"
else
  fail "system_provider" "system Provider not seeded/usable (db rows=${PROVIDER_COUNT}, ready system_provider=$(grep -o '"system_provider":"[^"]*"' "$READY_FILE" 2>/dev/null || echo unknown))" \
    "ensure SYSTEM_LLM_API_KEY is non-empty in $RUN_DIR/env.sh (local placeholder is fine), then: (source $RUN_DIR/env.sh && $VENV_PY -m app.db seed) and restart web"
fi

# --- Owner session / bootstrap available -------------------------------------
OWNER_TOKEN="$(owner_token_from_jar "${OWNER_COOKIE_FILE:-$RUN_DIR/owner.cookies}")"
if [ -z "$OWNER_TOKEN" ]; then
  fail "owner_session" "no saved sa_owner session cookie in ${OWNER_COOKIE_FILE:-$RUN_DIR/owner.cookies}" \
    "bootstrap: curl -sS -c $RUN_DIR/owner.cookies -X POST http://localhost:$WEB_PORT/api/session/bootstrap"
else
  SESSION_FILE="$TMP_DIR/session.json"
  SESSION_CODE="$(curl -sS --max-time 5 -o "$SESSION_FILE" -w '%{http_code}' \
    -H "Cookie: sa_owner=$OWNER_TOKEN" "http://localhost:$WEB_PORT/api/session" 2>/dev/null || true)"
  SESSION_CODE="${SESSION_CODE:-000}"
  if [ "$SESSION_CODE" = "200" ] && grep -q '"authenticated":true' "$SESSION_FILE" 2>/dev/null; then
    pass "owner_session" "GET /api/session -> 200 authenticated (default_project_id=$(json_get "$SESSION_FILE" 'd["default_project_id"]' 2>/dev/null || echo '?'))"
  else
    fail "owner_session" "GET /api/session -> HTTP ${SESSION_CODE:-000} (web down, DB reset, or provider missing)" \
      "if web/health are up: curl -sS -c $RUN_DIR/owner.cookies -X POST http://localhost:$WEB_PORT/api/session/bootstrap"
  fi
fi

if [ "$FAILS" -gt 0 ]; then
  echo "doctor: $FAILS check(s) failed"
  exit 1
fi
echo "doctor: all checks passed"
exit 0
