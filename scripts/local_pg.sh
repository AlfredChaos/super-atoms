#!/usr/bin/env bash
# Disposable local PostgreSQL 16 cluster for development/acceptance (no Docker).
# Usage: ./scripts/local_pg.sh start|stop|status
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="$ROOT/.tmp/pgdata"
SOCKET_DIR="$ROOT/.tmp"
LOG_FILE="$ROOT/.tmp/postgres.log"
PORT="${PGPORT:-55432}"
DB_NAME="${PGDATABASE:-super_atoms}"
CMD="${1:-start}"

case "$CMD" in
  start)
    mkdir -p "$SOCKET_DIR"
    if [ ! -f "$DATA_DIR/PG_VERSION" ]; then
      initdb -D "$DATA_DIR" -U postgres --auth=trust --encoding=UTF8 --locale=C >/dev/null
    fi
    if ! pg_ctl -D "$DATA_DIR" status >/dev/null 2>&1; then
      pg_ctl -D "$DATA_DIR" -l "$LOG_FILE" -o "-p $PORT -k $SOCKET_DIR -c listen_addresses=127.0.0.1" start >/dev/null
    fi
    if ! psql -h 127.0.0.1 -p "$PORT" -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -q 1; then
      createdb -h 127.0.0.1 -p "$PORT" -U postgres "$DB_NAME"
    fi
    echo "export DATABASE_URL='postgresql://postgres@127.0.0.1:$PORT/$DB_NAME'"
    ;;
  stop)
    if [ -f "$DATA_DIR/PG_VERSION" ]; then
      pg_ctl -D "$DATA_DIR" stop -m fast >/dev/null 2>&1 || true
    fi
    ;;
  status)
    pg_ctl -D "$DATA_DIR" status || true
    ;;
  *)
    echo "usage: $0 start|stop|status" >&2
    exit 2
    ;;
esac
