#!/bin/sh
set -eu

# Idempotently provision least-privilege PostgreSQL backup role (taskflow_backup).
# Uses verified PG 16.16 catalog signatures and grants NO SUPERUSER / BYPASSRLS / table SELECT.

PG_ADMIN_USER="${POSTGRES_USER:-taskflow_migrator}"
PG_DB="${POSTGRES_DB:-taskflow}"
PG_BACKUP_USER="${PG_BACKUP_USER:-taskflow_backup}"
PG_BACKUP_PASSWORD="${PG_BACKUP_PASSWORD:-taskflow_backup_dev_password}"

psql -v ON_ERROR_STOP=1 --username "$PG_ADMIN_USER" --dbname "$PG_DB" \
    -v backup_user="$PG_BACKUP_USER" \
    -v backup_password="$PG_BACKUP_PASSWORD" <<'EOSQL'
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
