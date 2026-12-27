#!/usr/bin/env bash
# Stop the disposable local PostgreSQL cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -d .tmp/pgdata ]; then
  pg_ctl -D .tmp/pgdata stop -m fast >/dev/null 2>&1 || true
fi
echo "postgres stopped"
