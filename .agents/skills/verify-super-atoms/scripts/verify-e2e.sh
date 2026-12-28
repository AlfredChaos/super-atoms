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
