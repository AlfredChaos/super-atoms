#!/usr/bin/env bash
# Drive one mapped feature journey with a real headless browser (Playwright).
# Usage: scripts/drive.sh --feature <name> [--evidence-dir DIR] [--run-id ID]
#
# Features with drivers in this S1 seed:
#   publish-atomsdb  preview -> publish <slug> -> app Host -> atomsdb write/reload -> unpublish 404
#   eval-or-canvas   /eval Eval 2.0 page + workspace World Canvas smoke
#   pages            real-stack UI page sweep (1280x900 + 390x844 narrow, a11y, Agents, Console NeedsYou OAuth)
#
# Other mapped features report a clear precondition/blocker failure (never a
# silent pass): see features/*.md.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"

FEATURE="publish-atomsdb"
EVIDENCE_DIR="$DEFAULT_EVIDENCE_DIR"
RUN_ID=""

while [ $# -gt 0 ]; do
  case "$1" in
    --feature) FEATURE="${2:-}"; shift 2 ;;
    --evidence-dir) EVIDENCE_DIR="${2:-}"; shift 2 ;;
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    -h|--help)
      sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

RUN_DIR="$(resolve_run_dir "$RUN_ID")"
load_run "$RUN_DIR"
set -a
# shellcheck disable=SC1090
source "$RUN_DIR/env.sh"
set +a

mkdir -p "$EVIDENCE_DIR"
info "driving feature=$FEATURE run=$RUN_ID evidence=$EVIDENCE_DIR"
exec node "$SCRIPT_DIR/drive.mjs" \
  --feature "$FEATURE" \
  --evidence-dir "$EVIDENCE_DIR" \
  --run-dir "$RUN_DIR" \
  --web-url "http://localhost:$WEB_PORT" \
  --app-domain "$APP_DOMAIN"
