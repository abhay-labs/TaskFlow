"""Isolated end-to-end integration & failure-injection tests for Stage 5E P0-C (P0-C1..P0-C4).

Uses strictly disposable containers, networks, and buckets (never touching live taskflow_postgres or taskflow_minio).
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid

import boto3
from botocore.exceptions import ClientError
import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]


def _run(cmd: list[str], *, check: bool = True, input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, text=True, capture_output=True, input=input_text)


def _wait_http(url: str, timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"Timed out waiting for HTTP 200 on {url}")


def _wait_container_http(container: str, url: str, timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        r = _run(["docker", "exec", container, "curl", "-sf", url], check=False)
        if r.returncode == 0:
            return
        time.sleep(0.4)
    raise RuntimeError(f"Timed out waiting for {url} inside {container}")


def test_stage5e_p0c_complete_backup_pitr_object_lock_and_dr_drill(tmp_path: Path) -> None:
    suffix = uuid.uuid4().hex[:8]
    net = f"taskflow-p0c-net-{suffix}"
    c_offsite = f"p0c-offsite-{suffix}"
    c_src_minio = f"p0c-srcminio-{suffix}"
    c_dst_minio = f"p0c-dstminio-{suffix}"
    c_proxy = f"p0c-proxy-{suffix}"
    c_src_pg = f"p0c-srcpg-{suffix}"
    c_dst_pg = f"p0c-dstpg-{suffix}"
    c_backup = f"p0c-backup-{suffix}"

    pg_img = "taskflow-postgres:16-walg"
    proxy_img = "taskflow-s3-proxy-p0c-test"
    backup_img = "taskflow-backup-p0c-test"

    _run(["docker", "build", "-t", pg_img, str(REPO_ROOT / "infra" / "postgres")])
    _run(["docker", "build", "-t", proxy_img, str(REPO_ROOT / "infra" / "s3-proxy")])
    _run(["docker", "build", "-t", backup_img, str(REPO_ROOT / "infra" / "backup")])

    drill_start = time.monotonic()
    walg_key = "dGFza2Zsb3ctcDBjLXRlc3QtbGlic29kaXVtLWtleTA="  # 32-byte base64 test key
    restic_pw = f"restic-drill-pass-{suffix}"

    try:
        _run(["docker", "network", "create", "--internal", f"{net}_data"])
        _run(["docker", "network", "create", f"{net}_egress"])

        # 1. Start disposable offsite S3 (Object Lock) + strictly internal source/restore MinIOs
        _run([
            "docker", "run", "-d", "--rm", "--name", c_offsite,
            "--network", f"{net}_egress",
            "-p", "19100:9000",
            "-e", "MINIO_ROOT_USER=offadmin",
            "-e", "MINIO_ROOT_PASSWORD=offadmin_secret",
            "pgsty/minio:latest", "server", "/tmp/data",
        ])
        _run([
            "docker", "run", "-d", "--rm", "--name", c_src_minio,
            "--network", f"{net}_data",
            "-e", "MINIO_ROOT_USER=srcadmin",
            "-e", "MINIO_ROOT_PASSWORD=srcadmin_secret",
            "pgsty/minio:latest", "server", "/tmp/data",
        ])
        _run([
            "docker", "run", "-d", "--rm", "--name", c_dst_minio,
            "--network", f"{net}_data",
            "-e", "MINIO_ROOT_USER=dstadmin",
            "-e", "MINIO_ROOT_PASSWORD=dstadmin_secret",
            "pgsty/minio:latest", "server", "/tmp/data",
        ])

        _wait_http("http://127.0.0.1:19100/minio/health/live")
        _wait_container_http(c_src_minio, "http://127.0.0.1:9000/minio/health/live")
        _wait_container_http(c_dst_minio, "http://127.0.0.1:9000/minio/health/live")

        # Start restricted s3_egress_proxy allowing ONLY c_offsite:9000
        _run([
            "docker", "run", "-d", "--rm", "--name", c_proxy,
            "--network", f"{net}_data",
            "-e", f"BACKUP_S3_ALLOW_HOSTS={c_offsite}",
            "-e", "BACKUP_S3_ALLOW_PORTS=9000",
            proxy_img,
        ])
        _run(["docker", "network", "connect", f"{net}_egress", c_proxy])
        time.sleep(1.0)

        # Configure offsite Object-Lock bucket + writer/verifier accounts
        offsite_s3 = boto3.client(
            "s3",
            endpoint_url="http://127.0.0.1:19100",
            aws_access_key_id="offadmin",
            aws_secret_access_key="offadmin_secret",
            region_name="us-east-1",
        )
        b_off = "taskflow-drill-backups"
        offsite_s3.create_bucket(Bucket=b_off, ObjectLockEnabledForBucket=True)

        writer_policy = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketVersions", "s3:GetBucketObjectLockConfiguration"], "Resource": [f"arn:aws:s3:::{b_off}"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:PutObjectRetention", "s3:GetObjectRetention"], "Resource": [f"arn:aws:s3:::{b_off}/postgres/*", f"arn:aws:s3:::{b_off}/minio-restic/*"]},
                {"Effect": "Allow", "Action": ["s3:DeleteObject"], "Resource": [f"arn:aws:s3:::{b_off}/minio-restic/locks/*"]},
            ],
        })
        verifier_policy = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketVersions"], "Resource": [f"arn:aws:s3:::{b_off}"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:GetObjectRetention"], "Resource": [f"arn:aws:s3:::{b_off}/*"]},
            ],
        })
        mc_init_off = f"""
mc alias set off http://{c_offsite}:9000 offadmin offadmin_secret
cat << 'EOF' > /tmp/w.json
{writer_policy}
EOF
cat << 'EOF' > /tmp/v.json
{verifier_policy}
EOF
mc admin user add off backup_writer backup_writer_sec_123
mc admin policy create off backup-writer-pol /tmp/w.json
mc admin policy attach off backup-writer-pol --user backup_writer
mc admin user add off backup_verifier backup_verifier_sec_123
mc admin policy create off backup-verifier-pol /tmp/v.json
mc admin policy attach off backup-verifier-pol --user backup_verifier
"""
        _run([
            "docker", "run", "--rm", "--network", f"{net}_egress", "--entrypoint", "/bin/sh",
            "pgsty/mc:latest", "-c", mc_init_off,
        ])

        # Configure source MinIO with bucket versioning + read-only backup reader
        ro_policy = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:ListBucketVersions", "s3:GetBucketVersioning", "s3:GetBucketLocation"], "Resource": ["arn:aws:s3:::taskflow-attachments"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion"], "Resource": ["arn:aws:s3:::taskflow-attachments/*"]},
            ],
        })
        mc_init_src = f"""
mc alias set src http://{c_src_minio}:9000 srcadmin srcadmin_secret
mc mb -p src/taskflow-attachments
mc version enable src/taskflow-attachments
cat << 'EOF' > /tmp/ro.json
{ro_policy}
EOF
mc admin user add src taskflow_minio_backup minio_ro_sec_123
mc admin policy create src minio-ro-pol /tmp/ro.json
mc admin policy attach src minio-ro-pol --user taskflow_minio_backup
"""
        _run([
            "docker", "run", "--rm", "--network", f"{net}_data", "--entrypoint", "/bin/sh",
            "pgsty/mc:latest", "-c", mc_init_src,
        ])

        # 2. Start isolated source Postgres with WAL archiving enabled via s3_egress_proxy
        pg_env = [
            "-e", "POSTGRES_USER=taskflow_migrator",
            "-e", "POSTGRES_PASSWORD=migrator_drill_pw",
            "-e", "POSTGRES_DB=taskflow",
            "-e", "PG_BACKUP_USER=taskflow_backup",
            "-e", "PG_BACKUP_PASSWORD=backup_drill_pw",
            "-e", "BACKUP_ENABLED=true",
            "-e", f"WALG_S3_PREFIX=s3://{b_off}/postgres",
            "-e", f"WALG_LIBSODIUM_KEY={walg_key}",
            "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64",
            "-e", "WALG_COMPRESSION_METHOD=zstd",
            "-e", f"AWS_ENDPOINT=http://{c_offsite}:9000",
            "-e", "AWS_REGION=us-east-1",
            "-e", "AWS_S3_FORCE_PATH_STYLE=true",
            "-e", "AWS_ACCESS_KEY_ID=backup_writer",
            "-e", "AWS_SECRET_ACCESS_KEY=backup_writer_sec_123",
            "-e", f"HTTPS_PROXY=http://{c_proxy}:8888",
            "-e", f"HTTP_PROXY=http://{c_proxy}:8888",
            "-e", f"NO_PROXY=localhost,127.0.0.1,{c_src_minio},{c_dst_minio},{c_proxy}",
        ]
        _run([
            "docker", "run", "-d", "--rm", "--name", c_src_pg,
            "--network", f"{net}_data",
            *pg_env,
            pg_img,
            "postgres", "-c", "wal_level=replica", "-c", "archive_mode=on",
            "-c", "archive_timeout=300", "-c", "wal_compression=zstd",
            "-c", "archive_command=/usr/local/bin/pg-wal-archive.sh %p %f",
        ])

        for _ in range(40):
            r = _run(
                ["docker", "exec", c_src_pg, "pg_isready", "-h", "127.0.0.1", "-U", "taskflow_migrator", "-d", "taskflow"],
                check=False,
            )
            if r.returncode == 0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Isolated source Postgres failed to become ready")

        # Verify taskflow_backup role least privilege & wal-g storage connectivity
        _run(["docker", "exec", c_src_pg, "/usr/local/bin/ensure-backup-role.sh"])
        _run(["docker", "exec", "-u", "postgres", c_src_pg, "wal-g", "st", "check", "read"])
        priv_sql = """
CREATE TABLE public.p0c_markers (id serial primary key, label text not null, created_at timestamptz default now());
CREATE TABLE public.attachments (
    id uuid primary key,
    organization_id uuid not null,
    project_id uuid not null,
    issue_id uuid not null,
    storage_key text not null,
    mime_type text not null,
    size_bytes bigint not null,
    checksum_sha256 text not null,
    status text not null,
    created_at timestamptz default now(),
    deleted_at timestamptz
);
CREATE SCHEMA internal_security;
CREATE TABLE internal_security.auth_secrets (kid text primary key);
INSERT INTO internal_security.auth_secrets VALUES ('key-drill-1');
REVOKE ALL ON SCHEMA internal_security FROM taskflow_backup;
REVOKE ALL ON public.p0c_markers, public.attachments FROM taskflow_backup;
SELECT usesuper, usebypassrls, userepl FROM pg_user WHERE usename = 'taskflow_backup';
SELECT has_function_privilege('taskflow_backup', 'pg_catalog.pg_backup_start(text, boolean)', 'EXECUTE'),
       has_function_privilege('taskflow_backup', 'pg_catalog.pg_backup_stop(boolean)', 'EXECUTE'),
       has_function_privilege('taskflow_backup', 'pg_catalog.pg_switch_wal()', 'EXECUTE'),
       has_table_privilege('taskflow_backup', 'public.attachments', 'SELECT'),
       has_schema_privilege('taskflow_backup', 'internal_security', 'USAGE');
"""
        priv_res = _run(["docker", "exec", "-i", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-At"], input_text=priv_sql)
        assert "f|f|f" in priv_res.stdout
        assert "t|t|t|f|f" in priv_res.stdout

        # 3. Start backup_runner container early so we can also manipulate internal MinIOs safely without host ports
        age_key_out = _run(["docker", "run", "--rm", "--entrypoint", "/bin/sh", backup_img, "-c", "age-keygen"]).stdout
        age_pub = next(line.split("public key: ")[1].strip() for line in age_key_out.splitlines() if "public key:" in line)
        age_priv_file = tmp_path / "age.key"
        age_priv_file.write_text(age_key_out, encoding="utf-8")

        backup_env = [
            "-e", f"PG_BACKUP_DB_URL=postgresql://taskflow_backup:backup_drill_pw@{c_src_pg}:5432/taskflow",
            "-e", f"WALG_S3_PREFIX=s3://{b_off}/postgres",
            "-e", f"WALG_LIBSODIUM_KEY={walg_key}",
            "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64",
            "-e", f"AWS_ENDPOINT=http://{c_offsite}:9000",
            "-e", "AWS_REGION=us-east-1",
            "-e", "AWS_S3_FORCE_PATH_STYLE=true",
            "-e", f"MINIO_SOURCE_ENDPOINT=http://{c_src_minio}:9000",
            "-e", "MINIO_SOURCE_BUCKET=taskflow-attachments",
            "-e", "MINIO_BACKUP_USER=taskflow_minio_backup",
            "-e", "MINIO_BACKUP_PASSWORD=minio_ro_sec_123",
            "-e", f"RESTIC_REPOSITORY=s3:http://{c_offsite}:9000/{b_off}/minio-restic",
            "-e", f"RESTIC_PASSWORD={restic_pw}",
            "-e", f"BACKUP_AGE_PUBLIC_KEY={age_pub}",
            "-e", f"BACKUP_S3_ENDPOINT=http://{c_offsite}:9000",
            "-e", f"BACKUP_S3_BUCKET={b_off}",
            "-e", "BACKUP_S3_REGION=us-east-1",
            "-e", "BACKUP_S3_ACCESS_KEY=backup_writer",
            "-e", "BACKUP_S3_SECRET_KEY=backup_writer_sec_123",
            "-e", "BACKUP_VERIFIER_S3_ACCESS_KEY=backup_verifier",
            "-e", "BACKUP_VERIFIER_S3_SECRET_KEY=backup_verifier_sec_123",
            "-e", "BACKUP_OBJECT_LOCK_DAYS=1",
            "-e", "BACKUP_OBJECT_LOCK_MODE=COMPLIANCE",
            "-e", "BACKUP_REQUIRE_OBJECT_LOCK=true",
            "-e", "TMPDIR=/var/lib/taskflow-backup/staging",
            "-e", "BACKUP_STAGING_DIR=/var/lib/taskflow-backup/staging",
            "-e", "BACKUP_STAGING_MIN_FREE_MB=16",
            "-e", "BACKUP_STAGING_MAX_USAGE_RATIO=0.85",
            "-e", f"HTTPS_PROXY=http://{c_proxy}:8888",
            "-e", f"HTTP_PROXY=http://{c_proxy}:8888",
            "-e", f"NO_PROXY=localhost,127.0.0.1,{c_src_pg},{c_src_minio},{c_dst_minio},{c_proxy}",
        ]
        _run([
            "docker", "run", "-d", "--rm", "--name", c_backup,
            "--network", f"{net}_data",
            *backup_env,
            backup_img, "sleep", "600",
        ])

        # Verify proxy blocks unallowlisted source MinIO (403 / ProxyError)
        proxy_deny_check = (
            "import boto3, botocore.config\n"
            f"c = boto3.client('s3', endpoint_url='http://{c_src_minio}:9000', "
            "aws_access_key_id='srcadmin', aws_secret_access_key='srcadmin_secret', "
            f"config=botocore.config.Config(proxies={{'http': 'http://{c_proxy}:8888'}}))\n"
            "try:\n"
            "    c.list_buckets()\n"
            "    raise SystemExit(1)\n"
            "except Exception as e:\n"
            "    print('PROXY_DENIED:', type(e).__name__)\n"
        )
        proxy_res = _run(["docker", "exec", c_backup, "python3", "-c", proxy_deny_check])
        assert "PROXY_DENIED:" in proxy_res.stdout

        # 4. Verify non-root postgres supercronic schedule + execute pg-physical-backup.sh
        cron_cfg = _run(["docker", "exec", c_src_pg, "cat", "/var/lib/postgresql/wal-status/basebackup.cron"]).stdout
        assert "0 2 * * * /usr/local/bin/pg-physical-backup.sh" in cron_cfg
        ps_out = _run(["docker", "exec", c_src_pg, "ps", "-eo", "user=,comm="]).stdout
        assert any("postgres" in line and "supercronic" in line for line in ps_out.splitlines())

        _run([
            "docker", "exec", "-u", "postgres",
            "-e", "PG_BACKUP_USER=taskflow_backup",
            "-e", "PG_BACKUP_PASSWORD=backup_drill_pw",
            c_src_pg, "/usr/local/bin/pg-physical-backup.sh",
        ])
        phys_prom_1 = _run(["docker", "exec", c_src_pg, "cat", "/var/lib/postgresql/wal-status/pg_physical_basebackup_metrics.prom"]).stdout
        ts_phys_1 = int(next(line.split()[1] for line in phys_prom_1.splitlines() if line.startswith("taskflow_pg_physical_basebackup_last_success_unixtime ")))
        assert ts_phys_1 > 0

        # Failure injection: stop s3_egress_proxy -> verify pg-physical-backup.sh & pg-wal-archive.sh fail closed
        _run(["docker", "stop", c_proxy])
        phys_fail = _run([
            "docker", "exec", "-u", "postgres",
            "-e", "PG_BACKUP_USER=taskflow_backup",
            "-e", "PG_BACKUP_PASSWORD=backup_drill_pw",
            "-e", "PG_BASEBACKUP_MAX_ATTEMPTS=1",
            "-e", "PG_BASEBACKUP_PRECHECK_TIMEOUT=8",
            c_src_pg, "/usr/local/bin/pg-physical-backup.sh",
        ], check=False)
        assert phys_fail.returncode != 0
        phys_prom_fail = _run(["docker", "exec", c_src_pg, "cat", "/var/lib/postgresql/wal-status/pg_physical_basebackup_metrics.prom"]).stdout
        assert int(next(line.split()[1] for line in phys_prom_fail.splitlines() if line.startswith("taskflow_pg_physical_basebackup_last_success_unixtime "))) == ts_phys_1
        assert int(next(line.split()[1] for line in phys_prom_fail.splitlines() if line.startswith("taskflow_pg_physical_basebackup_failures_total "))) >= 1

        _run(["docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c", "INSERT INTO public.p0c_markers(label) VALUES ('during_proxy_outage'); SELECT pg_switch_wal();"])
        time.sleep(2.5)
        wal_metrics_failed = _run(["docker", "exec", c_src_pg, "cat", "/var/lib/postgresql/wal-status/pg_wal_metrics.prom"], check=False)
        assert "taskflow_pg_wal_archive_failures_total" in wal_metrics_failed.stdout

        _run([
            "docker", "run", "-d", "--rm", "--name", c_proxy,
            "--network", f"{net}_data",
            "-e", f"BACKUP_S3_ALLOW_HOSTS={c_offsite}",
            "-e", "BACKUP_S3_ALLOW_PORTS=9000",
            proxy_img,
        ])
        _run(["docker", "network", "connect", f"{net}_egress", c_proxy])
        time.sleep(1.5)
        _run(["docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c", "SELECT pg_switch_wal();"])
        time.sleep(2.5)

        # 5. Create attachments (READY, between-snapshot deleted, PENDING, post-T READY) + DB marker before T
        def _put_src_obj(key: str, body: bytes) -> None:
            py = (
                "import boto3, sys\n"
                f"s3 = boto3.client('s3', endpoint_url='http://{c_src_minio}:9000', aws_access_key_id='srcadmin', aws_secret_access_key='srcadmin_secret')\n"
                f"s3.put_object(Bucket='taskflow-attachments', Key={key!r}, Body=sys.stdin.buffer.read(), ContentType='text/plain')\n"
            )
            _run(["docker", "exec", "-i", c_backup, "python3", "-c", py], input_text=body.decode("utf-8"))

        def _put_att(att_id: str, key: str, body: bytes, status_val: str) -> str:
            sha = hashlib.sha256(body).hexdigest()
            _put_src_obj(key, body)
            org_u = "11111111-1111-1111-1111-111111111111"
            proj_u = "22222222-2222-2222-2222-222222222222"
            iss_u = "33333333-3333-3333-3333-333333333333"
            _run([
                "docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c",
                f"INSERT INTO public.attachments(id,organization_id,project_id,issue_id,storage_key,mime_type,size_bytes,checksum_sha256,status) "
                f"VALUES ('{att_id}','{org_u}','{proj_u}','{iss_u}','{key}','text/plain',{len(body)},'{sha}','{status_val}');",
            ])
            return sha

        att1_key = "orgs/o1/projects/p1/issues/i1/ready-secret-payload.txt"
        att_between_key = "orgs/o1/projects/p1/issues/i1/between-snapshot-deleted.txt"
        att_pending_key = "orgs/o1/projects/p1/issues/i1/pending-inflight.txt"
        att_post_key = "orgs/o1/projects/p1/issues/i1/post-target-upload.txt"

        _put_att(str(uuid.uuid4()), att1_key, b"TASKFLOW_PLAINTEXT_MARKER_READY_001", "READY")
        _put_att(str(uuid.uuid4()), att_between_key, b"TASKFLOW_BETWEEN_SNAPSHOT_PAYLOAD_002", "READY")
        _run([
            "docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c",
            f"INSERT INTO public.attachments(id,organization_id,project_id,issue_id,storage_key,mime_type,size_bytes,checksum_sha256,status) "
            f"VALUES ('{uuid.uuid4()}','11111111-1111-1111-1111-111111111111','22222222-2222-2222-2222-222222222222','33333333-3333-3333-3333-333333333333','{att_pending_key}','text/plain',12,'{'0'*64}','PENDING');",
        ])
        _run(["docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c", "INSERT INTO public.p0c_markers(label) VALUES ('pre_t_keep_marker');"])

        # Capture exact UTC PITR target time T right after committed state
        time.sleep(1.2)
        t_target = _run(["docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-At", "-c", "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US+00');"]).stdout.strip()
        time.sleep(1.5)

        # Post-T destructive database deletion + between-snapshot MinIO delete + post-T upload
        _run([
            "docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c",
            "DELETE FROM public.p0c_markers WHERE label = 'pre_t_keep_marker'; "
            "INSERT INTO public.p0c_markers(label) VALUES ('post_t_bad_marker'); "
            f"UPDATE public.attachments SET status='PURGED', deleted_at=now() WHERE storage_key='{att_between_key}'; "
            "SELECT pg_switch_wal();",
        ])
        del_py = (
            "import boto3\n"
            f"s3 = boto3.client('s3', endpoint_url='http://{c_src_minio}:9000', aws_access_key_id='srcadmin', aws_secret_access_key='srcadmin_secret')\n"
            f"s3.delete_object(Bucket='taskflow-attachments', Key={att_between_key!r})\n"
        )
        _run(["docker", "exec", c_backup, "python3", "-c", del_py])
        _put_att(str(uuid.uuid4()), att_post_key, b"POST_T_OBJECT_MUST_NOT_APPEAR", "READY")
        _run(["docker", "exec", c_src_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c", "SELECT pg_switch_wal();"])
        time.sleep(2.0)

        # 6. Run backup_minio.sh + backup_postgres.sh (globals only) + verify_backups.sh
        _run(["docker", "exec", c_backup, "/opt/taskflow-backup/scripts/backup_minio.sh"])
        _run(["docker", "exec", c_backup, "/opt/taskflow-backup/scripts/backup_postgres.sh"])
        # Confirm globals-only export advances globals metric ONLY and never alters physical basebackup metric
        phys_prom_after_globals = _run(["docker", "exec", c_src_pg, "cat", "/var/lib/postgresql/wal-status/pg_physical_basebackup_metrics.prom"]).stdout
        assert int(next(line.split()[1] for line in phys_prom_after_globals.splitlines() if line.startswith("taskflow_pg_physical_basebackup_last_success_unixtime "))) == ts_phys_1
        globals_prom = _run(["docker", "exec", c_backup, "cat", "/var/lib/taskflow-backup/metrics/pg_globals_metrics.prom"]).stdout
        assert "taskflow_pg_globals_export_last_success_unixtime" in globals_prom
        assert "taskflow_pg_physical_basebackup_last_success_unixtime" not in globals_prom

        _run(["docker", "exec", c_backup, "/opt/taskflow-backup/scripts/verify_backups.sh"])
        measured_rpo_s = round(time.monotonic() - drill_start, 2)

        # Verify age-encrypted globals export fails without key & decrypts with offline age key
        globals_key = next(o["Key"] for o in offsite_s3.list_objects_v2(Bucket=b_off, Prefix="postgres/globals/").get("Contents", []))
        globals_cipher = offsite_s3.get_object(Bucket=b_off, Key=globals_key)["Body"].read()
        assert b"CREATE ROLE" not in globals_cipher
        cipher_file = tmp_path / "globals.sql.age"
        cipher_file.write_bytes(globals_cipher)
        dec_ok = _run([
            "docker", "run", "--rm",
            "-v", f"{cipher_file}:/tmp/g.age:ro",
            "-v", f"{age_priv_file}:/tmp/age.key:ro",
            "--entrypoint", "age", backup_img, "-d", "-i", "/tmp/age.key", "/tmp/g.age",
        ])
        assert "taskflow_backup" in dec_ok.stdout

        # Verify metrics_exporter serves Prometheus metrics on /metrics and /health
        metrics_check = _run([
            "docker", "exec", c_backup, "python3", "-c",
            "import subprocess, time, urllib.request\n"
            "p = subprocess.Popen(['python3', '/opt/taskflow-backup/scripts/metrics_exporter.py'])\n"
            "time.sleep(0.5)\n"
            "health = urllib.request.urlopen('http://127.0.0.1:9189/health').read().decode().strip()\n"
            "assert health == 'ok'\n"
            "body = urllib.request.urlopen('http://127.0.0.1:9189/metrics').read().decode()\n"
            "p.terminate()\n"
            "print(body)\n"
        ]).stdout
        assert "taskflow_minio_snapshot_last_success_unixtime" in metrics_check
        assert "taskflow_backup_verify_last_success_unixtime" in metrics_check

        # Verify client-side encryption: raw S3 payloads contain no plaintext markers
        off_objs = offsite_s3.list_objects_v2(Bucket=b_off).get("Contents", [])
        assert any(o["Key"].startswith("postgres/") for o in off_objs)
        assert any(o["Key"].startswith("minio-restic/") for o in off_objs)
        for obj in off_objs[:12]:
            raw = offsite_s3.get_object(Bucket=b_off, Key=obj["Key"])["Body"].read()
            assert b"TASKFLOW_PLAINTEXT_MARKER_READY_001" not in raw
            assert b"pre_t_keep_marker" not in raw
            assert b"taskflow_backup" not in raw

        # Verify writer CANNOT delete immutable objects and COMPLIANCE blocks admin delete
        writer_s3 = boto3.client(
            "s3",
            endpoint_url="http://127.0.0.1:19100",
            aws_access_key_id="backup_writer",
            aws_secret_access_key="backup_writer_sec_123",
            region_name="us-east-1",
        )
        snap_key = next(o["Key"] for o in off_objs if o["Key"].startswith("minio-restic/snapshots/"))
        with pytest.raises(ClientError) as exc_del:
            writer_s3.delete_object(Bucket=b_off, Key=snap_key)
        assert exc_del.value.response["Error"]["Code"] == "AccessDenied"
        snap_ver = offsite_s3.list_object_versions(Bucket=b_off, Prefix=snap_key)["Versions"][0]["VersionId"]
        with pytest.raises(ClientError):
            offsite_s3.delete_object(Bucket=b_off, Key=snap_key, VersionId=snap_ver)

        # Verify prune_retention.sh fails closed cleanly when guardrail checks trigger
        prune_bad = _run([
            "docker", "exec", "-e", "BACKUP_ALLOW_PRUNE=true", "-e", "BACKUP_KEEP_RESTIC_DAYS=1",
            "-e", "BACKUP_MAINTAINER_S3_ACCESS_KEY=x", "-e", "BACKUP_MAINTAINER_S3_SECRET_KEY=y",
            c_backup, "/opt/taskflow-backup/scripts/prune_retention.sh",
        ], check=False)
        assert prune_bad.returncode != 0

        # 7. Execute ISOLATED PITR + MinIO restore drill (measuring RTO!)
        rto_start = time.monotonic()
        _run([
            "docker", "run", "-d", "--rm", "--name", c_dst_pg,
            "--network", f"{net}_data",
            "-e", "POSTGRES_USER=taskflow_migrator",
            "-e", "POSTGRES_PASSWORD=migrator_drill_pw",
            "-e", f"WALG_S3_PREFIX=s3://{b_off}/postgres",
            "-e", f"WALG_LIBSODIUM_KEY={walg_key}",
            "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64",
            "-e", f"AWS_ENDPOINT=http://{c_offsite}:9000",
            "-e", "AWS_REGION=us-east-1",
            "-e", "AWS_S3_FORCE_PATH_STYLE=true",
            "-e", "AWS_ACCESS_KEY_ID=backup_verifier",
            "-e", "AWS_SECRET_ACCESS_KEY=backup_verifier_sec_123",
            "-e", f"HTTPS_PROXY=http://{c_proxy}:8888",
            "-e", f"HTTP_PROXY=http://{c_proxy}:8888",
            pg_img, "sleep", "600",
        ])
        _run([
            "docker", "exec", "-u", "postgres", c_dst_pg, "sh", "-c",
            f"wal-g backup-fetch /tmp/pitr_data LATEST && "
            f"printf \"restore_command = '/usr/local/bin/pg-wal-restore.sh \\\"%%f\\\" \\\"%%p\\\"'\\n"
            f"recovery_target_time = '{t_target}'\\n"
            f"recovery_target_inclusive = 'true'\\n"
            f"recovery_target_action = 'promote'\\n"
            f"listen_addresses = '*'\\n"
            f"archive_mode = off\\n\" > /tmp/pitr_data/postgresql.auto.conf && "
            f"touch /tmp/pitr_data/recovery.signal && chmod 700 /tmp/pitr_data && "
            f"pg_ctl -D /tmp/pitr_data -o '-p 5432 -k /var/run/postgresql' -l /tmp/pitr.log start"
        ])

        for _ in range(30):
            r = _run(["docker", "exec", "-u", "postgres", c_dst_pg, "pg_isready", "-U", "taskflow_migrator", "-d", "taskflow"], check=False)
            in_rec = _run(["docker", "exec", "-u", "postgres", c_dst_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-At", "-c", "SELECT pg_is_in_recovery();"], check=False)
            if r.returncode == 0 and in_rec.stdout.strip() == "f":
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("PITR restored Postgres did not promote in time")

        restored_labels = _run([
            "docker", "exec", "-u", "postgres", c_dst_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow",
            "-At", "-c", "SELECT label FROM public.p0c_markers ORDER BY id;"
        ]).stdout.splitlines()
        archive_after = _run([
            "docker", "exec", "-u", "postgres", c_dst_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow",
            "-At", "-c", "SHOW archive_mode;"
        ]).stdout.strip()
        assert archive_after == "off"
        assert "pre_t_keep_marker" in restored_labels
        assert "post_t_bad_marker" not in restored_labels

        # Restore restic MinIO snapshot in c_backup & reconcile against PITR DB at T_TARGET
        t_iso = t_target.replace(" ", "T")
        _run([
            "docker", "exec", "-e", "AWS_ACCESS_KEY_ID=backup_verifier", "-e", "AWS_SECRET_ACCESS_KEY=backup_verifier_sec_123",
            c_backup, "sh", "-c",
            "mkdir -p /tmp/backup/restored_minio && restic restore --no-lock latest --target /tmp/backup/restored_minio"
        ])
        manifest_loc = _run([
            "docker", "exec", c_backup, "sh", "-c",
            "find /tmp/backup/restored_minio -name versions_manifest.json | head -n 1"
        ]).stdout.strip()
        restore_out = _run([
            "docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/restore_minio_point_in_time.py",
            "--db-url", f"postgresql://taskflow_migrator:migrator_drill_pw@{c_dst_pg}:5432/taskflow",
            "--manifest", manifest_loc,
            "--target-time", t_iso,
            "--target-endpoint", f"http://{c_dst_minio}:9000",
            "--target-bucket", "taskflow-attachments",
            "--target-access-key", "dstadmin",
            "--target-secret-key", "dstadmin_secret",
        ]).stdout
        res_summary = json.loads(restore_out)
        assert res_summary["ready_total"] == 2
        assert res_summary["restored"] == 2
        assert res_summary["missing"] == []
        assert res_summary["corrupt"] == []

        # Confirm post-T object did NOT appear in restored head bucket
        list_dst_py = (
            "import boto3, json\n"
            f"s3 = boto3.client('s3', endpoint_url='http://{c_dst_minio}:9000', aws_access_key_id='dstadmin', aws_secret_access_key='dstadmin_secret')\n"
            "print(json.dumps([o['Key'] for o in s3.list_objects_v2(Bucket='taskflow-attachments').get('Contents', [])]))\n"
        )
        dst_keys = json.loads(_run(["docker", "exec", c_backup, "python3", "-c", list_dst_py]).stdout)
        assert att1_key in dst_keys
        assert att_between_key in dst_keys
        assert att_post_key not in dst_keys

        # Run reconcile_attachments.py against live restored MinIO + PITR DB
        rec_ok = _run([
            "docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/reconcile_attachments.py",
            "--db-url", f"postgresql://taskflow_migrator:migrator_drill_pw@{c_dst_pg}:5432/taskflow",
            "--endpoint", f"http://{c_dst_minio}:9000",
            "--bucket", "taskflow-attachments",
            "--access-key", "dstadmin",
            "--secret-key", "dstadmin_secret",
        ])
        assert json.loads(rec_ok.stdout)["passed"] is True

        # Negative test: corrupt restored blob and verify reconcile_attachments returns exit 2
        corrupt_py = (
            "import boto3\n"
            f"s3 = boto3.client('s3', endpoint_url='http://{c_dst_minio}:9000', aws_access_key_id='dstadmin', aws_secret_access_key='dstadmin_secret')\n"
            f"s3.put_object(Bucket='taskflow-attachments', Key={att1_key!r}, Body=b'CORRUPTED')\n"
        )
        _run(["docker", "exec", c_backup, "python3", "-c", corrupt_py])
        rec_fail = _run([
            "docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/reconcile_attachments.py",
            "--db-url", f"postgresql://taskflow_migrator:migrator_drill_pw@{c_dst_pg}:5432/taskflow",
            "--endpoint", f"http://{c_dst_minio}:9000",
            "--bucket", "taskflow-attachments",
            "--access-key", "dstadmin",
            "--secret-key", "dstadmin_secret",
        ], check=False)
        assert rec_fail.returncode == 2
        assert att1_key in json.loads(rec_fail.stdout)["corrupt_ready"]

        measured_rto_s = round(time.monotonic() - rto_start, 2)
        _run(["docker", "exec", c_backup, "/opt/taskflow-backup/scripts/record_dr_drill.sh", str(measured_rto_s)])
        dr_prom = _run(["docker", "exec", c_backup, "cat", "/var/lib/taskflow-backup/metrics/dr_drill_metrics.prom"]).stdout
        assert f"taskflow_dr_drill_last_rto_seconds {measured_rto_s}" in dr_prom
        print(f"DRILL_METRICS_UTC={datetime.now(timezone.utc).isoformat()} RPO_S={measured_rpo_s} RTO_S={measured_rto_s}")

        # 8. Validate Prometheus rules with promtool
        _run([
            "docker", "run", "--rm",
            "-v", f"{REPO_ROOT / 'infra' / 'prometheus' / 'alerts.yml'}:/etc/prometheus/alerts.yml:ro",
            "--entrypoint", "promtool",
            "prom/prometheus:v2.55.0", "check", "rules", "/etc/prometheus/alerts.yml",
        ])

    finally:
        for cname in (c_backup, c_dst_pg, c_src_pg, c_proxy, c_dst_minio, c_src_minio, c_offsite):
            subprocess.run(["docker", "rm", "-f", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["docker", "network", "rm", f"{net}_data"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["docker", "network", "rm", f"{net}_egress"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_stage5e_p0c_remediation_object_lock_staging_and_wal_verify(tmp_path: Path) -> None:
    """Verify FIX 2 (Object Lock non-extension & expiry prune), FIX 3 (>128MB disk staging & ENOSPC preflight), and FIX 4 (fail-closed WAL verify)."""
    suffix = uuid.uuid4().hex[:8]
    net = f"taskflow-rem-net-{suffix}"
    c_offsite = f"rem-offsite-{suffix}"
    c_src_minio = f"rem-srcminio-{suffix}"
    c_pg = f"rem-pg-{suffix}"
    c_backup = f"rem-backup-{suffix}"
    v_staging = f"rem-staging-{suffix}"
    v_metrics = f"rem-metrics-{suffix}"

    pg_img = "taskflow-postgres:16-walg"
    backup_img = "taskflow-backup-p0c-test"
    _run(["docker", "build", "-t", pg_img, str(REPO_ROOT / "infra" / "postgres")])
    _run(["docker", "build", "-t", backup_img, str(REPO_ROOT / "infra" / "backup")])

    walg_key = "dGFza2Zsb3ctcDBjLXRlc3QtbGlic29kaXVtLWtleTA="
    restic_pw = f"rem-restic-{suffix}"

    try:
        _run(["docker", "network", "create", net])
        _run([
            "docker", "run", "-d", "--rm", "--name", c_offsite,
            "--network", net, "-p", "19101:9000",
            "-e", "MINIO_ROOT_USER=offadmin", "-e", "MINIO_ROOT_PASSWORD=offadmin_secret",
            "pgsty/minio:latest", "server", "/tmp/data",
        ])
        _run([
            "docker", "run", "-d", "--rm", "--name", c_src_minio,
            "--network", net, "-p", "19102:9000",
            "-e", "MINIO_ROOT_USER=srcadmin", "-e", "MINIO_ROOT_PASSWORD=srcadmin_secret",
            "pgsty/minio:latest", "server", "/tmp/data",
        ])
        _wait_http("http://127.0.0.1:19101/minio/health/live")
        _wait_http("http://127.0.0.1:19102/minio/health/live")

        off_s3 = boto3.client(
            "s3", endpoint_url="http://127.0.0.1:19101",
            aws_access_key_id="offadmin", aws_secret_access_key="offadmin_secret", region_name="us-east-1",
        )
        src_s3 = boto3.client(
            "s3", endpoint_url="http://127.0.0.1:19102",
            aws_access_key_id="srcadmin", aws_secret_access_key="srcadmin_secret", region_name="us-east-1",
        )
        b_lock = "rem-lock-backups"
        b_wal = "rem-wal-corrupt"
        off_s3.create_bucket(Bucket=b_lock, ObjectLockEnabledForBucket=True)
        off_s3.create_bucket(Bucket=b_wal)

        writer_pol = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketVersions", "s3:GetBucketObjectLockConfiguration"], "Resource": [f"arn:aws:s3:::{b_lock}", f"arn:aws:s3:::{b_wal}"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:PutObjectRetention", "s3:GetObjectRetention"], "Resource": [f"arn:aws:s3:::{b_lock}/postgres/*", f"arn:aws:s3:::{b_lock}/minio-restic/*", f"arn:aws:s3:::{b_wal}/*"]},
                {"Effect": "Allow", "Action": ["s3:DeleteObject"], "Resource": [f"arn:aws:s3:::{b_lock}/minio-restic/locks/*"]},
            ],
        })
        verifier_pol = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketVersions"], "Resource": [f"arn:aws:s3:::{b_lock}", f"arn:aws:s3:::{b_wal}"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:GetObjectRetention"], "Resource": [f"arn:aws:s3:::{b_lock}/*", f"arn:aws:s3:::{b_wal}/*"]},
            ],
        })
        maintainer_pol = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketVersions"], "Resource": [f"arn:aws:s3:::{b_lock}"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:DeleteObject", "s3:DeleteObjectVersion"], "Resource": [f"arn:aws:s3:::{b_lock}/*"]},
            ],
        })
        _run([
            "docker", "run", "--rm", "--network", net, "--entrypoint", "/bin/sh", "pgsty/mc:latest", "-c",
            f"""
mc alias set off http://{c_offsite}:9000 offadmin offadmin_secret
cat << 'EOF' > /tmp/w.json
{writer_pol}
EOF
cat << 'EOF' > /tmp/v.json
{verifier_pol}
EOF
cat << 'EOF' > /tmp/m.json
{maintainer_pol}
EOF
mc admin user add off bwriter bw_sec_123 && mc admin policy create off bw-pol /tmp/w.json && mc admin policy attach off bw-pol --user bwriter
mc admin user add off bverifier bv_sec_123 && mc admin policy create off bv-pol /tmp/v.json && mc admin policy attach off bv-pol --user bverifier
mc admin user add off bmaint bm_sec_123 && mc admin policy create off bm-pol /tmp/m.json && mc admin policy attach off bm-pol --user bmaint
""",
        ])

        # Source MinIO + scoped app rw account vs ro backup account
        src_ro_pol = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:ListBucketVersions", "s3:GetBucketVersioning", "s3:GetBucketLocation"], "Resource": ["arn:aws:s3:::taskflow-attachments"]},
                {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion"], "Resource": ["arn:aws:s3:::taskflow-attachments/*"]},
            ],
        })
        app_rw_pol = json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation"], "Resource": ["arn:aws:s3:::taskflow-attachments"]},
                {"Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"], "Resource": ["arn:aws:s3:::taskflow-attachments/*"]},
                {"Effect": "Deny", "Action": ["s3:DeleteObjectVersion", "s3:DeleteObjectVersionTagging", "s3:BypassGovernanceRetention", "s3:PutBucketVersioning"], "Resource": ["arn:aws:s3:::taskflow-attachments", "arn:aws:s3:::taskflow-attachments/*"]},
            ],
        })
        _run([
            "docker", "run", "--rm", "--network", net, "--entrypoint", "/bin/sh", "pgsty/mc:latest", "-c",
            f"""
mc alias set src http://{c_src_minio}:9000 srcadmin srcadmin_secret
mc mb -p src/taskflow-attachments
mc version enable src/taskflow-attachments
cat << 'EOF' > /tmp/ro.json
{src_ro_pol}
EOF
cat << 'EOF' > /tmp/app.json
{app_rw_pol}
EOF
mc admin user add src taskflow_minio_backup minio_ro_sec_123 && mc admin policy create src ro-pol /tmp/ro.json && mc admin policy attach src ro-pol --user taskflow_minio_backup
mc admin user add src taskflow_minio_app minio_app_sec_123 && mc admin policy create src app-pol /tmp/app.json && mc admin policy attach src app-pol --user taskflow_minio_app
""",
        ])

        # Verify scoped app user CANNOT permanently delete historical object versions
        app_s3 = boto3.client(
            "s3", endpoint_url="http://127.0.0.1:19102",
            aws_access_key_id="taskflow_minio_app", aws_secret_access_key="minio_app_sec_123", region_name="us-east-1",
        )
        put_app = app_s3.put_object(Bucket="taskflow-attachments", Key="scoped-check.txt", Body=b"hello")
        with pytest.raises(ClientError) as exc_app_delv:
            app_s3.delete_object(Bucket="taskflow-attachments", Key="scoped-check.txt", VersionId=put_app["VersionId"])
        assert exc_app_delv.value.response["Error"]["Code"] == "AccessDenied"
        app_s3.delete_object(Bucket="taskflow-attachments", Key="scoped-check.txt")

        # Start backup container with read-only rootfs, 32m tmpfs /tmp, 256m memory, and disk-backed staging mount
        _run(["docker", "volume", "create", v_staging])
        _run(["docker", "volume", "create", v_metrics])
        _run([
            "docker", "run", "-d", "--rm", "--name", c_backup,
            "--network", net,
            "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m", "--memory=256m",
            "-v", f"{v_staging}:/var/lib/taskflow-backup/staging",
            "-v", f"{v_metrics}:/var/lib/taskflow-backup/metrics",
            "-e", f"MINIO_SOURCE_ENDPOINT=http://{c_src_minio}:9000",
            "-e", "MINIO_SOURCE_BUCKET=taskflow-attachments",
            "-e", "MINIO_BACKUP_USER=taskflow_minio_backup",
            "-e", "MINIO_BACKUP_PASSWORD=minio_ro_sec_123",
            "-e", f"RESTIC_REPOSITORY=s3:http://{c_offsite}:9000/{b_lock}/minio-restic",
            "-e", f"RESTIC_PASSWORD={restic_pw}",
            "-e", f"BACKUP_S3_ENDPOINT=http://{c_offsite}:9000",
            "-e", f"BACKUP_S3_BUCKET={b_lock}",
            "-e", "BACKUP_S3_REGION=us-east-1",
            "-e", "BACKUP_S3_ACCESS_KEY=bwriter",
            "-e", "BACKUP_S3_SECRET_KEY=bw_sec_123",
            "-e", "BACKUP_VERIFIER_S3_ACCESS_KEY=bverifier",
            "-e", "BACKUP_VERIFIER_S3_SECRET_KEY=bv_sec_123",
            "-e", "BACKUP_OBJECT_LOCK_DAYS=14",
            "-e", "BACKUP_OBJECT_LOCK_MODE=COMPLIANCE",
            "-e", "BACKUP_REQUIRE_OBJECT_LOCK=true",
            "-e", "TMPDIR=/var/lib/taskflow-backup/staging",
            "-e", "BACKUP_STAGING_DIR=/var/lib/taskflow-backup/staging",
            "-e", "BACKUP_STAGING_MIN_FREE_MB=16",
            "-e", "BACKUP_STAGING_MAX_USAGE_RATIO=0.85",
            backup_img, "sleep", "600",
        ])

        # --- TEST FIX 2: Object Lock non-extension, expiry, shortening, new version, and pruning ---
        from datetime import timedelta

        r1 = off_s3.put_object(Bucket=b_lock, Key="minio-restic/data/ab/obj1", Body=b"cipher-v1")
        v1 = r1["VersionId"]
        r_13h = off_s3.put_object(
            Bucket=b_lock, Key="minio-restic/snapshots/s1", Body=b"snap-13h",
            ObjectLockMode="COMPLIANCE",
            ObjectLockRetainUntilDate=datetime.now(timezone.utc) + timedelta(days=13, hours=11),
        )
        v_13h = r_13h["VersionId"]
        exp_13h_before = off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/snapshots/s1", VersionId=v_13h)["Retention"]["RetainUntilDate"]
        r_exp = off_s3.put_object(
            Bucket=b_lock, Key="minio-restic/data/ab/expired-obj", Body=b"cipher-exp",
            ObjectLockMode="COMPLIANCE",
            ObjectLockRetainUntilDate=datetime.now(timezone.utc) + timedelta(seconds=3),
        )
        v_exp = r_exp["VersionId"]
        time.sleep(4.2)  # Wait for v_exp retention to expire

        run_lock_1 = _run(["docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/apply_object_lock.py", "--prefix", "minio-restic/"]).stdout
        assert "applied=1" in run_lock_1
        assert "skipped_active=1" in run_lock_1
        assert "skipped_expired=1" in run_lock_1

        v1_until_1 = off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/data/ab/obj1", VersionId=v1)["Retention"]["RetainUntilDate"]
        exp_13h_after = off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/snapshots/s1", VersionId=v_13h)["Retention"]["RetainUntilDate"]
        v_exp_after = off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/data/ab/expired-obj", VersionId=v_exp)["Retention"]["RetainUntilDate"]
        assert exp_13h_after == exp_13h_before  # 13h elapsed retention NOT extended
        assert v_exp_after <= datetime.now(timezone.utc)  # Expired retention NOT renewed

        # Re-run ("10 min later"): active retention on v1 must remain identical
        run_lock_2 = _run(["docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/apply_object_lock.py", "--prefix", "minio-restic/"]).stdout
        assert "applied=0" in run_lock_2
        assert "skipped_active=2" in run_lock_2
        assert off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/data/ab/obj1", VersionId=v1)["Retention"]["RetainUntilDate"] == v1_until_1

        # COMPLIANCE retention cannot be shortened even by admin
        with pytest.raises(ClientError):
            off_s3.put_object_retention(
                Bucket=b_lock, Key="minio-restic/data/ab/obj1", VersionId=v1,
                Retention={"Mode": "COMPLIANCE", "RetainUntilDate": datetime.now(timezone.utc) + timedelta(days=1)},
            )

        # New version of same key receives retention while older version stays untouched
        v2 = off_s3.put_object(Bucket=b_lock, Key="minio-restic/data/ab/obj1", Body=b"cipher-v2")["VersionId"]
        run_lock_3 = _run(["docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/apply_object_lock.py", "--prefix", "minio-restic/"]).stdout
        assert "applied=1" in run_lock_3
        assert off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/data/ab/obj1", VersionId=v1)["Retention"]["RetainUntilDate"] == v1_until_1
        assert off_s3.get_object_retention(Bucket=b_lock, Key="minio-restic/data/ab/obj1", VersionId=v2)["Retention"]["RetainUntilDate"] > v1_until_1

        # Protected version cannot be deleted by maintainer; expired version CAN be deleted by isolated maintainer
        maint_s3 = boto3.client("s3", endpoint_url="http://127.0.0.1:19101", aws_access_key_id="bmaint", aws_secret_access_key="bm_sec_123", region_name="us-east-1")
        with pytest.raises(ClientError):
            maint_s3.delete_object(Bucket=b_lock, Key="minio-restic/data/ab/obj1", VersionId=v1)
        maint_s3.delete_object(Bucket=b_lock, Key="minio-restic/data/ab/expired-obj", VersionId=v_exp)

        # --- TEST FIX 3: Export > 128 MB dataset using disk staging + low-space preflight failure + flock ---
        chunk_20m = b"A" * (20 * 1024 * 1024)
        for i in range(7):  # 140 MiB > 128 MiB tmpfs!
            src_s3.put_object(Bucket="taskflow-attachments", Key=f"big/blob-{i}.bin", Body=chunk_20m)

        _run(["docker", "exec", c_backup, "/opt/taskflow-backup/scripts/backup_minio.sh"])
        snaps_before = _run(["docker", "exec", "-e", "AWS_ACCESS_KEY_ID=bverifier", "-e", "AWS_SECRET_ACCESS_KEY=bv_sec_123", c_backup, "restic", "snapshots", "--no-lock", "--json"]).stdout
        assert len(json.loads(snaps_before)) >= 1
        leftover = _run(["docker", "exec", c_backup, "sh", "-c", "ls -d /var/lib/taskflow-backup/staging/minio-staging-* 2>/dev/null || true"]).stdout.strip()
        assert leftover == ""
        staging_prom = _run(["docker", "exec", c_backup, "cat", "/var/lib/taskflow-backup/metrics/staging_metrics.prom"]).stdout
        assert "taskflow_backup_staging_estimated_export_bytes" in staging_prom

        # Low-space simulation (32m staging tmpfs < 140 MiB export) must fail BEFORE downloading & leave restic intact
        low_space = _run([
            "docker", "run", "--rm", "--network", net,
            "--read-only", "--tmpfs", "/tmp:rw,size=8m", "--tmpfs", "/var/lib/taskflow-backup/metrics:rw,size=8m,uid=10001,gid=10001", "--tmpfs", "/var/lib/taskflow-backup/staging:rw,size=32m,uid=10001,gid=10001",
            "-e", f"MINIO_SOURCE_ENDPOINT=http://{c_src_minio}:9000", "-e", "MINIO_SOURCE_BUCKET=taskflow-attachments",
            "-e", "MINIO_BACKUP_USER=taskflow_minio_backup", "-e", "MINIO_BACKUP_PASSWORD=minio_ro_sec_123",
            "-e", f"RESTIC_REPOSITORY=s3:http://{c_offsite}:9000/{b_lock}/minio-restic", "-e", f"RESTIC_PASSWORD={restic_pw}",
            "-e", "BACKUP_S3_ACCESS_KEY=bwriter", "-e", "BACKUP_S3_SECRET_KEY=bw_sec_123",
            "-e", "TMPDIR=/var/lib/taskflow-backup/staging", "-e", "BACKUP_STAGING_DIR=/var/lib/taskflow-backup/staging",
            "-e", "BACKUP_STAGING_MIN_FREE_MB=16", "-e", "BACKUP_STAGING_MAX_USAGE_RATIO=0.85",
            backup_img, "/opt/taskflow-backup/scripts/backup_minio.sh",
        ], check=False)
        assert low_space.returncode != 0
        assert "Insufficient staging free space" in low_space.stderr
        assert len(json.loads(_run(["docker", "exec", "-e", "AWS_ACCESS_KEY_ID=bverifier", "-e", "AWS_SECRET_ACCESS_KEY=bv_sec_123", c_backup, "restic", "snapshots", "--no-lock", "--json"]).stdout)) == len(json.loads(snaps_before))

        # Disabled/suspended bucket versioning must fail hard (exit != 0)
        src_s3.put_bucket_versioning(Bucket="taskflow-attachments", VersioningConfiguration={"Status": "Suspended"})
        ver_susp = _run(["docker", "exec", c_backup, "python3", "/opt/taskflow-backup/scripts/export_minio_versions.py", "--staging-dir", "/var/lib/taskflow-backup/staging/test-susp"], check=False)
        assert ver_susp.returncode != 0
        src_s3.put_bucket_versioning(Bucket="taskflow-attachments", VersioningConfiguration={"Status": "Enabled"})

        # Concurrent flock test: holding lock on distinct FD 201 forces child backup_minio.sh (FD 200) to skip overlap safely
        flock_out = _run([
            "docker", "exec", c_backup, "sh", "-c",
            "exec 201>/var/lib/taskflow-backup/staging/.minio-backup.lock; flock -x 201; /opt/taskflow-backup/scripts/backup_minio.sh",
        ])
        assert "skipping overlap" in flock_out.stderr

        # Verify globals export error trap increments taskflow_pg_globals_export_failures_total
        globals_bad = _run([
            "docker", "exec", "-e", "BACKUP_S3_ENDPOINT=http://127.0.0.1:59999",
            c_backup, "/opt/taskflow-backup/scripts/backup_postgres.sh",
        ], check=False)
        assert globals_bad.returncode != 0
        g_fail_prom = _run(["docker", "exec", c_backup, "cat", "/var/lib/taskflow-backup/metrics/pg_globals_metrics.prom"]).stdout
        assert int(next(line.split()[1] for line in g_fail_prom.splitlines() if line.startswith("taskflow_pg_globals_export_failures_total "))) >= 1

        # --- TEST FIX 4: Fail-closed WAL timeline verification & strict verifier credential checks ---
        _run([
            "docker", "run", "-d", "--rm", "--name", c_pg, "--network", net,
            "-e", "POSTGRES_USER=taskflow_migrator", "-e", "POSTGRES_PASSWORD=pw", "-e", "POSTGRES_DB=taskflow",
            "-e", "PG_BACKUP_USER=taskflow_backup", "-e", "PG_BACKUP_PASSWORD=bpw",
            "-e", "BACKUP_ENABLED=true", "-e", f"WALG_S3_PREFIX=s3://{b_wal}/postgres",
            "-e", f"WALG_LIBSODIUM_KEY={walg_key}", "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64",
            "-e", f"AWS_ENDPOINT=http://{c_offsite}:9000", "-e", "AWS_REGION=us-east-1", "-e", "AWS_S3_FORCE_PATH_STYLE=true",
            "-e", "AWS_ACCESS_KEY_ID=bwriter", "-e", "AWS_SECRET_ACCESS_KEY=bw_sec_123",
            "-e", "PG_BASEBACKUP_SCHEDULER=false",
            pg_img, "postgres", "-c", "wal_level=replica", "-c", "archive_mode=on",
            "-c", "archive_command=/usr/local/bin/pg-wal-archive.sh %p %f",
        ])
        for _ in range(30):
            if _run(["docker", "exec", c_pg, "pg_isready", "-h", "127.0.0.1", "-U", "taskflow_migrator"], check=False).returncode == 0:
                break
            time.sleep(0.5)
        _run(["docker", "exec", c_pg, "/usr/local/bin/ensure-backup-role.sh"])
        _run(["docker", "exec", "-u", "postgres", c_pg, "pg-physical-backup.sh"])
        _run(["docker", "exec", c_pg, "psql", "-U", "taskflow_migrator", "-d", "taskflow", "-c", "CREATE TABLE t_wal(id int); INSERT INTO t_wal VALUES (1); SELECT pg_switch_wal(); INSERT INTO t_wal VALUES (2); SELECT pg_switch_wal(); INSERT INTO t_wal VALUES (3); SELECT pg_switch_wal();"])
        time.sleep(2.5)

        pg_url_wal = f"postgresql://taskflow_backup:bpw@{c_pg}:5432/taskflow"

        # Valid verification with verifier credentials passes
        _run(["docker", "exec", "-e", f"PG_BACKUP_DB_URL={pg_url_wal}", "-e", f"WALG_S3_PREFIX=s3://{b_wal}/postgres", "-e", f"WALG_LIBSODIUM_KEY={walg_key}", "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64", "-e", "RESTIC_REPOSITORY=", c_backup, "/opt/taskflow-backup/scripts/verify_backups.sh"])

        # Missing verifier creds fails closed (no fallback to writer creds)
        miss_v = _run(["docker", "exec", "-e", f"PG_BACKUP_DB_URL={pg_url_wal}", "-e", "BACKUP_VERIFIER_S3_ACCESS_KEY=", "-e", "BACKUP_VERIFIER_S3_SECRET_KEY=", "-e", f"WALG_S3_PREFIX=s3://{b_wal}/postgres", "-e", f"WALG_LIBSODIUM_KEY={walg_key}", "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64", "-e", "RESTIC_REPOSITORY=", c_backup, "/opt/taskflow-backup/scripts/verify_backups.sh"], check=False)
        assert miss_v.returncode != 0

        # S3 read failure increments failure count and returns non-zero
        bad_v = _run(["docker", "exec", "-e", f"PG_BACKUP_DB_URL={pg_url_wal}", "-e", "BACKUP_VERIFIER_S3_SECRET_KEY=wrong", "-e", f"WALG_S3_PREFIX=s3://{b_wal}/postgres", "-e", f"WALG_LIBSODIUM_KEY={walg_key}", "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64", "-e", "RESTIC_REPOSITORY=", c_backup, "/opt/taskflow-backup/scripts/verify_backups.sh"], check=False)
        assert bad_v.returncode != 0

        # Corrupt/remove archived WAL segments in b_wal -> verify_backups.sh MUST fail non-zero and increment metric
        wal_objs = [o["Key"] for o in off_s3.list_objects_v2(Bucket=b_wal, Prefix="postgres/wal_").get("Contents", [])]
        assert wal_objs
        for wk in wal_objs:
            off_s3.delete_object(Bucket=b_wal, Key=wk)
        corrupt_v = _run(["docker", "exec", "-e", f"PG_BACKUP_DB_URL={pg_url_wal}", "-e", f"WALG_S3_PREFIX=s3://{b_wal}/postgres", "-e", f"WALG_LIBSODIUM_KEY={walg_key}", "-e", "WALG_LIBSODIUM_KEY_TRANSFORM=base64", "-e", "RESTIC_REPOSITORY=", c_backup, "/opt/taskflow-backup/scripts/verify_backups.sh"], check=False)
        assert corrupt_v.returncode != 0
        v_prom = _run(["docker", "exec", c_backup, "cat", "/var/lib/taskflow-backup/metrics/verify_metrics.prom"]).stdout
        assert int(next(line.split()[1] for line in v_prom.splitlines() if line.startswith("taskflow_backup_verify_failures_total "))) >= 3

    finally:
        for cname in (c_backup, c_pg, c_src_minio, c_offsite):
            subprocess.run(["docker", "rm", "-f", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for vname in (v_staging, v_metrics):
            subprocess.run(["docker", "volume", "rm", "-f", vname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["docker", "network", "rm", net], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
