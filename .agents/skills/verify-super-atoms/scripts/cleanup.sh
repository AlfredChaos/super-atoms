#!/usr/bin/env bash
# Tear down only the processes/ports/temp data started by this run.
# Never kills by process name and never deletes evidence.
# Usage: scripts/cleanup.sh [--run-id ID]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"

RUN_ID=""
while [ $# -gt 0 ]; do
  case "$1" in
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    -h|--help)
      sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

if [ -n "$RUN_ID" ]; then
  RUN_DIR="$VERIFY_ROOT/$RUN_ID"
elif [ -f "$CURRENT_POINTER" ]; then
  RUN_ID="$(cat "$CURRENT_POINTER" 2>/dev/null || true)"
  RUN_DIR="$VERIFY_ROOT/$RUN_ID"
else
  info "no verification run recorded; nothing to clean"
  exit 0
fi

if [ ! -d "$RUN_DIR" ] || [ ! -f "$RUN_DIR/env.sh" ]; then
  info "run '$RUN_ID' not found at $RUN_DIR; nothing to clean"
  if [ -f "$CURRENT_POINTER" ] && [ "$(cat "$CURRENT_POINTER" 2>/dev/null || true)" = "$RUN_ID" ]; then
    rm -f "$CURRENT_POINTER"
  fi
  exit 0
fi

# shellcheck disable=SC1090
source "$RUN_DIR/env.sh"
info "cleaning up run $RUN_ID ($RUN_DIR)"

stop_service() {
  local name="$1"
  local expect="$2"
  local pidfile="$RUN_DIR/pids/$name.pid"
  [ -f "$pidfile" ] || return 0
  local pid
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if pid_alive "$pid"; then
    local cmd
    cmd="$(pid_cmd "$pid")"
    if echo "$cmd" | grep -q "$expect"; then
      info "stopping $name (pid=$pid)"
      kill -TERM "$pid" 2>/dev/null || true
      local i=0
      while pid_alive "$pid" && [ "$i" -lt 40 ]; do
        sleep 0.25
        i=$((i + 1))
      done
      if pid_alive "$pid"; then
        info "$name did not exit on TERM; sending KILL (pid=$pid)"
        kill -KILL "$pid" 2>/dev/null || true
      fi
    else
      echo "WARN: recorded pid $pid for $name no longer looks like our process ('$cmd'); not killing" >&2
    fi
  fi
  rm -f "$pidfile"
}

stop_service web "uvicorn app.main:app"
stop_service worker "app.worker"
stop_service sandbox "lib/server.js"

# --- PostgreSQL --------------------------------------------------------------
if [ "${PG_MODE:-}" = "isolated" ]; then
  if [ -f "$RUN_DIR/pgdata/PG_VERSION" ]; then
    info "stopping isolated PostgreSQL in $RUN_DIR/pgdata"
    pg_ctl -D "$RUN_DIR/pgdata" stop -m fast >/dev/null 2>&1 || true
  fi
elif [ "${PG_MODE:-}" = "local_pg" ]; then
  if [ -f "$RUN_DIR/local_pg_owned" ]; then
    info "stopping local_pg cluster started by this run (port $PG_PORT)"
    (cd "$REPO_ROOT" && PGPORT="$PG_PORT" PGDATABASE="$PG_DB" ./scripts/local_pg.sh stop >/dev/null 2>&1 || true)
    rm -rf "$REPO_ROOT/.tmp/pgdata" "$REPO_ROOT/.tmp/postgres.log"
  else
    echo "WARN: local_pg cluster was not owned by this run; leaving it running" >&2
  fi
fi

# Verify our ports have no remaining listeners owned by us (best effort).
for p in "${WEB_PORT:-}" "${SANDBOX_PORT:-}" "${PG_PORT:-}"; do
  [ -n "$p" ] || continue
  listeners="$(port_listener_pids "$p")"
  if [ -n "$listeners" ]; then
    echo "WARN: port $p still has listener(s): $listeners (not killed; may belong to another process)" >&2
  fi
done

rm -rf "$RUN_DIR"
if [ -f "$CURRENT_POINTER" ] && [ "$(cat "$CURRENT_POINTER" 2>/dev/null || true)" = "$RUN_ID" ]; then
  rm -f "$CURRENT_POINTER"
fi
rmdir "$VERIFY_ROOT" 2>/dev/null || true

info "cleanup complete for run $RUN_ID"
info "evidence is left untouched: $DEFAULT_EVIDENCE_DIR"
