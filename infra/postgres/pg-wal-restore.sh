#!/usr/bin/env bash
set -euo pipefail

# PostgreSQL PITR restore_command wrapper using WAL-G.
# Usage: restore_command = '/usr/local/bin/pg-wal-restore.sh "%f" "%p"'

WAL_FILE="${1:-}"
WAL_DEST="${2:-}"

if [ -z "$WAL_FILE" ] || [ -z "$WAL_DEST" ]; then
    echo "ERROR: pg-wal-restore.sh requires <wal_filename> <dest_path>" >&2
    exit 1
fi

exec /usr/local/bin/wal-g wal-fetch "$WAL_FILE" "$WAL_DEST"
