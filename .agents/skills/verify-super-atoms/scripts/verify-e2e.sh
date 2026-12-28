#!/usr/bin/env bash
# One-command happy path: launch -> doctor -> drive one feature -> cleanup.
# Always attempts cleanup after launch; never deletes evidence.
#
# Usage: scripts/verify-e2e.sh [--feature publish-atomsdb] [--evidence-dir DIR]
#                             [--run-id ID]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"

FEATURE="publish-atomsdb"
EVIDENCE_DIR="$DEFAULT_EVIDENCE_DIR"
RUN_ID="verify-e2e-$(date +%Y%m%d-%H%M%S)-$$"

while [ $# -gt 0 ]; do
  case "$1" in
    --feature) FEATURE="${2:-}"; shift 2 ;;
    --evidence-dir) EVIDENCE_DIR="${2:-}"; shift 2 ;;
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    -h|--help)
      sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

mkdir -p "$EVIDENCE_DIR"
LOG="$EVIDENCE_DIR/e2e-commands.txt"
: > "$LOG"
OVERALL=0

log() { echo "$*" | tee -a "$LOG"; }

run_stage() {
  local name="$1"
  shift
  log ""
  log "### stage: $name"
  log "\$ $*"
  set +e
  "$@" 2>&1 | tee -a "$LOG"
  local code=${PIPESTATUS[0]}
  set -e
  log "exit=$code"
  if [ "$code" -ne 0 ]; then
    log "stage $name failed (exit=$code)"
    OVERALL=1
    return "$code"
  fi
  return 0
}

snapshot_environment() {
  local run_dir="$VERIFY_ROOT/$RUN_ID"
  [ -f "$run_dir/env.sh" ] || return 0
  set -a
  # shellcheck disable=SC1090
  source "$run_dir/env.sh"
  set +a
  {
    echo "run_id=$RUN_ID"
    echo "date_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "git_head=$(git -C "$REPO_ROOT" rev-parse HEAD)"
    echo "git_branch=$(git -C "$REPO_ROOT" branch --show-current)"
    echo "uname=$(uname -srm)"
    echo "node=$(node -v)"
    echo "npm=$(npm -v)"
    echo "pnpm=$(pnpm -v)"
    echo "uv=$(uv --version)"
    echo "psql=$(psql --version)"
    echo "playwright_cli=$(/Users/alfredchaos/.local/bin/playwright --version 2>&1 | head -1)"
    echo "playwright_module=$(node -e 'console.log(require("/Users/alfredchaos/.local/lib/node_modules/playwright/package.json").version)')"
    echo "ports: web=$WEB_PORT sandbox=$SANDBOX_PORT postgres=$PG_PORT db=$PG_DB pg_mode=$PG_MODE"
    echo "--- /health/ready ---"
    curl -sS --max-time 5 "http://127.0.0.1:$WEB_PORT/health/ready"; echo
    echo "--- sandbox /healthz ---"
    curl -sS --max-time 5 "http://127.0.0.1:$SANDBOX_PORT/healthz"; echo
    echo "--- /health/live ---"
    curl -sS --max-time 5 "http://127.0.0.1:$WEB_PORT/health/live"; echo
    echo "--- frontend dist ---"
    ls -la "$REPO_ROOT/frontend/dist/index.html"
    echo "--- sandbox npm cache ---"
    if [ -d "$REPO_ROOT/builder_sandbox/.cache/npm-cache" ]; then echo "present"; else echo "absent (warm with: cd builder_sandbox && npm run warm-cache)"; fi
    echo "--- runner pids (captured before cleanup) ---"
    for s in web worker sandbox; do echo "$s=$(cat "$run_dir/pids/$s.pid" 2>/dev/null || echo unknown)"; done
  } > "$EVIDENCE_DIR/environment.txt"
  log "environment snapshot saved: $EVIDENCE_DIR/environment.txt"
}

cleanup_run() {
  log ""
  log "### stage: cleanup"
  log "\$ $SCRIPT_DIR/cleanup.sh --run-id $RUN_ID"
  set +e
  "$SCRIPT_DIR/cleanup.sh" --run-id "$RUN_ID" 2>&1 | tee -a "$LOG"
  local code=${PIPESTATUS[0]}
  set -e
  log "exit=$code"
  if [ "$code" -ne 0 ]; then OVERALL=1; fi
}

trap cleanup_run EXIT

run_stage "launch" "$SCRIPT_DIR/launch.sh" --run-id "$RUN_ID" || exit 1

log ""
log "### stage: doctor"
log "\$ $SCRIPT_DIR/doctor.sh --run-id $RUN_ID"
set +e
"$SCRIPT_DIR/doctor.sh" --run-id "$RUN_ID" 2>&1 | tee -a "$LOG" "$EVIDENCE_DIR/doctor-ok.txt"
DOCTOR_CODE=${PIPESTATUS[0]}
set -e
log "exit=$DOCTOR_CODE"
if [ "$DOCTOR_CODE" -ne 0 ]; then OVERALL=1; fi

if [ "$OVERALL" -eq 0 ]; then
  snapshot_environment
fi

if [ "$OVERALL" -eq 0 ]; then
  run_stage "drive" "$SCRIPT_DIR/drive.sh" --feature "$FEATURE" --evidence-dir "$EVIDENCE_DIR" --run-id "$RUN_ID" || OVERALL=1
fi

# Trigger cleanup explicitly so we can report its exit before EXIT trap runs.
trap - EXIT
cleanup_run

if [ -f "$EVIDENCE_DIR/run.md" ] || [ -f "$EVIDENCE_DIR/result.json" ]; then
  log ""
  log "evidence preserved in $EVIDENCE_DIR:"
  ls -la "$EVIDENCE_DIR" | tee -a "$LOG"
fi

exit "$OVERALL"
