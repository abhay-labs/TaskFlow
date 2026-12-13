#!/bin/sh
set -eu

# Idempotently provision TaskFlow MinIO buckets, lifecycle versioning, backup read-only user,
# and scoped runtime application user (without MinIO root or version-deletion privileges).

APP_ENV="${APP_ENV:-development}"
MINIO_ENDPOINT="${MINIO_INIT_ENDPOINT:-http://minio:9000}"
BUCKET="${STORAGE_BUCKET:-taskflow-attachments}"
NONCURRENT_DAYS="${BACKUP_NONCURRENT_RETENTION_DAYS:-35}"

ROOT_USER="${MINIO_ROOT_USER:-}"
ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-}"
APP_USER="${MINIO_APP_USER:-}"
APP_PASSWORD="${MINIO_APP_PASSWORD:-}"
BACKUP_USER="${MINIO_BACKUP_USER:-}"
BACKUP_PASSWORD="${MINIO_BACKUP_PASSWORD:-}"

is_placeholder_or_empty() {
    val="$1"
    lower_val="$(printf '%s' "$val" | tr '[:upper:]' '[:lower:]')"
    case "$lower_val" in
        ""|*replace_with*|*changeme*|*change-me*|*dev_password*|*minioadmin*)
            return 0
            ;;
    esac
    return 1
}

if [ -z "$ROOT_USER" ] || [ -z "$ROOT_PASSWORD" ] || [ -z "$APP_USER" ] || [ -z "$APP_PASSWORD" ] || [ -z "$BACKUP_USER" ] || [ -z "$BACKUP_PASSWORD" ]; then
    echo "ERROR: MINIO_ROOT_*, MINIO_APP_*, and MINIO_BACKUP_* environment variables are required" >&2
    exit 1
fi

if [ "$ROOT_USER" = "$APP_USER" ] || [ "$ROOT_USER" = "$BACKUP_USER" ] || [ "$APP_USER" = "$BACKUP_USER" ]; then
    echo "ERROR: MinIO root, application, and backup identities must be strictly distinct" >&2
    exit 1
fi

if [ -n "${EXPECTED_STORAGE_ACCESS_KEY:-}" ] && [ "$EXPECTED_STORAGE_ACCESS_KEY" = "$ROOT_USER" ]; then
    echo "ERROR: Application STORAGE_ACCESS_KEY must never equal MINIO_ROOT_USER" >&2
    exit 1
fi

if [ -n "${EXPECTED_STORAGE_ACCESS_KEY:-}" ] && [ "$EXPECTED_STORAGE_ACCESS_KEY" != "$APP_USER" ]; then
    echo "ERROR: Application STORAGE_ACCESS_KEY must match MINIO_APP_USER for MinIO service account provisioning" >&2
    exit 1
fi

if [ "$APP_ENV" = "production" ]; then
    for secret_val in "$ROOT_PASSWORD" "$APP_PASSWORD" "$BACKUP_PASSWORD"; do
        if is_placeholder_or_empty "$secret_val"; then
            echo "ERROR: Production MinIO initialization rejects empty, dev, or placeholder credentials" >&2
            exit 1
        fi
    done
    case "$ROOT_USER" in
        minioadmin|taskflow_minio)
            echo "ERROR: Production MINIO_ROOT_USER must not use dev default identifier" >&2
            exit 1
            ;;
    esac
fi

mc alias set local "$MINIO_ENDPOINT" "$ROOT_USER" "$ROOT_PASSWORD" >/dev/null
mc mb -p "local/${BUCKET}" >/dev/null 2>&1 || true
mc version enable "local/${BUCKET}" >/dev/null 2>&1 || true
mc ilm rule add --noncurrent-expire-days "$NONCURRENT_DAYS" --expire-delete-marker "local/${BUCKET}" >/dev/null 2>&1 || true

cat > /tmp/minio-ro-backup.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:ListBucket","s3:ListBucketVersions","s3:GetBucketVersioning","s3:GetBucketLocation"],"Resource":["arn:aws:s3:::${BUCKET}"]},{"Effect":"Allow","Action":["s3:GetObject","s3:GetObjectVersion"],"Resource":["arn:aws:s3:::${BUCKET}/*"]}]}
EOF

mc admin user add local "$BACKUP_USER" "$BACKUP_PASSWORD" >/dev/null
mc admin policy create local taskflow-minio-backup-ro /tmp/minio-ro-backup.json >/dev/null 2>&1 || true
mc admin policy attach local taskflow-minio-backup-ro --user "$BACKUP_USER" >/dev/null 2>&1 || true

cat > /tmp/minio-app-rw.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:ListBucket","s3:GetBucketLocation"],"Resource":["arn:aws:s3:::${BUCKET}"]},{"Effect":"Allow","Action":["s3:PutObject","s3:GetObject","s3:DeleteObject"],"Resource":["arn:aws:s3:::${BUCKET}/*"]},{"Effect":"Deny","Action":["s3:DeleteObjectVersion","s3:DeleteObjectVersionTagging","s3:BypassGovernanceRetention","s3:PutBucketVersioning"],"Resource":["arn:aws:s3:::${BUCKET}","arn:aws:s3:::${BUCKET}/*"]}]}
EOF

mc admin user add local "$APP_USER" "$APP_PASSWORD" >/dev/null
mc admin policy create local taskflow-app-object-rw /tmp/minio-app-rw.json >/dev/null 2>&1 || true
mc admin policy attach local taskflow-app-object-rw --user "$APP_USER" >/dev/null 2>&1 || true

rm -f /tmp/minio-ro-backup.json /tmp/minio-app-rw.json
echo "MinIO initialization completed cleanly (bucket=${BUCKET}, app_user=${APP_USER}, backup_user=${BACKUP_USER}, root_separated=true)."
