#!/bin/sh
set -eu

# Restricted outbound S3 allowlist HTTP/CONNECT proxy.
# Only BACKUP_S3_HOST[:BACKUP_S3_PORT] is permitted; all other hosts return 403.

BACKUP_S3_ALLOW_HOSTS="${BACKUP_S3_ALLOW_HOSTS:-}"
BACKUP_S3_ALLOW_PORTS="${BACKUP_S3_ALLOW_PORTS:-443}"

if [ -z "$BACKUP_S3_ALLOW_HOSTS" ]; then
    echo "ERROR: BACKUP_S3_ALLOW_HOSTS must explicitly specify allowed backup S3 hostname(s)" >&2
    exit 1
fi

mkdir -p /tmp/tinyproxy

: > /tmp/tinyproxy/filter.conf
OLD_IFS="$IFS"
IFS=","
for h in $BACKUP_S3_ALLOW_HOSTS; do
    clean_h="$(printf '%s' "$h" | tr -d '[:space:]')"
    [ -n "$clean_h" ] || continue
    escaped_h="$(printf '%s' "$clean_h" | sed 's/[.[\*^$()+?{}|]/\\&/g')"
    printf '^%s(:[0-9]+)?$\n' "$escaped_h" >> /tmp/tinyproxy/filter.conf
done
IFS="$OLD_IFS"

if [ ! -s /tmp/tinyproxy/filter.conf ]; then
    echo "ERROR: No valid hosts configured in BACKUP_S3_ALLOW_HOSTS" >&2
    exit 1
fi

CONNECT_LINES=""
OLD_IFS="$IFS"
IFS=","
for p in $BACKUP_S3_ALLOW_PORTS; do
    clean_p="$(printf '%s' "$p" | tr -d '[:space:]')"
    case "$clean_p" in
        ''|*[!0-9]*)
            echo "ERROR: Invalid port '$clean_p' in BACKUP_S3_ALLOW_PORTS" >&2
            exit 1
            ;;
        *)
            CONNECT_LINES="${CONNECT_LINES}ConnectPort ${clean_p}
"
            ;;
    esac
done
IFS="$OLD_IFS"

cat > /tmp/tinyproxy/tinyproxy.conf <<EOF
User taskflow
Group taskflow
Port 8888
Listen 0.0.0.0
Timeout 120
LogLevel Error
PidFile "/tmp/tinyproxy/tinyproxy.pid"
MaxClients 64
Allow 10.0.0.0/8
Allow 172.16.0.0/12
Allow 192.168.0.0/16
Allow 127.0.0.1
DisableViaHeader Yes
Filter "/tmp/tinyproxy/filter.conf"
FilterURLs Off
FilterExtended Yes
FilterCaseSensitive No
FilterDefaultDeny Yes
${CONNECT_LINES}
EOF

exec tinyproxy -d -c /tmp/tinyproxy/tinyproxy.conf
