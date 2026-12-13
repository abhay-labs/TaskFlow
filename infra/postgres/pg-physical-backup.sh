#!/usr/bin/env bash
set -euo pipefail

# Physical PostgreSQL base backup runner (executes INSIDE postgres container as OS user postgres).
# Connects cleanly over local Unix socket using least-privilege role taskflow_backup
# (NOSUPERUSER, NOBYPASSRLS, NOREPLICATION) so $PGDATA is read safely without broad DB grants.

if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: pg-physical-backup.sh must run as non-root OS user postgres, not root" >&2
    exit 1
fi

METRICS_DIR="${WAL_METRICS_DIR:-/var/lib/postgresql/wal-status}"
METRICS_FILE="${METRICS_DIR}/pg_physical_basebackup_metrics.prom"
STATE_FILE="${METRICS_DIR}/pg_physical_basebackup.state"
LOCK_FILE="${METRICS_DIR}/pg_physical_backup.lock"
PGDATA_DIR="${PGDATA:-/var/lib/postgresql/data}"

mkdir -p "$METRICS_DIR"

read_val() {
    local k="$1"
    if [ -f "$STATE_FILE" ]; then
        awk -F= -v key="$k" '$1==key { v=$2 } END { print (v=="" ? 0 : v) }' "$STATE_FILE"
    else
        echo 0
    fi
}

write_metrics() {
    local last_success="$1"
    local fail_total="$2"
    local duration="$3"
    printf 'last_success=%s\nfailures=%s\nduration=%s\n' "$last_success" "$fail_total" "$duration" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"

    cat > "${METRICS_FILE}.tmp" <<EOF
# HELP taskflow_pg_physical_basebackup_last_success_unixtime Unix timestamp of last verified physical wal-g base backup.
# TYPE taskflow_pg_physical_basebackup_last_success_unixtime gauge
taskflow_pg_physical_basebackup_last_success_unixtime ${last_success}
# HELP taskflow_pg_physical_basebackup_failures_total Cumulative failed PostgreSQL physical base backup runs.
# TYPE taskflow_pg_physical_basebackup_failures_total counter
taskflow_pg_physical_basebackup_failures_total ${fail_total}
# HELP taskflow_pg_physical_basebackup_duration_seconds Duration of last completed physical wal-g base backup in seconds.
# TYPE taskflow_pg_physical_basebackup_duration_seconds gauge
taskflow_pg_physical_basebackup_duration_seconds ${duration}
EOF
    mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
}

START_TS="$(date +%s)"
JOB_STATUS="failed"

on_exit() {
    if [ "$JOB_STATUS" = "failed" ]; then
        local prev_last fail_cnt dur
        prev_last="$(read_val last_success)"
        fail_cnt="$(( $(read_val failures) + 1 ))"
        dur="$(( $(date +%s) - START_TS ))"
        write_metrics "$prev_last" "$fail_cnt" "$dur"
    fi
}
trap on_exit EXIT

exec 200>"$LOCK_FILE"
if ! flock -n 200; then
    echo "WARNING: Another pg-physical-backup run is already active; skipping overlap" >&2
    JOB_STATUS="skipped"
    exit 0
fi

if [ "${BACKUP_ENABLED:-false}" != "true" ]; then
    echo "ERROR: Refusing pg-physical-backup because BACKUP_ENABLED != true" >&2
    exit 1
fi
if [ -z "${WALG_S3_PREFIX:-}" ]; then
    echo "ERROR: WALG_S3_PREFIX must be configured for wal-g backup-push" >&2
    exit 1
fi
if [ -z "${WALG_LIBSODIUM_KEY:-}" ] && [ -z "${WALG_LIBSODIUM_KEY_PATH:-}" ]; then
    echo "ERROR: WALG_LIBSODIUM_KEY or WALG_LIBSODIUM_KEY_PATH is required (unencrypted base backup forbidden)" >&2
    exit 1
fi
if [ -n "${WALG_LIBSODIUM_KEY_PATH:-}" ] && [ ! -r "$WALG_LIBSODIUM_KEY_PATH" ]; then
    echo "ERROR: Readable WALG_LIBSODIUM_KEY_PATH not found" >&2
    exit 1
fi

export PGHOST="${PGHOST:-/var/run/postgresql}"
export PGPORT="${PGPORT:-5432}"
export PGDATABASE="${POSTGRES_DB:-taskflow}"
export PGUSER="${PG_BACKUP_USER:-taskflow_backup}"
export PGPASSWORD="${PG_BACKUP_PASSWORD:-}"
export WALG_UPLOAD_CONCURRENCY="${WALG_UPLOAD_CONCURRENCY:-2}"

if ! pg_isready -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" >/dev/null 2>&1; then
    echo "ERROR: PostgreSQL not ready for least-privilege backup role '${PGUSER}'" >&2
    exit 1
fi

PRECHECK_TIMEOUT="${PG_BASEBACKUP_PRECHECK_TIMEOUT:-20}"
if ! timeout -k 5 "$PRECHECK_TIMEOUT" /usr/local/bin/wal-g st check read >/dev/null 2>&1; then
    echo "ERROR: Offsite S3/WAL-G storage unreachable (st check read failed/timed out after ${PRECHECK_TIMEOUT}s)" >&2
    exit 1
fi

BEFORE_JSON="$(timeout -k 5 "$PRECHECK_TIMEOUT" /usr/local/bin/wal-g backup-list --json 2>/dev/null || echo '[]')"
BEFORE_NAMES="$(printf '%s' "$BEFORE_JSON" | jq -r '[.[] | (.backup_name // .BackupName // empty)] | @tsv' 2>/dev/null || true)"

MAX_ATTEMPTS="${PG_BASEBACKUP_MAX_ATTEMPTS:-2}"
RETRY_SLEEP="${PG_BASEBACKUP_RETRY_SLEEP:-5}"
attempt=1
pushed=false
while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
    if /usr/local/bin/wal-g backup-push "$PGDATA_DIR"; then
        pushed=true
        break
    fi
    echo "WARNING: wal-g backup-push attempt ${attempt}/${MAX_ATTEMPTS} failed" >&2
    if [ "$attempt" -lt "$MAX_ATTEMPTS" ]; then
        sleep "$RETRY_SLEEP"
    fi
    attempt="$(( attempt + 1 ))"
done

if [ "$pushed" != "true" ]; then
    echo "ERROR: wal-g backup-push exhausted ${MAX_ATTEMPTS} attempt(s)" >&2
    exit 1
fi

# Strictly verify the new base backup sentinel exists in detail listing with non-empty metadata.
DETAIL_JSON="$(/usr/local/bin/wal-g backup-list --detail --json)"
LATEST_NAME="$(printf '%s' "$DETAIL_JSON" | jq -r 'if length > 0 then (.[-1] | (.backup_name // .BackupName // "")) else "" end')"
LATEST_FINISH="$(printf '%s' "$DETAIL_JSON" | jq -r 'if length > 0 then (.[-1] | (.finish_time // .FinishTime // .time // .Time // "")) else "" end')"

if [ -z "$LATEST_NAME" ] || [ -z "$LATEST_FINISH" ]; then
    echo "ERROR: Base backup sentinel verification failed: wal-g backup-list returned empty metadata" >&2
    exit 1
fi

if printf '%s\n' "$BEFORE_NAMES" | tr '\t' '\n' | grep -Fxq "$LATEST_NAME"; then
    echo "ERROR: Base backup sentinel verification failed: latest backup '${LATEST_NAME}' existed prior to run" >&2
    exit 1
fi

END_TS="$(date +%s)"
CUR_FAIL="$(read_val failures)"
write_metrics "$END_TS" "$CUR_FAIL" "$(( END_TS - START_TS ))"
JOB_STATUS="success"
echo "Verified physical base backup '${LATEST_NAME}' completed in $(( END_TS - START_TS ))s"
