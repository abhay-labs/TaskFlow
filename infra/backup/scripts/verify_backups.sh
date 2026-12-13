#!/usr/bin/env bash
set -euo pipefail

# Read-only verification of PostgreSQL WAL-G backups, WAL timeline integrity, and encrypted MinIO restic snapshots.
# Strictly requires dedicated read-only BACKUP_VERIFIER_S3_* credentials (never falls back to writer credentials).

METRICS_DIR="${BACKUP_METRICS_DIR:-/var/lib/taskflow-backup/metrics}"
METRICS_FILE="${METRICS_DIR}/verify_metrics.prom"
STATE_FILE="${METRICS_DIR}/verify_counters.state"

mkdir -p "$METRICS_DIR"

read_counter() {
    local k="$1"
    if [ -f "$STATE_FILE" ]; then
        awk -F= -v key="$k" '$1==key { v=$2 } END { print (v=="" ? 0 : v) }' "$STATE_FILE"
    else
        echo 0
    fi
}

write_metrics() {
    local last_ok="$1"
    local fail_cnt="$2"
    printf 'last_ok=%s\nfail=%s\n' "$last_ok" "$fail_cnt" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"
    cat > "${METRICS_FILE}.tmp" <<EOF
# HELP taskflow_backup_verify_last_success_unixtime Unix timestamp of last clean backup verification.
# TYPE taskflow_backup_verify_last_success_unixtime gauge
taskflow_backup_verify_last_success_unixtime ${last_ok}
# HELP taskflow_backup_verify_failures_total Cumulative backup verification failures.
# TYPE taskflow_backup_verify_failures_total counter
taskflow_backup_verify_failures_total ${fail_cnt}
EOF
    mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
}

JOB_STATUS="failed"

on_exit() {
    if [ "$JOB_STATUS" = "failed" ]; then
        local last_ok fail_cnt
        last_ok="$(read_counter last_ok)"
        fail_cnt="$(( $(read_counter fail) + 1 ))"
        write_metrics "$last_ok" "$fail_cnt"
    fi
}
trap on_exit EXIT

# Fail closed if dedicated read-only verifier credentials are omitted or reuse writer identity.
if [ -z "${BACKUP_VERIFIER_S3_ACCESS_KEY:-}" ] || [ -z "${BACKUP_VERIFIER_S3_SECRET_KEY:-}" ]; then
    echo "ERROR: BACKUP_VERIFIER_S3_ACCESS_KEY and BACKUP_VERIFIER_S3_SECRET_KEY are required (no fallback to writer creds)" >&2
    exit 1
fi
if [ -n "${BACKUP_S3_ACCESS_KEY:-}" ] && [ "${BACKUP_VERIFIER_S3_ACCESS_KEY}" = "${BACKUP_S3_ACCESS_KEY}" ]; then
    echo "ERROR: BACKUP_VERIFIER_S3_ACCESS_KEY must be distinct from writer BACKUP_S3_ACCESS_KEY" >&2
    exit 1
fi

export AWS_ACCESS_KEY_ID="$BACKUP_VERIFIER_S3_ACCESS_KEY"
export AWS_SECRET_ACCESS_KEY="$BACKUP_VERIFIER_S3_SECRET_KEY"
if [ -n "${BACKUP_S3_ENDPOINT:-}" ]; then
    export AWS_ENDPOINT="${AWS_ENDPOINT:-$BACKUP_S3_ENDPOINT}"
fi
export AWS_REGION="${AWS_REGION:-${BACKUP_S3_REGION:-us-east-1}}"
export AWS_S3_FORCE_PATH_STYLE="${AWS_S3_FORCE_PATH_STYLE:-true}"

if [ -n "${PG_BACKUP_DB_URL:-}" ] && [ -z "${PGHOST:-}" ]; then
    eval "$(
        python3 - "${PG_BACKUP_DB_URL}" <<'PY'
import shlex, sys, urllib.parse
u = urllib.parse.urlparse(sys.argv[1])
if u.hostname:
    print(f"export PGHOST={shlex.quote(u.hostname)}")
if u.port:
    print(f"export PGPORT={shlex.quote(str(u.port))}")
if u.username:
    print(f"export PGUSER={shlex.quote(urllib.parse.unquote(u.username))}")
if u.password is not None:
    print(f"export PGPASSWORD={shlex.quote(urllib.parse.unquote(u.password))}")
db = u.path.lstrip("/")
if db:
    print(f"export PGDATABASE={shlex.quote(db)}")
PY
    )"
fi

if [ -n "${WALG_S3_PREFIX:-}" ]; then
    VERIFY_TIMEOUT="${WALG_VERIFY_TIMEOUT_SECONDS:-120}"
    timeout -k 5 "$VERIFY_TIMEOUT" wal-g backup-list --detail
    VERIFY_OUT="$(timeout -k 5 "$VERIFY_TIMEOUT" wal-g wal-verify integrity timeline --json)"
    printf '%s\n' "$VERIFY_OUT"
    python3 - "$VERIFY_OUT" <<'PY'
import json, sys

data = json.loads(sys.argv[1].strip())
if not isinstance(data, dict) or not data:
    print("ERROR: wal-verify --json returned invalid payload", file=sys.stderr)
    raise SystemExit(1)

bad: list[tuple[str, str]] = []
for check_name, check_obj in data.items():
    if not isinstance(check_obj, dict) or "status" not in check_obj:
        bad.append((check_name, "MISSING_STATUS"))
        continue
    top_status = str(check_obj["status"]).upper()
    if top_status != "OK":
        bad.append((f"{check_name}.status", top_status))
    details = check_obj.get("details")
    if isinstance(details, list):
        for idx, row in enumerate(details):
            if isinstance(row, dict) and "status" in row:
                row_status = str(row["status"]).upper()
                if row_status not in ("OK", "FOUND"):
                    bad.append((f"{check_name}.details[{idx}]", row_status))

if bad:
    print(f"ERROR: wal-verify integrity/timeline check failed (non-OK: {bad})", file=sys.stderr)
    raise SystemExit(1)
PY
fi

if [ -n "${RESTIC_REPOSITORY:-}" ]; then
    restic check --no-lock --read-data-subset="${RESTIC_VERIFY_SUBSET:-5%}"
fi

NOW_TS="$(date +%s)"
FAIL_CUR="$(read_counter fail)"
write_metrics "$NOW_TS" "$FAIL_CUR"
JOB_STATUS="success"
echo "Backup verification completed cleanly at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
