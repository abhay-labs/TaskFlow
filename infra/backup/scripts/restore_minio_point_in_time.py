#!/usr/bin/env python3
"""Restore MinIO attachment objects consistently with PostgreSQL PITR timestamp T."""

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


def _load_ready_attachments(db_url: str) -> list[dict]:
    sql = (
        "SELECT COALESCE(json_agg(t), '[]'::json)::text FROM ("
        "SELECT id::text, storage_key, mime_type, size_bytes, checksum_sha256 "
        "FROM public.attachments WHERE status = 'READY' ORDER BY created_at ASC"
        ") t;"
    )
    raw = subprocess.check_output(["psql", db_url, "-At", "-c", sql], text=True).strip()
    return json.loads(raw or "[]")


def _parse_iso_utc(raw: str) -> datetime:
    norm = raw.strip().replace("Z", "+00:00")
    if len(norm) >= 3 and norm[-3:] in ("+00", "-00"):
        norm = norm + ":00"
    return datetime.fromisoformat(norm).astimezone(timezone.utc)


def _pick_version(versions: list[dict], delete_markers: list[dict], key: str, target_dt: datetime, skew_s: int) -> dict | None:
    upload_cutoff = target_dt + timedelta(seconds=skew_s)
    events: list[tuple[datetime, int, dict]] = []
    for v in versions:
        if v["key"] != key:
            continue
        ts = _parse_iso_utc(v["last_modified"])
        if ts <= upload_cutoff:
            events.append((ts, 0, v))
    for dm in delete_markers:
        if dm["key"] != key:
            continue
        ts = _parse_iso_utc(dm["last_modified"])
        if ts <= target_dt:
            events.append((ts, 1, dm))
    if not events:
        return None
    events.sort(key=lambda e: (e[0], e[1]))
    kind, obj = events[-1][1], events[-1][2]
    return None if kind == 1 else obj


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-url", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--target-time", required=True, help="UTC ISO timestamp T matching PostgreSQL PITR")
    parser.add_argument("--target-endpoint", required=True)
    parser.add_argument("--target-bucket", required=True)
    parser.add_argument("--target-access-key", required=True)
    parser.add_argument("--target-secret-key", required=True)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--skew-seconds", type=int, default=5)
    args = parser.parse_args()

    target_dt = _parse_iso_utc(args.target_time)
    manifest_path = Path(args.manifest)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    root_dir = manifest_path.parent
    versions = manifest.get("versions", [])
    delete_markers = manifest.get("delete_markers", [])

    ready_rows = _load_ready_attachments(args.db_url)
    s3 = boto3.client(
        "s3",
        endpoint_url=args.target_endpoint,
        aws_access_key_id=args.target_access_key,
        aws_secret_access_key=args.target_secret_key,
        region_name=args.region,
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    try:
        s3.head_bucket(Bucket=args.target_bucket)
    except Exception:
        s3.create_bucket(Bucket=args.target_bucket)
    s3.put_bucket_versioning(Bucket=args.target_bucket, VersioningConfiguration={"Status": "Enabled"})

    restored = 0
    missing: list[str] = []
    corrupt: list[str] = []

    for row in ready_rows:
        key = row["storage_key"]
        ver = _pick_version(versions, delete_markers, key, target_dt, args.skew_seconds)
        if ver is None:
            missing.append(key)
            continue
        blob_path = root_dir / ver["relative_path"]
        blob = blob_path.read_bytes()
        sha = hashlib.sha256(blob).hexdigest()
        if len(blob) != int(row["size_bytes"]) or sha != row["checksum_sha256"]:
            corrupt.append(key)
            continue
        s3.put_object(
            Bucket=args.target_bucket,
            Key=key,
            Body=blob,
            ContentType=row.get("mime_type") or "application/octet-stream",
        )
        restored += 1

    print(json.dumps({"ready_total": len(ready_rows), "restored": restored, "missing": missing, "corrupt": corrupt}))
    if missing or corrupt:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
