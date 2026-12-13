#!/bin/sh
set -eu

# Idempotently provision least-privilege PostgreSQL backup role (taskflow_backup).
# Uses verified PG 16.16 catalog signatures and grants NO SUPERUSER / BYPASSRLS / table SELECT.

RECONCILE_PASSWORDS="true"
REQUIRE_EXPLICIT="${POSTGRES_REQUIRE_EXPLICIT_PASSWORDS:-false}"

for arg in "$@"; do
    case "$arg" in
        --init-only) RECONCILE_PASSWORDS="false" ;;
        --reconcile-passwords) RECONCILE_PASSWORDS="true" ;;
        --require-explicit) REQUIRE_EXPLICIT="true" ;;
        *)
            echo "ERROR: Unknown argument '$arg'" >&2
            exit 1
            ;;
    esac
done

if [ "${APP_ENV:-}" = "production" ]; then
    REQUIRE_EXPLICIT="true"
fi

PG_ADMIN_USER="${POSTGRES_USER:-taskflow_migrator}"
PG_DB="${POSTGRES_DB:-taskflow}"
PG_BACKUP_USER="${PG_BACKUP_USER:-taskflow_backup}"
if [ "$REQUIRE_EXPLICIT" = "true" ] && [ "${BACKUP_ENABLED:-false}" = "true" ]; then
    case "${PG_BACKUP_PASSWORD:-}" in
        ""|"taskflow_backup_dev_password"|*REPLACE_WITH*|*replace_with*|*changeme*)
            echo "ERROR: Explicit non-default PG_BACKUP_PASSWORD is required when BACKUP_ENABLED=true in production" >&2
            exit 1
            ;;
    esac
fi
PG_BACKUP_PASSWORD="${PG_BACKUP_PASSWORD:-taskflow_backup_dev_password}"

psql -v ON_ERROR_STOP=1 --username "$PG_ADMIN_USER" --dbname "$PG_DB" \
    -v backup_user="$PG_BACKUP_USER" \
    -v backup_password="$PG_BACKUP_PASSWORD" \
    -v reconcile="$RECONCILE_PASSWORDS" <<'EOSQL'
SELECT format(
    'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;',
    :'backup_user',
    :'backup_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :'backup_user')
\gexec

SELECT format(
    'ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;',
    :'backup_user',
    :'backup_password'
)
WHERE :'reconcile' = 'true'
\gexec

SELECT format('GRANT pg_read_all_settings, pg_read_all_stats TO %I;', :'backup_user')
\gexec

SELECT format(
    'GRANT EXECUTE ON FUNCTION pg_catalog.pg_backup_start(text, boolean), pg_catalog.pg_backup_stop(boolean), pg_catalog.pg_switch_wal() TO %I;',
    :'backup_user'
)
\gexec

SELECT format('REVOKE ALL ON SCHEMA public FROM %I;', :'backup_user')
\gexec

SELECT format(
    'REVOKE ALL ON SCHEMA internal_security FROM %I;',
    :'backup_user'
)
WHERE EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'internal_security')
\gexec
EOSQL
