#!/bin/sh
set -eu

# Idempotently provision least-privilege PostgreSQL runtime roles:
# - taskflow_app (NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOBYPASSRLS)
# - taskflow_superadmin (NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOBYPASSRLS)
#
# By default (fresh initdb via /docker-entrypoint-initdb.d/01-init-roles.sh), existing role passwords
# are never altered. Pass --reconcile-passwords explicitly to update existing login role passwords.

RECONCILE_PASSWORDS="false"
REQUIRE_EXPLICIT="${POSTGRES_REQUIRE_EXPLICIT_PASSWORDS:-false}"

for arg in "$@"; do
    case "$arg" in
        --reconcile-passwords) RECONCILE_PASSWORDS="true" ;;
        --require-explicit) REQUIRE_EXPLICIT="true" ;;
        *)
            echo "ERROR: Unknown argument '$arg' (supported: --reconcile-passwords, --require-explicit)" >&2
            exit 1
            ;;
    esac
done

if [ "${APP_ENV:-}" = "production" ]; then
    REQUIRE_EXPLICIT="true"
fi

PG_ADMIN_USER="${POSTGRES_USER:-taskflow_migrator}"
PG_DB="${POSTGRES_DB:-taskflow}"
PG_APP_USER="${POSTGRES_APP_USER:-taskflow_app}"
PG_SUPERADMIN_USER="${POSTGRES_SUPERADMIN_USER:-taskflow_superadmin}"

validate_identifier() {
    case "$1" in
        ''|*[!a-zA-Z0-9_]*)
            echo "ERROR: Invalid PostgreSQL role identifier '$1'" >&2
            exit 1
            ;;
    esac
}

is_disallowed_password() {
    pw="$1"
    lower_pw="$(printf '%s' "$pw" | tr '[:upper:]' '[:lower:]')"
    case "$lower_pw" in
        ""|"taskflow_dev_password"|"taskflow_app_dev_password"|"taskflow_superadmin_dev_password"|"taskflow_backup_dev_password"|"postgres"|"password"|"changeme"|"secret")
            return 0
            ;;
        *replace_with*|*change-me*|*your-secret*|*dev-secret*|*example-secret*)
            return 0
            ;;
    esac
    return 1
}

validate_identifier "$PG_APP_USER"
validate_identifier "$PG_SUPERADMIN_USER"

if [ "$REQUIRE_EXPLICIT" = "true" ]; then
    if is_disallowed_password "${POSTGRES_APP_PASSWORD:-}"; then
        echo "ERROR: Explicit non-default POSTGRES_APP_PASSWORD is required" >&2
        exit 1
    fi
    if is_disallowed_password "${POSTGRES_SUPERADMIN_PASSWORD:-}"; then
        echo "ERROR: Explicit non-default POSTGRES_SUPERADMIN_PASSWORD is required" >&2
        exit 1
    fi
    PG_APP_PW="$POSTGRES_APP_PASSWORD"
    PG_SA_PW="$POSTGRES_SUPERADMIN_PASSWORD"
else
    PG_APP_PW="${POSTGRES_APP_PASSWORD:-taskflow_app_dev_password}"
    PG_SA_PW="${POSTGRES_SUPERADMIN_PASSWORD:-taskflow_superadmin_dev_password}"
fi

psql -v ON_ERROR_STOP=1 --username "$PG_ADMIN_USER" --dbname "$PG_DB" \
    -v pg_db="$PG_DB" \
    -v app_user="$PG_APP_USER" \
    -v app_password="$PG_APP_PW" \
    -v sa_user="$PG_SUPERADMIN_USER" \
    -v sa_password="$PG_SA_PW" \
    -v reconcile="$RECONCILE_PASSWORDS" <<'EOSQL'
SELECT format(
    'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;',
    :'app_user',
    :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :'app_user')
\gexec

SELECT format(
    'ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;',
    :'app_user',
    :'app_password'
)
WHERE :'reconcile' = 'true'
\gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO %I;', :'pg_db', :'app_user')
\gexec
SELECT format('GRANT USAGE ON SCHEMA public TO %I;', :'app_user')
\gexec
SELECT format(
    'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I;',
    :'app_user'
)
\gexec
SELECT format(
    'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO %I;',
    :'app_user'
)
\gexec

SELECT format(
    'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;',
    :'sa_user',
    :'sa_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :'sa_user')
\gexec

SELECT format(
    'ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;',
    :'sa_user',
    :'sa_password'
)
WHERE :'reconcile' = 'true'
\gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO %I;', :'pg_db', :'sa_user')
\gexec
SELECT format('GRANT USAGE ON SCHEMA public TO %I;', :'sa_user')
\gexec
EOSQL

if [ "$RECONCILE_PASSWORDS" = "true" ]; then
    echo "PostgreSQL runtime roles reconciled (app=${PG_APP_USER}, superadmin=${PG_SUPERADMIN_USER}, passwords redacted)."
else
    echo "PostgreSQL runtime roles verified (app=${PG_APP_USER}, superadmin=${PG_SUPERADMIN_USER}, existing passwords preserved)."
fi
