#!/usr/bin/env python3
"""Verify PostgreSQL attachments consistency against MinIO or point-in-time snapshot manifest."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError


def _load_db_attachments(dsn: str) -> list[dict]:
    sql = (
        "SELECT COALESCE(json_agg(t), '[]'::json)::text FROM ("
        "SELECT id::text, organization_id::text, project_id::text, issue_id::text, "
        "storage_key, size_bytes, checksum_sha256, status, "
        "created_at AT TIME ZONE 'UTC' AS created_utc, "
        "deleted_at AT TIME ZONE 'UTC' AS deleted_utc "
        "FROM public.attachments ORDER BY created_at ASC"
        ") t;"
    )
    raw = subprocess.check_output(["psql", dsn, "-At", "-c", sql], text=True).strip()
    return json.loads(raw or "[]")


def _parse_iso_utc(raw: str) -> datetime:
    norm = raw.strip().replace("Z", "+00:00")
    if len(norm) >= 3 and norm[-3:] in ("+00", "-00"):
        norm = norm + ":00"
    return datetime.fromisoformat(norm).astimezone(timezone.utc)


def _select_version_at_t(
    versions: list[dict],
    delete_markers: list[dict],
    key: str,
    target_time: datetime,
    skew_seconds: int = 5,
) -> dict | None:
    upload_cutoff = target_time + timedelta(seconds=skew_seconds)
    events: list[tuple[datetime, str, dict]] = []
    for v in versions:
        if v["key"] != key:
            continue
        ts = _parse_iso_utc(v["last_modified"])
        if ts <= upload_cutoff:
            events.append((ts, "VER", v))
    for dm in delete_markers:
        if dm["key"] != key:
            continue
        ts = _parse_iso_utc(dm["last_modified"])
        if ts <= target_time:
            events.append((ts, "DM", dm))
    if not events:
        return None
    events.sort(key=lambda item: (item[0], 0 if item[1] == "VER" else 1))
    latest_kind, latest_obj = events[-1][1], events[-1][2]
    if latest_kind == "DM":
        return None
    return latest_obj


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-url", required=True, help="PostgreSQL connection URI")
    parser.add_argument("--bucket", default=os.environ.get("MINIO_SOURCE_BUCKET", "taskflow-attachments"))
    parser.add_argument("--endpoint", default=os.environ.get("MINIO_SOURCE_ENDPOINT", "http://minio:9000"))
    parser.add_argument("--access-key", default=os.environ.get("MINIO_BACKUP_USER", ""))
    parser.add_argument("--secret-key", default=os.environ.get("MINIO_BACKUP_PASSWORD", ""))
    parser.add_argument("--region", default=os.environ.get("STORAGE_REGION", "us-east-1"))
    parser.add_argument("--manifest", help="Optional versions_manifest.json path for pre-restore PITR audit")
    parser.add_argument("--target-time", help="Optional UTC ISO timestamp T when auditing against --manifest")
    args = parser.parse_args()

    rows = _load_db_attachments(args.db_url)
    counts = {"READY": 0, "PENDING": 0, "DELETED": 0, "PURGED": 0}
    missing_ready: list[str] = []
    corrupt_ready: list[str] = []
    verified_ready = 0

    if args.manifest:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        target_dt = (
            _parse_iso_utc(args.target_time)
            if args.target_time
            else datetime.now(timezone.utc)
        )
        root_dir = Path(args.manifest).parent
        versions = manifest.get("versions", [])
        delete_markers = manifest.get("delete_markers", [])

        for row in rows:
            st = row["status"]
            counts[st] = counts.get(st, 0) + 1
            if st != "READY":
                continue
            chosen = _select_version_at_t(versions, delete_markers, row["storage_key"], target_dt)
            if chosen is None:
                missing_ready.append(row["storage_key"])
                continue
            blob = (root_dir / chosen["relative_path"]).read_bytes()
            sha = hashlib.sha256(blob).hexdigest()
            if len(blob) != int(row["size_bytes"]) or sha != row["checksum_sha256"]:
                corrupt_ready.append(row["storage_key"])
            else:
                verified_ready += 1
    else:
        s3 = boto3.client(
            "s3",
            endpoint_url=args.endpoint,
            aws_access_key_id=args.access_key,
            aws_secret_access_key=args.secret_key,
            region_name=args.region,
            config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        for row in rows:
            st = row["status"]
            counts[st] = counts.get(st, 0) + 1
            if st != "READY":
                continue
            try:
                resp = s3.get_object(Bucket=args.bucket, Key=row["storage_key"])
                blob = resp["Body"].read()
            except ClientError:
                missing_ready.append(row["storage_key"])
                continue
            sha = hashlib.sha256(blob).hexdigest()
            if len(blob) != int(row["size_bytes"]) or sha != row["checksum_sha256"]:
                corrupt_ready.append(row["storage_key"])
            else:
                verified_ready += 1

    summary = {
        "total_rows": len(rows),
        "status_counts": counts,
        "verified_ready": verified_ready,
        "missing_ready": missing_ready,
        "corrupt_ready": corrupt_ready,
        "passed": (len(missing_ready) == 0 and len(corrupt_ready) == 0),
    }
    print(json.dumps(summary, indent=2))
    return 0 if summary["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
