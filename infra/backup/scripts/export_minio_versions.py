#!/usr/bin/env python3
"""Export all current objects, noncurrent versions, and delete markers from MinIO/S3 with disk-space safeguards."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import urllib.parse

import boto3
from botocore.config import Config as BotoConfig


def _safe_relpath(key: str, version_id: str) -> Path:
    parts = [urllib.parse.quote(part, safe="-_.~") for part in key.split("/") if part]
    safe_ver = urllib.parse.quote(version_id or "null", safe="-_.~")
    return Path("versions", *parts, f"__v__{safe_ver}")


def _write_staging_metrics(
    metrics_dir: Path,
    *,
    used_bytes: int,
    available_bytes: int,
    total_bytes: int,
    estimated_export_bytes: int,
) -> None:
    metrics_dir.mkdir(parents=True, exist_ok=True)
    ratio = (used_bytes / total_bytes) if total_bytes > 0 else 1.0
    prom_path = metrics_dir / "staging_metrics.prom"
    tmp_path = metrics_dir / "staging_metrics.prom.tmp"
    tmp_path.write_text(
        "\n".join(
            [
                "# HELP taskflow_backup_staging_used_bytes Used bytes on backup staging filesystem.",
                "# TYPE taskflow_backup_staging_used_bytes gauge",
                f"taskflow_backup_staging_used_bytes {used_bytes}",
                "# HELP taskflow_backup_staging_available_bytes Available bytes on backup staging filesystem.",
                "# TYPE taskflow_backup_staging_available_bytes gauge",
                f"taskflow_backup_staging_available_bytes {available_bytes}",
                "# HELP taskflow_backup_staging_usage_ratio Staging filesystem usage ratio (0.0 - 1.0).",
                "# TYPE taskflow_backup_staging_usage_ratio gauge",
                f"taskflow_backup_staging_usage_ratio {ratio:.4f}",
                "# HELP taskflow_backup_staging_estimated_export_bytes Estimated payload bytes required for MinIO versioned export.",
                "# TYPE taskflow_backup_staging_estimated_export_bytes gauge",
                f"taskflow_backup_staging_estimated_export_bytes {estimated_export_bytes}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    tmp_path.replace(prom_path)


def _check_staging_capacity(
    staging: Path,
    metrics_dir: Path,
    *,
    estimated_export_bytes: int,
    min_free_mb: int,
    max_usage_ratio: float,
) -> tuple[bool, str]:
    st = os.statvfs(staging)
    total_bytes = int(st.f_blocks) * int(st.f_frsize)
    available_bytes = int(st.f_bavail) * int(st.f_frsize)
    free_root_bytes = int(st.f_bfree) * int(st.f_frsize)
    used_bytes = max(0, total_bytes - free_root_bytes)

    _write_staging_metrics(
        metrics_dir,
        used_bytes=used_bytes,
        available_bytes=available_bytes,
        total_bytes=total_bytes,
        estimated_export_bytes=estimated_export_bytes,
    )

    min_free_bytes = max(0, min_free_mb) * 1024 * 1024
    # Require 10% manifest/filesystem overhead + configured free-space safety margin
    required_bytes = int(estimated_export_bytes * 1.10) + 1048576 + min_free_bytes
    if available_bytes < required_bytes:
        return (
            False,
            f"Insufficient staging free space: available={available_bytes}B < required={required_bytes}B "
            f"(estimated_export={estimated_export_bytes}B, min_free_mb={min_free_mb})",
        )

    projected_ratio = ((used_bytes + estimated_export_bytes) / total_bytes) if total_bytes > 0 else 1.0
    if projected_ratio >= max_usage_ratio:
        return (
            False,
            f"Projected staging usage ratio {projected_ratio:.3f} >= limit {max_usage_ratio:.3f} "
            f"(used={used_bytes}B, export={estimated_export_bytes}B, total={total_bytes}B)",
        )
    return True, "ok"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staging-dir", required=True)
    parser.add_argument("--bucket", default=os.environ.get("MINIO_SOURCE_BUCKET", "taskflow-attachments"))
    parser.add_argument("--endpoint", default=os.environ.get("MINIO_SOURCE_ENDPOINT", "http://minio:9000"))
    parser.add_argument("--access-key", default=os.environ.get("MINIO_BACKUP_USER", ""))
    parser.add_argument("--secret-key", default=os.environ.get("MINIO_BACKUP_PASSWORD", ""))
    parser.add_argument("--region", default=os.environ.get("STORAGE_REGION", "us-east-1"))
    parser.add_argument(
        "--metrics-dir",
        default=os.environ.get("BACKUP_METRICS_DIR", "/var/lib/taskflow-backup/metrics"),
    )
    parser.add_argument(
        "--min-free-mb",
        type=int,
        default=int(os.environ.get("BACKUP_STAGING_MIN_FREE_MB", "128")),
    )
    parser.add_argument(
        "--max-usage-ratio",
        type=float,
        default=float(os.environ.get("BACKUP_STAGING_MAX_USAGE_RATIO", "0.85")),
    )
    args = parser.parse_args()

    if not args.access_key or not args.secret_key:
        print("ERROR: MINIO_BACKUP_USER and MINIO_BACKUP_PASSWORD are required", file=sys.stderr)
        return 1

    staging = Path(args.staging_dir)
    staging.mkdir(parents=True, exist_ok=True)
    metrics_dir = Path(args.metrics_dir)

    s3 = boto3.client(
        "s3",
        endpoint_url=args.endpoint,
        aws_access_key_id=args.access_key,
        aws_secret_access_key=args.secret_key,
        region_name=args.region,
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    versioning = s3.get_bucket_versioning(Bucket=args.bucket).get("Status")
    if versioning != "Enabled":
        print(
            f"ERROR: Source bucket '{args.bucket}' versioning is '{versioning}' (must be 'Enabled' for PITR safety)",
            file=sys.stderr,
        )
        return 2

    paginator = s3.get_paginator("list_object_versions")
    versions_meta: list[dict] = []
    manifest_delete_markers: list[dict] = []
    estimated_export_bytes = 0

    for page in paginator.paginate(Bucket=args.bucket):
        for v in page.get("Versions", []):
            versions_meta.append(v)
            estimated_export_bytes += int(v["Size"])
        for dm in page.get("DeleteMarkers", []):
            manifest_delete_markers.append(
                {
                    "key": dm["Key"],
                    "version_id": dm.get("VersionId") or "null",
                    "is_latest": bool(dm.get("IsLatest")),
                    "last_modified": dm["LastModified"].astimezone(timezone.utc).isoformat(),
                }
            )

    ok, msg = _check_staging_capacity(
        staging,
        metrics_dir,
        estimated_export_bytes=estimated_export_bytes,
        min_free_mb=args.min_free_mb,
        max_usage_ratio=args.max_usage_ratio,
    )
    if not ok:
        print(f"ERROR: {msg}", file=sys.stderr)
        return 3

    manifest_versions: list[dict] = []
    try:
        for v in versions_meta:
            key = v["Key"]
            ver_id = v.get("VersionId") or "null"
            rel_path = _safe_relpath(key, ver_id)
            dest = staging / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)

            get_kwargs = {"Bucket": args.bucket, "Key": key}
            if ver_id != "null":
                get_kwargs["VersionId"] = ver_id
            obj = s3.get_object(**get_kwargs)
            body = obj["Body"].read()
            if len(body) != int(v["Size"]):
                raise RuntimeError(
                    f"Size mismatch downloading {key}@{ver_id}: got {len(body)}, expected {v['Size']}"
                )
            dest.write_bytes(body)

            manifest_versions.append(
                {
                    "key": key,
                    "version_id": ver_id,
                    "is_latest": bool(v.get("IsLatest")),
                    "last_modified": v["LastModified"].astimezone(timezone.utc).isoformat(),
                    "size": int(v["Size"]),
                    "etag": str(v.get("ETag", "")).strip('"'),
                    "relative_path": rel_path.as_posix(),
                }
            )

        manifest = {
            "schema_version": 1,
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "bucket": args.bucket,
            "bucket_versioning": versioning,
            "versions": sorted(
                manifest_versions, key=lambda x: (x["key"], x["last_modified"], x["version_id"])
            ),
            "delete_markers": sorted(
                manifest_delete_markers, key=lambda x: (x["key"], x["last_modified"], x["version_id"])
            ),
        }
        (staging / "versions_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: Staging write failed ({exc.strerror or exc})", file=sys.stderr)
        return 4

    # Refresh post-export staging utilization metrics cleanly
    _check_staging_capacity(
        staging,
        metrics_dir,
        estimated_export_bytes=estimated_export_bytes,
        min_free_mb=args.min_free_mb,
        max_usage_ratio=args.max_usage_ratio,
    )

    print(
        f"Exported bucket={args.bucket} versions={len(manifest_versions)} "
        f"delete_markers={len(manifest_delete_markers)} bytes={estimated_export_bytes}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
