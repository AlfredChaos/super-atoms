#!/usr/bin/env bash
# Start a disposable local PostgreSQL cluster for the spike (data in .tmp/pgdata).
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${SPIKE_PG_PORT:-55439}"
DB="${SPIKE_PG_DB:-spike_t0_01}"
DATA=".tmp/pgdata"
if [ ! -d "$DATA" ]; then
  mkdir -p .tmp
  initdb -D "$DATA" -U postgres --auth=trust >/dev/null
fi
if ! pg_isready -h 127.0.0.1 -p "$PORT" >/dev/null 2>&1; then
  pg_ctl -D "$DATA" -o "-p $PORT -k /tmp" -l .tmp/pg.log start >/dev/null
  for _ in $(seq 1 20); do
    pg_isready -h 127.0.0.1 -p "$PORT" >/dev/null 2>&1 && break
    sleep 0.25
  done
fi
if ! psql -h 127.0.0.1 -p "$PORT" -U postgres -lqt | cut -d '|' -f 1 | grep -qw "$DB"; then
  createdb -h 127.0.0.1 -p "$PORT" -U postgres "$DB"
fi
echo "postgres ready: postgresql+psycopg://postgres@127.0.0.1:$PORT/$DB"
