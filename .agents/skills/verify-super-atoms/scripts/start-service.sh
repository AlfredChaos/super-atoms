#!/usr/bin/env bash
# Restart a single service of an existing run without touching the others.
# Usage: scripts/start-service.sh <web|worker|sandbox> [--run-id ID]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"

SERVICE="${1:-}"
[ -n "$SERVICE" ] || die "usage: start-service.sh <web|worker|sandbox> [--run-id ID]"
shift || true
RUN_ID=""
while [ $# -gt 0 ]; do
  case "$1" in
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    *) die "unknown argument: $1" ;;
  esac
done

RUN_DIR="$(resolve_run_dir "$RUN_ID")"
load_run "$RUN_DIR"
set -a
# shellcheck disable=SC1090
source "$RUN_DIR/env.sh"
set +a

pid_file="$RUN_DIR/pids/$SERVICE.pid"
if [ -f "$pid_file" ] && pid_alive "$(cat "$pid_file" 2>/dev/null || true)"; then
  info "$SERVICE already running (pid=$(cat "$pid_file"))"
  exit 0
fi

case "$SERVICE" in
  web)
    (cd "$REPO_ROOT" && exec nohup "$VENV_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$WEB_PORT") \
      > "$RUN_DIR/logs/web.log" 2>&1 < /dev/null &
    echo $! > "$pid_file"
    if ! wait_http_ok "http://127.0.0.1:$WEB_PORT/health/live" 60; then
      tail -30 "$RUN_DIR/logs/web.log" >&2 || true
      die "web failed to become live on port $WEB_PORT"
    fi
    ;;
  worker)
    (cd "$REPO_ROOT" && exec nohup "$VENV_PY" -m app.worker) \
      > "$RUN_DIR/logs/worker.log" 2>&1 < /dev/null &
    echo $! > "$pid_file"
    sleep 0.5
    pid_alive "$(cat "$pid_file")" || { tail -30 "$RUN_DIR/logs/worker.log" >&2 || true; die "worker exited early"; }
    ;;
  sandbox)
    (cd "$REPO_ROOT/builder_sandbox" && exec nohup env SANDBOX_HOST=127.0.0.1 PORT="$SANDBOX_PORT" "$NODE_BIN" lib/server.js) \
      > "$RUN_DIR/logs/sandbox.log" 2>&1 < /dev/null &
    echo $! > "$pid_file"
    if ! wait_http_ok "http://127.0.0.1:$SANDBOX_PORT/healthz" 40; then
      tail -30 "$RUN_DIR/logs/sandbox.log" >&2 || true
      die "builder-sandbox failed to become healthy on port $SANDBOX_PORT"
    fi
    ;;
  *) die "unknown service: $SERVICE (expected web|worker|sandbox)" ;;
esac

info "started $SERVICE (pid=$(cat "$pid_file"))"
