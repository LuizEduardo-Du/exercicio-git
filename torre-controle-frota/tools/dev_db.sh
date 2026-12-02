#!/usr/bin/env bash
# Sobe um PostgreSQL 16 + PostGIS LOCAL de desenvolvimento (porta 5433). Uso: tools/dev_db.sh [start|stop|reset]
set -euo pipefail
PGDATA=${PGDATA:-/tmp/torre-pg}
PGBIN=${PGBIN:-/usr/lib/postgresql/16/bin}
PORT=${PGPORT:-5433}
run() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }
case "${1:-start}" in
  stop)  run $PGBIN/pg_ctl -D "$PGDATA" stop -m fast || true ;;
  reset) "$0" stop; rm -rf "$PGDATA"; exec "$0" start ;;
  start)
    if [ ! -d "$PGDATA" ]; then
      mkdir -p "$PGDATA"; [ "$(id -u)" = 0 ] && chown postgres "$PGDATA"
      run $PGBIN/initdb -D "$PGDATA" -U postgres --auth=trust -E UTF8 >/dev/null
    fi
    run $PGBIN/pg_ctl -D "$PGDATA" -o "-p $PORT -k /tmp" -l "$PGDATA/log" -w start >/dev/null || true
    psql -h localhost -p $PORT -U postgres -tc "select 1 from pg_roles where rolname='torre_app'" | grep -q 1 || \
      psql -h localhost -p $PORT -U postgres -q -c "create role torre_app login password 'torre_app'"
    for db in torre torre_test; do
      psql -h localhost -p $PORT -U postgres -tc "select 1 from pg_database where datname='$db'" | grep -q 1 || \
        psql -h localhost -p $PORT -U postgres -q -c "create database $db"
    done
    echo "ok: postgresql://postgres@localhost:$PORT/torre  (app: torre_app/torre_app)" ;;
esac
