#!/usr/bin/env bash
set -euo pipefail

# Non-root backup scheduler (supercronic) + supervised Prometheus textfile metrics HTTP exporter.

METRICS_DIR="${BACKUP_METRICS_DIR:-/var/lib/taskflow-backup/metrics}"
STAGING_DIR="${BACKUP_STAGING_DIR:-/var/lib/taskflow-backup/staging}"
DRILL_METRICS_FILE="${METRICS_DIR}/dr_drill_metrics.prom"

mkdir -p /tmp/backup "$METRICS_DIR" "$STAGING_DIR"

if [ ! -f "$DRILL_METRICS_FILE" ]; then
    cat > "${DRILL_METRICS_FILE}.tmp" <<'EOF'
# HELP taskflow_dr_drill_last_success_unixtime Unix timestamp of last verified isolated DR drill.
# TYPE taskflow_dr_drill_last_success_unixtime gauge
taskflow_dr_drill_last_success_unixtime 0
# HELP taskflow_dr_drill_last_rto_seconds Measured RTO in seconds from last verified isolated DR drill.
# TYPE taskflow_dr_drill_last_rto_seconds gauge
taskflow_dr_drill_last_rto_seconds 0
EOF
    mv "${DRILL_METRICS_FILE}.tmp" "$DRILL_METRICS_FILE"
fi

supervise_exporter() {
    while true; do
        python3 /opt/taskflow-backup/scripts/metrics_exporter.py || true
        echo "WARNING: metrics_exporter exited unexpectedly; restarting in 2s" >&2
        sleep 2
    done
}

supervise_exporter &

CRONTAB_FILE="/tmp/backup/taskflow-backup.cron"
cat > "$CRONTAB_FILE" <<'EOF'
# MinIO encrypted version-aware snapshot every 10 minutes (detects RPO breach <= 15m)
*/10 * * * * /opt/taskflow-backup/scripts/backup_minio.sh
# PostgreSQL encrypted globals export & Object Lock pass daily 02:15 UTC (physical wal-g backup-push runs inside postgres at 02:00 UTC)
15 2 * * * /opt/taskflow-backup/scripts/backup_postgres.sh
# Read-only backup integrity, WAL timeline & decryption verification daily 04:00 UTC
0 4 * * * /opt/taskflow-backup/scripts/verify_backups.sh
EOF

exec supercronic -quiet "$CRONTAB_FILE"
