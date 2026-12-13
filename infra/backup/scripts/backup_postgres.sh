#!/usr/bin/env bash
set -euo pipefail

# Export age-encrypted cluster-level global role attributes (--globals-only --no-role-passwords)
# and apply one-time Object Lock retention tagging on postgres/ objects.
# NOTE: Physical base backups (wal-g backup-push) run inside the postgres container via pg-physical-backup.sh
# and maintain their own separate physical base-backup success/failure metrics.

METRICS_DIR="${BACKUP_METRICS_DIR:-/var/lib/taskflow-backup/metrics}"
METRICS_FILE="${METRICS_DIR}/pg_globals_metrics.prom"
STATE_FILE="${METRICS_DIR}/pg_globals_counters.state"
TMP_SQL="${TMPDIR:-/var/lib/taskflow-backup/staging}/globals-$$.sql"
TMP_AGE="${TMPDIR:-/var/lib/taskflow-backup/staging}/globals-$$.sql.age"

mkdir -p "$METRICS_DIR" "$(dirname "$TMP_SQL")"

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
    local fail_cnt="$2"
    printf 'last_success=%s\nfailures=%s\n' "$last_success" "$fail_cnt" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"

    cat > "${METRICS_FILE}.tmp" <<EOF
# HELP taskflow_pg_globals_export_last_success_unixtime Unix timestamp of last successful age-encrypted PostgreSQL globals export.
# TYPE taskflow_pg_globals_export_last_success_unixtime gauge
taskflow_pg_globals_export_last_success_unixtime ${last_success}
# HELP taskflow_pg_globals_export_failures_total Cumulative failed PostgreSQL globals export runs.
# TYPE taskflow_pg_globals_export_failures_total counter
taskflow_pg_globals_export_failures_total ${fail_cnt}
EOF
    mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
}

JOB_STATUS="failed"

cleanup_and_exit() {
    rm -f "$TMP_SQL" "$TMP_AGE"
    if [ "$JOB_STATUS" = "failed" ]; then
        local prev_last fail_cnt
        prev_last="$(read_val last_success)"
        fail_cnt="$(( $(read_val failures) + 1 ))"
        write_metrics "$prev_last" "$fail_cnt"
    fi
}
trap cleanup_and_exit EXIT

if [ -z "${PG_BACKUP_DB_URL:-}" ] || [ -z "${BACKUP_AGE_PUBLIC_KEY:-}" ]; then
    echo "ERROR: PG_BACKUP_DB_URL and BACKUP_AGE_PUBLIC_KEY are required for encrypted global exports" >&2
    exit 1
fi
if [ -z "${BACKUP_S3_ENDPOINT:-}" ] || [ -z "${BACKUP_S3_BUCKET:-}" ]; then
    echo "ERROR: BACKUP_S3_ENDPOINT and BACKUP_S3_BUCKET are required" >&2
    exit 1
fi

export AWS_ACCESS_KEY_ID="${BACKUP_S3_ACCESS_KEY:-${AWS_ACCESS_KEY_ID:-}}"
export AWS_SECRET_ACCESS_KEY="${BACKUP_S3_SECRET_KEY:-${AWS_SECRET_ACCESS_KEY:-}}"

pg_dumpall --dbname="$PG_BACKUP_DB_URL" --globals-only --no-role-passwords > "$TMP_SQL"
age -r "$BACKUP_AGE_PUBLIC_KEY" -o "$TMP_AGE" "$TMP_SQL"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
python3 - "$TMP_AGE" "${BACKUP_S3_BUCKET}" "postgres/globals/roles-${STAMP}.sql.age" <<'PY'
import os, sys, boto3
from botocore.config import Config as BotoConfig

src, bucket, key = sys.argv[1], sys.argv[2], sys.argv[3]
proxies = {}
if os.environ.get("HTTPS_PROXY"):
    proxies["https"] = os.environ["HTTPS_PROXY"]
if os.environ.get("HTTP_PROXY"):
    proxies["http"] = os.environ["HTTP_PROXY"]

s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["BACKUP_S3_ENDPOINT"],
    aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    region_name=os.environ.get("BACKUP_S3_REGION", "us-east-1"),
    config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}, proxies=proxies or None),
)
with open(src, "rb") as fh:
    s3.put_object(Bucket=bucket, Key=key, Body=fh.read(), ContentType="application/octet-stream")
print(f"Uploaded encrypted globals: s3://{bucket}/{key}")
PY

python3 /opt/taskflow-backup/scripts/apply_object_lock.py --prefix "${PG_LOCK_PREFIX:-postgres/}"

NOW_TS="$(date +%s)"
CUR_FAIL="$(read_val failures)"
write_metrics "$NOW_TS" "$CUR_FAIL"
JOB_STATUS="success"
