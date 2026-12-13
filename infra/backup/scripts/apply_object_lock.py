#!/usr/bin/env python3
"""Apply one-time S3 Object Lock retention to untagged backup object versions while excluding restic locks/*."""

import argparse
from datetime import datetime, timedelta, timezone
import os
import sys

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError


_NO_RETENTION_CODES = {
    "ObjectLockConfigurationNotFoundError",
    "NoSuchObjectLockConfiguration",
    "NoSuchRetention",
}


def _has_no_retention_error(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in _NO_RETENTION_CODES or status == 404


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bucket", default=os.environ.get("BACKUP_S3_BUCKET", "taskflow-backups"))
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--endpoint", default=os.environ.get("BACKUP_S3_ENDPOINT", ""))
    parser.add_argument("--access-key", default=os.environ.get("BACKUP_S3_ACCESS_KEY", ""))
    parser.add_argument("--secret-key", default=os.environ.get("BACKUP_S3_SECRET_KEY", ""))
    parser.add_argument("--region", default=os.environ.get("BACKUP_S3_REGION", "us-east-1"))
    parser.add_argument("--days", type=int, default=int(os.environ.get("BACKUP_OBJECT_LOCK_DAYS", "14")))
    parser.add_argument("--mode", default=os.environ.get("BACKUP_OBJECT_LOCK_MODE", "COMPLIANCE"))
    parser.add_argument(
        "--require-lock",
        action="store_true",
        default=os.environ.get("BACKUP_REQUIRE_OBJECT_LOCK", "false").lower() == "true",
    )
    args = parser.parse_args()

    if args.days <= 0 or not args.endpoint or not args.access_key or not args.secret_key:
        print("Skipping Object Lock application (disabled or endpoint/creds omitted)")
        return 0

    proxies = {}
    if os.environ.get("HTTPS_PROXY"):
        proxies["https"] = os.environ["HTTPS_PROXY"]
    if os.environ.get("HTTP_PROXY"):
        proxies["http"] = os.environ["HTTP_PROXY"]

    s3 = boto3.client(
        "s3",
        endpoint_url=args.endpoint,
        aws_access_key_id=args.access_key,
        aws_secret_access_key=args.secret_key,
        region_name=args.region,
        config=BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            proxies=proxies or None,
        ),
    )

    try:
        lock_cfg = s3.get_object_lock_configuration(Bucket=args.bucket)
        enabled = lock_cfg.get("ObjectLockConfiguration", {}).get("ObjectLockEnabled") == "Enabled"
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in ("ObjectLockConfigurationNotFoundError", "InvalidRequest") and not args.require_lock:
            print(f"Bucket '{args.bucket}' has no Object Lock configured; skipping retention tagging.")
            return 0
        raise

    if not enabled:
        if args.require_lock:
            print(f"ERROR: Bucket '{args.bucket}' does not have ObjectLockEnabled", file=sys.stderr)
            return 1
        return 0

    now = datetime.now(timezone.utc)
    retain_until = now + timedelta(days=args.days)
    applied = 0
    skipped_active = 0
    skipped_expired = 0
    skipped_locks = 0

    paginator = s3.get_paginator("list_object_versions")
    for page in paginator.paginate(Bucket=args.bucket, Prefix=args.prefix):
        for ver in page.get("Versions", []):
            key = ver["Key"]
            ver_id = ver.get("VersionId")
            if not ver_id or ver_id == "null":
                continue

            # Never lock restic/locks/* so backup writers can cleanly release locks.
            if key.startswith("minio-restic/locks/") or "/locks/" in key:
                skipped_locks += 1
                continue

            existing_until: datetime | None = None
            try:
                existing = s3.get_object_retention(Bucket=args.bucket, Key=key, VersionId=ver_id)
                cur_until = existing.get("Retention", {}).get("RetainUntilDate")
                if cur_until is not None:
                    existing_until = (
                        cur_until.astimezone(timezone.utc)
                        if cur_until.tzinfo
                        else cur_until.replace(tzinfo=timezone.utc)
                    )
            except ClientError as exc:
                if not _has_no_retention_error(exc):
                    raise

            # Idempotent retention rule:
            # - Active future retention must NOT be extended on routine scheduled runs.
            # - Expired retention must NOT be silently renewed on routine scheduled runs.
            # - COMPLIANCE retention is never shortened or modified once applied.
            if existing_until is not None:
                if existing_until > now:
                    skipped_active += 1
                else:
                    skipped_expired += 1
                continue

            s3.put_object_retention(
                Bucket=args.bucket,
                Key=key,
                VersionId=ver_id,
                Retention={"Mode": args.mode, "RetainUntilDate": retain_until},
            )
            applied += 1

    print(
        f"Object Lock ({args.mode}, {args.days}d) prefix={args.prefix}: "
        f"applied={applied}, skipped_active={skipped_active}, "
        f"skipped_expired={skipped_expired}, skipped_locks={skipped_locks}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
