#!/usr/bin/env bash
set -euo pipefail

# Record verified isolated DR drill timestamp and RTO into Prometheus textfile metrics.

RTO_SECONDS="${1:?Usage: record_dr_drill.sh <rto_seconds>}"
METRICS_DIR="${BACKUP_METRICS_DIR:-/var/lib/taskflow-backup/metrics}"
DRILL_METRICS_FILE="${METRICS_DIR}/dr_drill_metrics.prom"

mkdir -p "$METRICS_DIR"
NOW_TS="$(date +%s)"

cat > "${DRILL_METRICS_FILE}.tmp" <<EOF
# HELP taskflow_dr_drill_last_success_unixtime Unix timestamp of last verified isolated DR drill.
# TYPE taskflow_dr_drill_last_success_unixtime gauge
taskflow_dr_drill_last_success_unixtime ${NOW_TS}
# HELP taskflow_dr_drill_last_rto_seconds Measured RTO in seconds from last verified isolated DR drill.
# TYPE taskflow_dr_drill_last_rto_seconds gauge
taskflow_dr_drill_last_rto_seconds ${RTO_SECONDS}
EOF
mv "${DRILL_METRICS_FILE}.tmp" "$DRILL_METRICS_FILE"
