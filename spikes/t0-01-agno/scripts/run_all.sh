#!/usr/bin/env bash
# Run every T0-01 acceptance check and write evidence files under evidence/.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .tmp evidence
export AGNO_TELEMETRY=false
: "${DEEPSEEK_API_KEY:=${DEEPSEEK_OFFICE_KEY:-}}"
if [ -z "${DEEPSEEK_API_KEY}" ]; then
  echo "DEEPSEEK_API_KEY (or DEEPSEEK_OFFICE_KEY) must be set" >&2
  exit 1
fi
export DEEPSEEK_API_KEY

START_TS=$(date +%s)

./scripts/acceptance_hitl.sh

./scripts/pg_up.sh >/dev/null

( SPIKE_URL="${SPIKE_URL:-http://127.0.0.1:8765}"; ./scripts/run_server.sh > .tmp/server_coexist.log 2>&1 & echo $! > .tmp/server.pid )
for _ in $(seq 1 80); do curl -sS -m 0.5 "${SPIKE_URL:-http://127.0.0.1:8765}/health" >/dev/null 2>&1 && break; sleep 0.25; done
.venv/bin/python scripts/coexist_test.py | tee evidence/coexist.txt
kill -9 "$(cat .tmp/server.pid)" 2>/dev/null || true

.venv/bin/python scripts/schema_test.py | tee evidence/schema.txt
.venv/bin/python scripts/skills_test.py | tee evidence/skills.txt
.venv/bin/python scripts/hitl_paths_test.py | tee evidence/hitl_paths.txt
.venv/bin/python scripts/dynamic_agent_test.py | tee evidence/dynamic_agent.txt
.venv/bin/python scripts/migration_check.py | tee evidence/migrations.txt

echo "elapsed_seconds=$(( $(date +%s) - START_TS ))"
echo "ALL_T0_01_ACCEPTANCE=PASS"
