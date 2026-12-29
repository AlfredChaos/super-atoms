#!/usr/bin/env bash
# Run TLC model checks for the Super Atoms formal specs.
#
# Usage:
#   ./formal/run-tlc.sh               # run every spec (ConversationQueue, HitlResume, PublishPointer, TicketLifecycle, IssueDag)
#   ./formal/run-tlc.sh HitlResume    # run one spec
#
# Requirements: Java 21 (JAVA_BIN overrides the default Homebrew path).
# Downloads tla2tools.jar into formal/tools/ on first run (gitignored).
set -euo pipefail

cd "$(dirname "$0")"

JAVA_BIN="${JAVA_BIN:-/opt/homebrew/opt/openjdk@21/bin/java}"
if [ ! -x "$JAVA_BIN" ]; then
  JAVA_BIN="$(command -v java || true)"
fi
if [ -z "${JAVA_BIN:-}" ] || [ ! -x "$JAVA_BIN" ]; then
  echo "Java 21 not found. Set JAVA_BIN=/path/to/java (OpenJDK 21)." >&2
  exit 1
fi

JAR="tools/tla2tools.jar"
TLA2TOOLS_URL="${TLA2TOOLS_URL:-https://github.com/tlaplus/tlaplus/releases/latest/download/tla2tools.jar}"
if [ ! -f "$JAR" ]; then
  mkdir -p tools
  echo "Downloading tla2tools.jar..."
  curl -fsSL -o "$JAR" "$TLA2TOOLS_URL"
fi

METADIR="$(mktemp -d "${TMPDIR:-/tmp}/super-atoms-tlc.XXXXXX")"
trap 'rm -rf "$METADIR"' EXIT

if [ "$#" -gt 0 ]; then
  SPECS=("$@")
else
  SPECS=(ConversationQueue HitlResume PublishPointer TicketLifecycle IssueDag)
fi

status=0
for spec in "${SPECS[@]}"; do
  echo "== TLC ${spec} =="
  if ! "$JAVA_BIN" -XX:+UseParallelGC -cp "$JAR" tlc2.TLC \
      -config "${spec}.cfg" -metadir "$METADIR" -workers auto "${spec}.tla"; then
    status=1
  fi
done
exit "$status"
