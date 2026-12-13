#!/usr/bin/env bash
set -euo pipefail

# Dedicated retention maintenance script (to be executed ONLY with taskflow-backup-maintainer creds).
# Refuses to prune within the Object Lock retention period to avoid COMPLIANCE conflicts.

LOCK_DAYS="${BACKUP_OBJECT_LOCK_DAYS:-14}"
KEEP_PG_FULL="${BACKUP_KEEP_FULL_DAYS:-21}"
KEEP_RESTIC_DAYS="${BACKUP_KEEP_RESTIC_DAYS:-21}"

if [ "${BACKUP_ALLOW_PRUNE:-false}" != "true" ]; then
    echo "ERROR: Set BACKUP_ALLOW_PRUNE=true with isolated maintainer credentials to prune backups" >&2
    exit 1
fi

if [ "$KEEP_PG_FULL" -le "$LOCK_DAYS" ] || [ "$KEEP_RESTIC_DAYS" -le "$LOCK_DAYS" ]; then
    echo "ERROR: Retention prune threshold (${KEEP_PG_FULL}d/${KEEP_RESTIC_DAYS}d) must exceed Object Lock (${LOCK_DAYS}d)" >&2
    exit 1
fi

if [ -z "${BACKUP_MAINTAINER_S3_ACCESS_KEY:-}" ] || [ -z "${BACKUP_MAINTAINER_S3_SECRET_KEY:-}" ]; then
    echo "ERROR: Isolated BACKUP_MAINTAINER_S3_ACCESS_KEY/SECRET_KEY required (never run prune with writer creds)" >&2
    exit 1
fi

export AWS_ACCESS_KEY_ID="$BACKUP_MAINTAINER_S3_ACCESS_KEY"
export AWS_SECRET_ACCESS_KEY="$BACKUP_MAINTAINER_S3_SECRET_KEY"
if [ -n "${BACKUP_S3_ENDPOINT:-}" ]; then
    export AWS_ENDPOINT="${AWS_ENDPOINT:-$BACKUP_S3_ENDPOINT}"
fi
export AWS_REGION="${AWS_REGION:-${BACKUP_S3_REGION:-us-east-1}}"
export AWS_S3_FORCE_PATH_STYLE="${AWS_S3_FORCE_PATH_STYLE:-true}"

if [ -n "${WALG_S3_PREFIX:-}" ]; then
    wal-g delete retain FULL "${KEEP_PG_FULL}" --confirm
fi

if [ -n "${RESTIC_REPOSITORY:-}" ]; then
    restic forget --keep-within "${KEEP_RESTIC_DAYS}d" --prune
fi

echo "Retention pruning completed cleanly for backups older than ${KEEP_RESTIC_DAYS}d (> ${LOCK_DAYS}d lock)"
