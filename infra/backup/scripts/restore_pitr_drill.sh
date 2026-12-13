#!/usr/bin/env bash
set -euo pipefail

# Isolated PostgreSQL WAL-G PITR + MinIO Point-in-Time Restore helper.
# Executes ONLY inside an ephemeral target directory ($TARGET_PGDATA) and target MinIO bucket,
# forcing archive_mode=off so restored drills can never touch production WAL timelines.

TARGET_PGDATA="${1:?Usage: restore_pitr_drill.sh <target_pgdata_dir> <target_utc_time>}"
TARGET_TIME="${2:?Usage: restore_pitr_drill.sh <target_pgdata_dir> <target_utc_time>}"

if [ -z "${WALG_S3_PREFIX:-}" ] || { [ -z "${WALG_LIBSODIUM_KEY:-}" ] && [ -z "${WALG_LIBSODIUM_KEY_PATH:-}" ]; }; then
    echo "ERROR: WALG_S3_PREFIX and WALG_LIBSODIUM_KEY(_PATH) are required for encrypted PITR restore" >&2
    exit 1
fi

mkdir -p "$TARGET_PGDATA"
if [ -n "$(ls -A "$TARGET_PGDATA" 2>/dev/null || true)" ]; then
    echo "ERROR: Target PGDATA '$TARGET_PGDATA' must be empty to prevent overwriting existing data" >&2
    exit 1
fi

wal-g backup-fetch "$TARGET_PGDATA" LATEST

cat > "${TARGET_PGDATA}/postgresql.auto.conf" <<EOF
restore_command = '/usr/local/bin/pg-wal-restore.sh "%f" "%p"'
recovery_target_time = '${TARGET_TIME}'
recovery_target_inclusive = 'true'
recovery_target_action = 'promote'
archive_mode = off
EOF

touch "${TARGET_PGDATA}/recovery.signal"
chmod 700 "$TARGET_PGDATA"
echo "Prepared isolated PITR PGDATA at '${TARGET_PGDATA}' targeting UTC '${TARGET_TIME}' (archive_mode=off)."

if [ -n "${DR_DRILL_RTO_SECONDS:-}" ] && [ -x /opt/taskflow-backup/scripts/record_dr_drill.sh ]; then
    /opt/taskflow-backup/scripts/record_dr_drill.sh "$DR_DRILL_RTO_SECONDS"
fi
