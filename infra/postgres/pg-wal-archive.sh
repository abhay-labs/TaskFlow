#!/usr/bin/env bash
set -euo pipefail

# Fail-closed PostgreSQL WAL archiving wrapper for WAL-G -> offsite S3 (via s3_egress_proxy).
# Usage in postgresql.conf / flags: archive_command = '/usr/local/bin/pg-wal-archive.sh %p %f'

WAL_PATH="${1:-}"
WAL_FILE="${2:-}"
METRICS_DIR="${WAL_METRICS_DIR:-/var/lib/postgresql/wal-status}"
METRICS_FILE="${METRICS_DIR}/pg_wal_metrics.prom"
STATE_FILE="${METRICS_DIR}/wal_counters.state"

if [ -z "$WAL_PATH" ] || [ -z "$WAL_FILE" ]; then
    echo "ERROR: pg-wal-archive.sh requires <wal_path> <wal_filename>" >&2
    exit 1
fi

mkdir -p "$METRICS_DIR"

read_counter() {
    local key="$1"
    if [ -f "$STATE_FILE" ]; then
        awk -F= -v k="$key" '$1 == k { val=$2 } END { print (val == "" ? 0 : val) }' "$STATE_FILE"
    else
        echo 0
    fi
}

write_metrics() {
    local success_total="$1"
    local fail_total="$2"
    local last_success="$3"
    local lag_seconds="0"
    local now_ts
    now_ts="$(date +%s)"
    if [ "$last_success" -gt 0 ]; then
        lag_seconds="$(( now_ts - last_success ))"
    fi

    local wal_dir="${PGDATA:-/var/lib/postgresql/data}/pg_wal"
    local disk_ratio="0"
    if [ -d "$wal_dir" ]; then
        disk_ratio="$(df -P "$wal_dir" | awk 'NR==2 { gsub("%", "", $5); printf "%.4f", ($5 / 100.0) }')"
    fi

    printf 'success=%s\nfail=%s\nlast_success=%s\n' "$success_total" "$fail_total" "$last_success" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"

    cat > "${METRICS_FILE}.tmp" <<EOF
# HELP taskflow_pg_wal_last_success_unixtime Unix timestamp of last successful offsite WAL upload.
# TYPE taskflow_pg_wal_last_success_unixtime gauge
taskflow_pg_wal_last_success_unixtime ${last_success}
# HELP taskflow_pg_wal_archive_success_total Cumulative successful WAL segment uploads.
# TYPE taskflow_pg_wal_archive_success_total counter
taskflow_pg_wal_archive_success_total ${success_total}
# HELP taskflow_pg_wal_archive_failures_total Cumulative failed WAL segment uploads.
# TYPE taskflow_pg_wal_archive_failures_total counter
taskflow_pg_wal_archive_failures_total ${fail_total}
# HELP taskflow_pg_wal_disk_usage_ratio Filesystem utilization ratio for pg_wal.
# TYPE taskflow_pg_wal_disk_usage_ratio gauge
taskflow_pg_wal_disk_usage_ratio ${disk_ratio}
EOF
    mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
}

record_failure() {
    local s f l
    s="$(read_counter success)"
    f="$(( $(read_counter fail) + 1 ))"
    l="$(read_counter last_success)"
    write_metrics "$s" "$f" "$l"
}

# Fail closed: archive_mode=on without BACKUP_ENABLED=true, encryption key, or S3 prefix MUST fail.
if [ "${BACKUP_ENABLED:-false}" != "true" ]; then
    echo "ERROR: Refusing WAL archive because BACKUP_ENABLED != true" >&2
    record_failure
    exit 1
fi

if [ -z "${WALG_S3_PREFIX:-}" ]; then
    echo "ERROR: WALG_S3_PREFIX must be configured when WAL archiving is enabled" >&2
    record_failure
    exit 1
fi

if [ -z "${WALG_LIBSODIUM_KEY:-}" ] && [ -z "${WALG_LIBSODIUM_KEY_PATH:-}" ]; then
    echo "ERROR: WALG_LIBSODIUM_KEY or WALG_LIBSODIUM_KEY_PATH is required (unencrypted WAL upload forbidden)" >&2
    record_failure
    exit 1
fi

if [ -n "${WALG_LIBSODIUM_KEY_PATH:-}" ] && [ ! -r "$WALG_LIBSODIUM_KEY_PATH" ]; then
    echo "ERROR: Readable WALG_LIBSODIUM_KEY_PATH not found" >&2
    record_failure
    exit 1
fi

if ! /usr/local/bin/wal-g wal-push "$WAL_PATH"; then
    echo "ERROR: wal-g wal-push failed for ${WAL_FILE}; PostgreSQL will retain and retry segment" >&2
    record_failure
    exit 1
fi

s="$(( $(read_counter success) + 1 ))"
f="$(read_counter fail)"
now_ts="$(date +%s)"
write_metrics "$s" "$f" "$now_ts"
exit 0
