#!/usr/bin/env bash
set -euo pipefail

# Version-aware MinIO backup into encrypted offsite restic repository using disk-backed staging.

METRICS_DIR="${BACKUP_METRICS_DIR:-/var/lib/taskflow-backup/metrics}"
METRICS_FILE="${METRICS_DIR}/minio_metrics.prom"
STATE_FILE="${METRICS_DIR}/minio_counters.state"
STAGING_BASE="${BACKUP_STAGING_DIR:-${TMPDIR:-/var/lib/taskflow-backup/staging}}"
LOCK_FILE="${STAGING_BASE}/.minio-backup.lock"
STAGING_DIR="${STAGING_BASE}/minio-staging-$$"

mkdir -p "$METRICS_DIR" "$STAGING_BASE"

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
    local consec_fail="$2"
    local duration="$3"
    printf 'last_success=%s\nconsec_fail=%s\nduration=%s\n' "$last_success" "$consec_fail" "$duration" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"

    cat > "${METRICS_FILE}.tmp" <<EOF
# HELP taskflow_minio_snapshot_last_success_unixtime Unix timestamp of last successful MinIO snapshot completion.
# TYPE taskflow_minio_snapshot_last_success_unixtime gauge
taskflow_minio_snapshot_last_success_unixtime ${last_success}
# HELP taskflow_minio_snapshot_consecutive_failures Consecutive failed MinIO backup runs.
# TYPE taskflow_minio_snapshot_consecutive_failures gauge
taskflow_minio_snapshot_consecutive_failures ${consec_fail}
# HELP taskflow_minio_snapshot_duration_seconds Duration of the last completed MinIO backup run in seconds.
# TYPE taskflow_minio_snapshot_duration_seconds gauge
taskflow_minio_snapshot_duration_seconds ${duration}
EOF
    mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
}

START_TS="$(date +%s)"
JOB_STATUS="failed"

on_exit() {
    rm -rf "$STAGING_DIR"
    if [ "$JOB_STATUS" = "failed" ]; then
        local prev_last prev_fail dur
        prev_last="$(read_val last_success)"
        prev_fail="$(( $(read_val consec_fail) + 1 ))"
        dur="$(( $(date +%s) - START_TS ))"
        write_metrics "$prev_last" "$prev_fail" "$dur"
    fi
}
trap on_exit EXIT

exec 200>"$LOCK_FILE"
if ! flock -n 200; then
    echo "WARNING: Previous backup_minio.sh run is still active; skipping overlap" >&2
    JOB_STATUS="skipped"
    exit 0
fi

# Clean any incomplete staging subdirectories leftover from prior crashed runs before preflight
find "$STAGING_BASE" -maxdepth 1 -type d -name 'minio-staging-*' -exec rm -rf {} + 2>/dev/null || true

if [ -z "${RESTIC_REPOSITORY:-}" ]; then
    echo "ERROR: RESTIC_REPOSITORY must be set" >&2
    exit 1
fi
if [ -z "${RESTIC_PASSWORD:-}" ] && [ -z "${RESTIC_PASSWORD_FILE:-}" ]; then
    echo "ERROR: RESTIC_PASSWORD or RESTIC_PASSWORD_FILE must be set (unencrypted backup forbidden)" >&2
    exit 1
fi

export AWS_ACCESS_KEY_ID="${BACKUP_S3_ACCESS_KEY:-${AWS_ACCESS_KEY_ID:-}}"
export AWS_SECRET_ACCESS_KEY="${BACKUP_S3_SECRET_KEY:-${AWS_SECRET_ACCESS_KEY:-}}"

if ! restic snapshots --no-lock >/dev/null 2>&1; then
    restic init
fi

python3 /opt/taskflow-backup/scripts/export_minio_versions.py --staging-dir "$STAGING_DIR"
restic backup --tag taskflow-minio --host taskflow "$STAGING_DIR"
python3 /opt/taskflow-backup/scripts/apply_object_lock.py --prefix "${MINIO_RESTIC_LOCK_PREFIX:-minio-restic/}"

END_TS="$(date +%s)"
write_metrics "$END_TS" 0 "$(( END_TS - START_TS ))"
JOB_STATUS="success"
echo "MinIO encrypted snapshot completed in $(( END_TS - START_TS ))s"
