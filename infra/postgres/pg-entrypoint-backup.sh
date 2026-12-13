#!/usr/bin/env bash
set -euo pipefail

# PostgreSQL container entrypoint wrapper that launches non-root supercronic as OS user postgres
# strictly when BACKUP_ENABLED=true and the container is starting the postgres server.
# Local dev (BACKUP_ENABLED=false) delegates directly to docker-entrypoint.sh untouched.

METRICS_DIR="${WAL_METRICS_DIR:-/var/lib/postgresql/wal-status}"
METRICS_FILE="${METRICS_DIR}/pg_physical_basebackup_metrics.prom"
CRON_FILE="${METRICS_DIR}/basebackup.cron"

mkdir -p "$METRICS_DIR"
if [ "$(id -u)" -eq 0 ]; then
    chown -R postgres:postgres "$METRICS_DIR"
fi

is_postgres_server_cmd=false
if [ "${1:-}" = "postgres" ] || [ "${1#-}" != "${1:-}" ]; then
    is_postgres_server_cmd=true
fi

if [ "$is_postgres_server_cmd" = "true" ] && [ "${BACKUP_ENABLED:-false}" = "true" ] && [ "${PG_BASEBACKUP_SCHEDULER:-true}" = "true" ]; then
    if [ ! -f "$METRICS_FILE" ]; then
        cat > "${METRICS_FILE}.tmp" <<'EOF'
# HELP taskflow_pg_physical_basebackup_last_success_unixtime Unix timestamp of last verified physical wal-g base backup.
# TYPE taskflow_pg_physical_basebackup_last_success_unixtime gauge
taskflow_pg_physical_basebackup_last_success_unixtime 0
# HELP taskflow_pg_physical_basebackup_failures_total Cumulative failed PostgreSQL physical base backup runs.
# TYPE taskflow_pg_physical_basebackup_failures_total counter
taskflow_pg_physical_basebackup_failures_total 0
# HELP taskflow_pg_physical_basebackup_duration_seconds Duration of last completed physical wal-g base backup in seconds.
# TYPE taskflow_pg_physical_basebackup_duration_seconds gauge
taskflow_pg_physical_basebackup_duration_seconds 0
EOF
        mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
        if [ "$(id -u)" -eq 0 ]; then
            chown postgres:postgres "$METRICS_FILE"
        fi
    fi

    CRON_EXPR="${PG_BASEBACKUP_CRON:-0 2 * * *}"
    printf '# Scheduled non-root physical WAL-G base backup\n%s /usr/local/bin/pg-physical-backup.sh\n' "$CRON_EXPR" > "${CRON_FILE}.tmp"
    mv "${CRON_FILE}.tmp" "$CRON_FILE"
    if [ "$(id -u)" -eq 0 ]; then
        chown postgres:postgres "$CRON_FILE"
        su-exec postgres supercronic -quiet "$CRON_FILE" &
    else
        supercronic -quiet "$CRON_FILE" &
    fi
fi

exec /usr/local/bin/docker-entrypoint.sh "$@"
