#!/usr/bin/env bash
# Shared helpers for the verify-super-atoms skill.
# Source this file from sibling scripts: `source "$(dirname "$0")/lib.sh"`.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
# .agents/skills/verify-super-atoms/scripts -> repo root (3 levels above SKILL_DIR)
REPO_ROOT="$(cd "$SKILL_DIR/../../.." && pwd)"
VERIFY_ROOT="$REPO_ROOT/.tmp/verify"
CURRENT_POINTER="$VERIFY_ROOT/current"
DEFAULT_EVIDENCE_DIR="$REPO_ROOT/docs/implementation/evidence/s1/verify-skill"

# Isolated default ports. Deliberately avoid common local ports:
# 5432 (Postgres), 55432 (repo scripts/local_pg.sh default), 8000 (uvicorn), 8080 (sandbox).
DEFAULT_WEB_PORT=8123
DEFAULT_SANDBOX_PORT=8180
DEFAULT_PG_PORT=55433
DEFAULT_PG_DB=super_atoms_verify
DEFAULT_APP_DOMAIN="alfred-develop.online"
# Placeholder only. It satisfies provider seeding and /health/ready without a real
# key; the publish/atomsdb journey never makes outbound LLM calls.
PLACEHOLDER_LLM_KEY="local-verify-placeholder-not-a-real-key"

die() {
  echo "ERROR: $*" >&2
  exit 1
}

info() {
  echo "[verify] $*"
}

port_listener_pids() {
  local port="$1"
  lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null || true
}

port_in_use() {
  local port="$1"
  [ -n "$(port_listener_pids "$port")" ]
}

pick_free_port() {
  local base="$1"
  local max=$((base + 40))
  local p="$base"
  while [ "$p" -le "$max" ]; do
    if ! port_in_use "$p"; then
      echo "$p"
      return 0
    fi
    p=$((p + 1))
  done
  die "no free port found in $base..$max; pass explicit --*-port"
}

resolve_run_dir() {
  local run_id="${1:-}"
  if [ -n "$run_id" ]; then
    echo "$VERIFY_ROOT/$run_id"
  elif [ -f "$CURRENT_POINTER" ]; then
    local current
    current="$(cat "$CURRENT_POINTER" 2>/dev/null || true)"
    [ -n "$current" ] || die "current run pointer is empty; pass --run-id"
    echo "$VERIFY_ROOT/$current"
  else
    die "no verification run recorded; run scripts/launch.sh first or pass --run-id"
  fi
}

load_run() {
  local run_dir="$1"
  [ -d "$run_dir" ] || die "run directory not found: $run_dir (run scripts/launch.sh first)"
  [ -f "$run_dir/env.sh" ] || die "run env file missing: $run_dir/env.sh"
  # shellcheck disable=SC1090
  source "$run_dir/env.sh"
}

pid_alive() {
  local pid="${1:-}"
  [ -n "$pid" ] && [ "$pid" != "0" ] && kill -0 "$pid" 2>/dev/null
}

pid_cmd() {
  ps -p "$1" -o command= 2>/dev/null || true
}

write_current() {
  mkdir -p "$VERIFY_ROOT"
  echo "$1" > "$CURRENT_POINTER"
}

owner_token_from_jar() {
  local jar="$1"
  [ -f "$jar" ] || return 0
  awk '$6 == "sa_owner" { token = $7 } END { if (token != "") print token }' "$jar"
}

json_get() {
  local file="$1"
  local expr="$2"
  local py="$REPO_ROOT/.venv/bin/python"
  if [ -x "$py" ]; then
    "$py" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"__builtins__": {}}, {"d": d}))' "$file" "$expr"
  else
    python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"__builtins__": {}}, {"d": d}))' "$file" "$expr"
  fi
}

wait_http_ok() {
  local url="$1"
  local attempts="${2:-40}"
  local i=0
  while [ "$i" -lt "$attempts" ]; do
    if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
      return 0
    fi
    i=$((i + 1))
    sleep 0.5
  done
  return 1
}

wait_http_contains() {
  local url="$1"
  local needle="$2"
  local attempts="${3:-40}"
  local i=0
  while [ "$i" -lt "$attempts" ]; do
    if curl -fsS --max-time 2 "$url" 2>/dev/null | grep -q "$needle"; then
      return 0
    fi
    i=$((i + 1))
    sleep 0.5
  done
  return 1
}
