#!/usr/bin/env bash
# Start the spike service (AgentOS base_app + custom /health + custom SSE + HITL API).
set -euo pipefail
cd "$(dirname "$0")/.."
export AGNO_TELEMETRY=false
if [ -z "${DEEPSEEK_API_KEY:-}" ] && [ -n "${DEEPSEEK_OFFICE_KEY:-}" ]; then
  export DEEPSEEK_API_KEY="$DEEPSEEK_OFFICE_KEY"
fi
PORT="${SPIKE_PORT:-8765}"
HOST="${SPIKE_HOST:-127.0.0.1}"
exec .venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT" --log-level info
