#!/usr/bin/env bash
# Start the full local Super Atoms stack for verification from an empty data dir:
# Postgres -> migrations/queue schema/seed -> builder-sandbox -> worker -> web -> bootstrap probe.
#
# Usage: scripts/launch.sh [--run-id ID] [--web-port PORT] [--sandbox-port PORT]
#                         [--pg-port PORT] [--warm-sandbox]
#
# State (env, logs, PIDs, cookie jar, DATA_DIR) lives in .tmp/verify/<run-id>/.
# Evidence is never written here; cleanup removes this run directory.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"

RUN_ID=""
WEB_PORT_ARG=""
SANDBOX_PORT_ARG=""
PG_PORT_ARG=""
PG_DB_ARG=""
WARM_SANDBOX="${VERIFY_WARM_SANDBOX:-0}"

while [ $# -gt 0 ]; do
  case "$1" in
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    --web-port) WEB_PORT_ARG="${2:-}"; shift 2 ;;
    --sandbox-port) SANDBOX_PORT_ARG="${2:-}"; shift 2 ;;
    --pg-port) PG_PORT_ARG="${2:-}"; shift 2 ;;
    --pg-db) PG_DB_ARG="${2:-}"; shift 2 ;;
    --warm-sandbox) WARM_SANDBOX=1; shift ;;
    -h|--help)
      sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

for cmd in initdb pg_ctl createdb psql pg_isready curl lsof node npm pnpm uv; do
  command -v "$cmd" >/dev/null 2>&1 || die "required command not found: $cmd"
done

RUN_ID="${RUN_ID:-verify-$(date +%Y%m%d-%H%M%S)-$$}"
RUN_DIR="$VERIFY_ROOT/$RUN_ID"
if [ -d "$RUN_DIR" ] && [ -n "$(ls -A "$RUN_DIR" 2>/dev/null || true)" ]; then
  die "run directory already exists and is not empty: $RUN_DIR (choose a new --run-id or run cleanup.sh --run-id $RUN_ID)"
fi
mkdir -p "$RUN_DIR/logs" "$RUN_DIR/pids" "$RUN_DIR/data"
write_current "$RUN_ID"

if [ -n "$WEB_PORT_ARG" ]; then WEB_PORT="$WEB_PORT_ARG"; else WEB_PORT="$(pick_free_port "$DEFAULT_WEB_PORT")"; fi
if [ -n "$SANDBOX_PORT_ARG" ]; then SANDBOX_PORT="$SANDBOX_PORT_ARG"; else SANDBOX_PORT="$(pick_free_port "$DEFAULT_SANDBOX_PORT")"; fi
if [ -n "$PG_PORT_ARG" ]; then PG_PORT="$PG_PORT_ARG"; else PG_PORT="$(pick_free_port "$DEFAULT_PG_PORT")"; fi
PG_DB="${PG_DB_ARG:-$DEFAULT_PG_DB}"
APP_DOMAIN="${VERIFY_APP_DOMAIN:-$DEFAULT_APP_DOMAIN}"

info "run_id=$RUN_ID run_dir=$RUN_DIR"
info "ports: web=$WEB_PORT sandbox=$SANDBOX_PORT postgres=$PG_PORT db=$PG_DB"

# --- Frontend SPA build (skip when already built) ---------------------------
if [ ! -f "$REPO_ROOT/frontend/dist/index.html" ]; then
  info "frontend/dist missing; building SPA (pnpm install --frozen-lockfile && pnpm build)"
  (cd "$REPO_ROOT/frontend" && pnpm install --frozen-lockfile && pnpm build) \
    > "$RUN_DIR/logs/frontend-build.log" 2>&1 \
    || { tail -30 "$RUN_DIR/logs/frontend-build.log" >&2; die "frontend build failed (log: $RUN_DIR/logs/frontend-build.log)"; }
fi
[ -f "$REPO_ROOT/frontend/dist/index.html" ] || die "frontend dist not found at $REPO_ROOT/frontend/dist/index.html"

# --- Python environment -----------------------------------------------------
if [ ! -x "$REPO_ROOT/.venv/bin/python" ]; then
  info "creating Python environment (uv sync --frozen)"
  (cd "$REPO_ROOT" && uv sync --frozen) > "$RUN_DIR/logs/uv-sync.log" 2>&1 \
    || { tail -30 "$RUN_DIR/logs/uv-sync.log" >&2; die "uv sync failed"; }
fi
VENV_PY="$REPO_ROOT/.venv/bin/python"

# --- builder-sandbox dependencies / optional cache warm ----------------------
if [ ! -f "$REPO_ROOT/builder_sandbox/node_modules/playwright-core/package.json" ]; then
  info "installing builder-sandbox deps (npm ci)"
  (cd "$REPO_ROOT/builder_sandbox" && npm ci --ignore-scripts --no-audit --no-fund) \
    > "$RUN_DIR/logs/sandbox-npm-ci.log" 2>&1 \
    || { tail -30 "$RUN_DIR/logs/sandbox-npm-ci.log" >&2; die "builder_sandbox npm ci failed"; }
fi
if [ "$WARM_SANDBOX" = "1" ]; then
  info "warming builder-sandbox offline npm cache (network; one-time per builder_sandbox/.cache)"
  (cd "$REPO_ROOT/builder_sandbox" && npm run warm-cache) \
    > "$RUN_DIR/logs/sandbox-warm-cache.log" 2>&1 \
    || { tail -30 "$RUN_DIR/logs/sandbox-warm-cache.log" >&2; die "builder_sandbox warm-cache failed"; }
elif [ ! -d "$REPO_ROOT/builder_sandbox/.cache/npm-cache" ]; then
  info "note: builder_sandbox/.cache/npm-cache missing; /healthz works but real builds need: cd builder_sandbox && npm run warm-cache (network, ~52s/275MB)"
fi

# --- PostgreSQL (prefer repo scripts/local_pg.sh; isolate if .tmp/pgdata exists)
if [ -f "$REPO_ROOT/.tmp/pgdata/PG_VERSION" ]; then
  PG_MODE="isolated"
  info "existing .tmp/pgdata detected; starting an isolated cluster in $RUN_DIR/pgdata"
  mkdir -p "$RUN_DIR/pgsock"
  initdb -D "$RUN_DIR/pgdata" -U postgres --auth=trust --encoding=UTF8 --locale=C \
    > "$RUN_DIR/logs/initdb.log" 2>&1
  pg_ctl -D "$RUN_DIR/pgdata" -l "$RUN_DIR/logs/postgres.log" \
    -o "-p $PG_PORT -k $RUN_DIR/pgsock -c listen_addresses=127.0.0.1" -w start >/dev/null
  createdb -h 127.0.0.1 -p "$PG_PORT" -U postgres "$PG_DB"
else
  PG_MODE="local_pg"
  info "starting PostgreSQL via scripts/local_pg.sh (isolated port $PG_PORT / db $PG_DB)"
  (cd "$REPO_ROOT" && PGPORT="$PG_PORT" PGDATABASE="$PG_DB" ./scripts/local_pg.sh start) \
    > "$RUN_DIR/logs/postgres-start.log" 2>&1
  touch "$RUN_DIR/local_pg_owned"
fi
export PG_MODE
for i in $(seq 1 40); do
  if pg_isready -h 127.0.0.1 -p "$PG_PORT" -U postgres >/dev/null 2>&1; then
    break
  fi
  sleep 0.25
  [ "$i" -lt 40 ] || die "PostgreSQL did not become ready on port $PG_PORT (log: $RUN_DIR/logs/postgres.log)"
done

# --- Run env file (no real secrets; placeholder only) ------------------------
cat > "$RUN_DIR/env.sh" <<EOF
# Temporary env for verify-super-atoms run '$RUN_ID' (deleted by cleanup.sh).
# Contains only local placeholder credentials; never a real secret.
export RUN_ID='$RUN_ID'
export RUN_DIR='$RUN_DIR'
export REPO_ROOT='$REPO_ROOT'
export WEB_PORT='$WEB_PORT'
export SANDBOX_PORT='$SANDBOX_PORT'
export PG_PORT='$PG_PORT'
export PG_DB='$PG_DB'
export PG_MODE='$PG_MODE'
export APP_DOMAIN='$APP_DOMAIN'
export VENV_PY='$VENV_PY'
export NODE_BIN='$(command -v node)'
export DATABASE_URL='postgresql://postgres@127.0.0.1:$PG_PORT/$PG_DB'
export DATA_DIR='$RUN_DIR/data'
export ASSET_STORE='local'
export FRONTEND_DIST_DIR='$REPO_ROOT/frontend/dist'
export BUILDER_SANDBOX_URL='http://127.0.0.1:$SANDBOX_PORT'
export PORT='$WEB_PORT'
export LOG_LEVEL='INFO'
export ENVIRONMENT='development'
export PUBLIC_BASE_URL='http://localhost:$WEB_PORT'
export PUBLIC_APP_DOMAIN='$APP_DOMAIN'
export DEMO_TOOLS_ENABLED='false'
export AGNO_TELEMETRY='false'
export SYSTEM_LLM_ADAPTER='deepseek'
export SYSTEM_LLM_MODEL='deepseek-chat'
export SYSTEM_LLM_BASE_URL=''
export SYSTEM_LLM_API_KEY='$PLACEHOLDER_LLM_KEY'
export SYSTEM_LLM_API_KEY_REF='SYSTEM_LLM_API_KEY'
export WORKER_CONCURRENCY='2'
export WORKER_POLL_INTERVAL='1.0'
export OWNER_COOKIE_FILE='$RUN_DIR/owner.cookies'
EOF
chmod 600 "$RUN_DIR/env.sh"
set -a
# shellcheck disable=SC1090
source "$RUN_DIR/env.sh"
set +a

# --- Migrations + Procrastinate schema + system Provider/agent template seed -
info "running app.db setup (alembic upgrade head + procrastinate schema + seed)"
(cd "$REPO_ROOT" && "$VENV_PY" -m app.db setup) > "$RUN_DIR/logs/db-setup.log" 2>&1 \
  || { tail -30 "$RUN_DIR/logs/db-setup.log" >&2; die "app.db setup failed (log: $RUN_DIR/logs/db-setup.log)"; }

# --- builder-sandbox ---------------------------------------------------------
(cd "$REPO_ROOT/builder_sandbox" && exec nohup env SANDBOX_HOST=127.0.0.1 PORT="$SANDBOX_PORT" "$NODE_BIN" lib/server.js) \
  > "$RUN_DIR/logs/sandbox.log" 2>&1 < /dev/null &
echo $! > "$RUN_DIR/pids/sandbox.pid"

# --- worker ------------------------------------------------------------------
(cd "$REPO_ROOT" && exec nohup "$VENV_PY" -m app.worker) \
  > "$RUN_DIR/logs/worker.log" 2>&1 < /dev/null &
echo $! > "$RUN_DIR/pids/worker.pid"

# --- web (serves built SPA via FRONTEND_DIST_DIR) ----------------------------
(cd "$REPO_ROOT" && exec nohup "$VENV_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$WEB_PORT") \
  > "$RUN_DIR/logs/web.log" 2>&1 < /dev/null &
echo $! > "$RUN_DIR/pids/web.pid"

cleanup_hint() {
  echo "logs: $RUN_DIR/logs" >&2
  echo "to clean up: $SCRIPT_DIR/cleanup.sh --run-id $RUN_ID" >&2
}

# --- Readiness ---------------------------------------------------------------
if ! wait_http_ok "http://127.0.0.1:$SANDBOX_PORT/healthz" 40; then
  tail -20 "$RUN_DIR/logs/sandbox.log" >&2 || true
  cleanup_hint
  die "builder-sandbox /healthz not ready on port $SANDBOX_PORT"
fi
if ! wait_http_ok "http://127.0.0.1:$WEB_PORT/health/live" 60; then
  tail -30 "$RUN_DIR/logs/web.log" >&2 || true
  cleanup_hint
  die "web /health/live not ready on port $WEB_PORT"
fi
if ! wait_http_contains "http://127.0.0.1:$WEB_PORT/health/ready" '"status":"ready"' 40; then
  echo "--- /health/ready ---" >&2
  curl -sS --max-time 3 "http://127.0.0.1:$WEB_PORT/health/ready" >&2 || true
  echo >&2
  tail -30 "$RUN_DIR/logs/web.log" >&2 || true
  cleanup_hint
  die "web /health/ready not ready (missing provider seed, migrations, or DB?)"
fi
if ! wait_http_contains "http://127.0.0.1:$WEB_PORT/" 'id="root"' 30; then
  cleanup_hint
  die "dashboard SPA not served at http://127.0.0.1:$WEB_PORT/ (check FRONTEND_DIST_DIR=$FRONTEND_DIST_DIR)"
fi
sleep 0.5
for svc in worker sandbox web; do
  pid="$(cat "$RUN_DIR/pids/$svc.pid" 2>/dev/null || true)"
  pid_alive "$pid" || { tail -20 "$RUN_DIR/logs/$svc.log" >&2 || true; cleanup_hint; die "$svc process exited early (pid=$pid)"; }
done

# --- Owner bootstrap probe + session read ------------------------------------
BOOT_URL="http://localhost:$WEB_PORT/api/session/bootstrap"
if ! curl -fsS --max-time 15 -c "$RUN_DIR/owner.cookies" \
  -H "Origin: http://localhost:$WEB_PORT" -H 'Content-Type: application/json' \
  -X POST "$BOOT_URL" -o "$RUN_DIR/bootstrap.json"; then
  cleanup_hint
  die "POST /api/session/bootstrap failed"
fi
OWNER_TOKEN="$(owner_token_from_jar "$RUN_DIR/owner.cookies")"
[ -n "$OWNER_TOKEN" ] || { cleanup_hint; die "bootstrap succeeded but sa_owner cookie was not saved"; }
if ! curl -fsS --max-time 10 -H "Cookie: sa_owner=$OWNER_TOKEN" \
  "http://localhost:$WEB_PORT/api/session" -o "$RUN_DIR/session.json"; then
  cleanup_hint
  die "GET /api/session with the bootstrap cookie failed (Secure cookie over localhost via curl needs an explicit Cookie header)"
fi
VERIFY_PROJECT_ID="$(json_get "$RUN_DIR/bootstrap.json" 'd["default_project"]["id"]')"
echo "export VERIFY_PROJECT_ID='$VERIFY_PROJECT_ID'" >> "$RUN_DIR/env.sh"

READY_BODY="$(curl -sS --max-time 5 "http://127.0.0.1:$WEB_PORT/health/ready" || true)"
if command -v jq >/dev/null 2>&1; then
  echo "$READY_BODY" > "$RUN_DIR/health-ready.json"
fi

info "launched run $RUN_ID"
info "  web:       http://localhost:$WEB_PORT  (/health/ready: ok, SPA: served)"
info "  sandbox:   http://127.0.0.1:$SANDBOX_PORT/healthz"
info "  postgres:  postgresql://postgres@127.0.0.1:$PG_PORT/$PG_DB ($PG_MODE)"
info "  worker:    pid $(cat "$RUN_DIR/pids/worker.pid")"
info "  bootstrap: default project $VERIFY_PROJECT_ID (owner cookie stored in run dir)"
info "  logs:      $RUN_DIR/logs"
info "next: $SCRIPT_DIR/doctor.sh --run-id $RUN_ID"
