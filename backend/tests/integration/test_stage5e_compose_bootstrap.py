import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import uuid

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    res = subprocess.run(["docker", "info"], capture_output=True, text=True)
    return res.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(),
    reason="Docker daemon is required for disposable Compose & bootstrap integration tests",
)


def _run(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    check: bool = True,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        env=merged_env,
        capture_output=True,
        text=True,
        check=check,
        timeout=timeout,
    )


def _wait_container_healthy(container_name: str, timeout_s: int = 90) -> None:
    deadline = time.time() + timeout_s
    last_status = "unknown"
    while time.time() < deadline:
        res = _run(
            ["docker", "inspect", "-f", "{{.State.Health.Status}}", container_name],
            check=False,
        )
        if res.returncode == 0:
            last_status = res.stdout.strip()
            if last_status == "healthy":
                return
        time.sleep(2)
    logs = _run(["docker", "logs", "--tail", "80", container_name], check=False)
    raise AssertionError(
        f"Container {container_name} did not become healthy within {timeout_s}s (status={last_status}).\nLogs:\n{logs.stdout}\n{logs.stderr}"
    )


def test_production_compose_rendered_invariants():
    env = {
        "EDGE_TLS_MODE": "external_ingress",
    }
    proc = _run(
        [
            "docker",
            "compose",
            "-f",
            "docker-compose.yml",
            "-f",
            "docker-compose.prod.yml",
            "--env-file",
            ".env.production.example",
            "--profile",
            "core",
            "--profile",
            "backup",
            "--profile",
            "monitoring",
            "config",
        ],
        env=env,
    )
    rendered = yaml.safe_load(proc.stdout)
    services = rendered["services"]

    backend_env = services["backend"]["environment"]
    celery_env = services["celery_worker"]["environment"]
    minio_env = services["minio"]["environment"]
    minio_init_env = services["minio_init"]["environment"]

    # Backend runtime invariants: complete prod config, zero migration/MinIO-root secrets
    assert backend_env["APP_ENV"] == "production"
    assert backend_env["TASKFLOW_RUNTIME_ROLE"] == "api"
    assert backend_env["DEBUG"] == "false"
    assert backend_env["COOKIE_SECURE"] == "true"
    assert "JWT_SECRET_KEY" in backend_env
    assert "MIGRATION_DATABASE_URL" not in backend_env
    assert "MINIO_ROOT_USER" not in backend_env
    assert "MINIO_ROOT_PASSWORD" not in backend_env
    assert "taskflow_superadmin_dev_password" not in backend_env["SUPERADMIN_DATABASE_URL"]
    assert backend_env["REDIS_URL"].startswith("redis://:")

    # Celery worker least-privilege invariants: prod worker mode, no JWT signing secret, no migration URL
    assert celery_env["APP_ENV"] == "production"
    assert celery_env["TASKFLOW_RUNTIME_ROLE"] == "worker"
    assert "DATABASE_URL" in celery_env
    assert "SUPERADMIN_DATABASE_URL" in celery_env
    assert "STORAGE_ACCESS_KEY" in celery_env
    assert "STORAGE_SECRET_KEY" in celery_env
    assert "JWT_SECRET_KEY" not in celery_env
    assert "MIGRATION_DATABASE_URL" not in celery_env
    assert "MINIO_ROOT_USER" not in celery_env

    # MinIO root/app credential separation
    assert minio_env["MINIO_ROOT_USER"] != backend_env["STORAGE_ACCESS_KEY"]
    assert minio_init_env["MINIO_ROOT_USER"] == minio_env["MINIO_ROOT_USER"]
    assert minio_init_env["MINIO_APP_USER"] == backend_env["STORAGE_ACCESS_KEY"]

    # Healthchecks and service dependency readiness
    assert "/health/ready" in " ".join(services["backend"]["healthcheck"]["test"])
    assert "app.workers.healthcheck" in " ".join(services["celery_worker"]["healthcheck"]["test"])
    assert services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"
    assert services["backend"]["depends_on"]["minio_init"]["condition"] == "service_completed_successfully"
    assert services["celery_worker"]["depends_on"]["minio_init"]["condition"] == "service_completed_successfully"

    # Network & port isolation: only frontend publishes 80/443 on all interfaces
    for internal_svc in ("postgres", "redis", "minio", "backend", "celery_worker"):
        assert not services[internal_svc].get("ports")
    assert rendered["networks"]["taskflow_data"]["internal"] is True

    # Monitoring profile requires non-dev Grafana password and binds localhost only
    grafana_svc = services["grafana"]
    assert grafana_svc["environment"]["GF_SECURITY_ADMIN_PASSWORD"] != "admin_dev_password"
    assert grafana_svc["ports"][0]["host_ip"] == "127.0.0.1"

    # Compose fails closed if monitoring profile is enabled without GRAFANA_ADMIN_PASSWORD
    env_no_grafana = {
        line.split("=", 1)[0]: line.split("=", 1)[1]
        for line in (REPO_ROOT / ".env.production.example").read_text(encoding="utf-8").splitlines()
        if line and not line.lstrip().startswith("#") and "=" in line and not line.startswith("GRAFANA_ADMIN_PASSWORD=")
    }
    env_no_grafana["EDGE_TLS_MODE"] = "external_ingress"
    # Run with explicit --env-file NUL and clean env minus GRAFANA_ADMIN_PASSWORD
    clean_env = {k: v for k, v in os.environ.items() if k != "GRAFANA_ADMIN_PASSWORD"}
    clean_env.update(env_no_grafana)
    missing_grafana = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            "docker-compose.yml",
            "-f",
            "docker-compose.prod.yml",
            "--env-file",
            os.devnull,
            "--profile",
            "monitoring",
            "config",
            "--quiet",
        ],
        cwd=str(REPO_ROOT),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_grafana.returncode != 0
    assert "GRAFANA_ADMIN_PASSWORD" in (missing_grafana.stdout + missing_grafana.stderr)

    # Rendered production Grafana entrypoint wrapper rejects dev/placeholder passwords cleanly
    grafana_entry = grafana_svc["entrypoint"][2].replace("$$", "$")
    for bad_pw in ("admin_dev_password", "REPLACE_WITH_STRONG_GRAFANA_ADMIN_PASSWORD"):
        sh_check = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--entrypoint",
                "/bin/sh",
                "-e",
                f"GF_SECURITY_ADMIN_PASSWORD={bad_pw}",
                "grafana/grafana:11.3.0",
                "-c",
                grafana_entry,
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert sh_check.returncode != 0
        assert "GF_SECURITY_ADMIN_PASSWORD" in sh_check.stderr


def test_disposable_postgres_redis_minio_backend_and_celery_production_bootstrap():
    suffix = uuid.uuid4().hex[:8]
    net = f"taskflow-p0d-net-{suffix}"
    pg_img = f"taskflow-postgres-p0d-{suffix}:test"
    app_img = f"taskflow-backend-p0d-{suffix}:test"
    v_pg = f"taskflow-p0d-pg-{suffix}"
    v_minio = f"taskflow-p0d-minio-{suffix}"

    c_pg = f"tf-p0d-pg-{suffix}"
    c_pg_bad = f"tf-p0d-pg-bad-{suffix}"
    c_redis = f"tf-p0d-redis-{suffix}"
    c_minio = f"tf-p0d-minio-{suffix}"
    c_api = f"tf-p0d-api-{suffix}"
    c_worker = f"tf-p0d-worker-{suffix}"

    mig_pw = f"TestMigPw_{suffix}_X9!"
    app_pw = f"TestAppPw_{suffix}_A1!"
    app_pw_rotated = f"TestAppPwRot_{suffix}_B2!"
    sa_pw = f"TestSaPw_{suffix}_S3!"
    sa_pw_rotated = f"TestSaPwRot_{suffix}_S4!"
    redis_pw = f"TestRedisPw_{suffix}_R5!"
    minio_root_user = f"minio_root_{suffix}"
    minio_root_pw = f"MinioRootPw_{suffix}_M6!"
    minio_app_user = f"minio_app_{suffix}"
    minio_app_pw = f"MinioAppPw_{suffix}_K7!"
    minio_bak_user = f"minio_bak_{suffix}"
    minio_bak_pw = f"MinioBakPw_{suffix}_L8!"
    jwt_kid = f"key-{suffix}"
    jwt_secret = f"JwtSecret_{suffix}_9A#kP2$mV7!xQ4@nR8^tL5&wZ1"
    bucket = f"tf-attach-{suffix}"

    containers = [c_worker, c_api, c_minio, c_redis, c_pg, c_pg_bad]
    try:
        # Build fresh Postgres and Backend images containing the updated bootstrap & healthcheck code
        _run(["docker", "build", "-t", pg_img, "-f", "infra/postgres/Dockerfile", "infra/postgres"])
        _run(["docker", "build", "-t", app_img, "-f", "backend/Dockerfile", "backend"])
        _run(["docker", "network", "create", net])
        _run(["docker", "volume", "create", v_pg])
        _run(["docker", "volume", "create", v_minio])

        # 1. Negative fresh PG init test: POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true rejects dev password
        bad_pg_run = _run(
            [
                "docker",
                "run",
                "--rm",
                "--name",
                c_pg_bad,
                "-e",
                f"POSTGRES_USER=taskflow_migrator",
                "-e",
                f"POSTGRES_PASSWORD={mig_pw}",
                "-e",
                "POSTGRES_DB=taskflow",
                "-e",
                "POSTGRES_APP_PASSWORD=taskflow_app_dev_password",
                "-e",
                f"POSTGRES_SUPERADMIN_PASSWORD={sa_pw}",
                "-e",
                "POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true",
                pg_img,
            ],
            check=False,
        )
        assert bad_pg_run.returncode != 0
        assert app_pw not in (bad_pg_run.stdout + bad_pg_run.stderr)

        # 2. Fresh PostgreSQL initialization with parameterized passwords
        _run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_pg,
                "--network",
                net,
                "--network-alias",
                "postgres",
                "-v",
                f"{v_pg}:/var/lib/postgresql/data",
                "-e",
                "POSTGRES_USER=taskflow_migrator",
                "-e",
                f"POSTGRES_PASSWORD={mig_pw}",
                "-e",
                "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256",
                "-e",
                "POSTGRES_DB=taskflow",
                "-e",
                "POSTGRES_APP_USER=taskflow_app",
                "-e",
                f"POSTGRES_APP_PASSWORD={app_pw}",
                "-e",
                "POSTGRES_SUPERADMIN_USER=taskflow_superadmin",
                "-e",
                f"POSTGRES_SUPERADMIN_PASSWORD={sa_pw}",
                "-e",
                "POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true",
                "-e",
                "APP_ENV=production",
                "--health-cmd",
                "pg_isready -U taskflow_migrator -d taskflow",
                "--health-interval=3s",
                "--health-timeout=3s",
                "--health-retries=15",
                pg_img,
                "postgres",
            ]
        )
        _wait_container_healthy(c_pg)

        # Verify parameterized roles login, dev passwords rejected, and NOBYPASSRLS preserved
        role_check = _run(
            [
                "docker",
                "exec",
                "-e",
                f"PGPASSWORD={mig_pw}",
                c_pg,
                "psql",
                "-U",
                "taskflow_migrator",
                "-d",
                "taskflow",
                "-Atc",
                "SELECT rolname || ':' || rolsuper::text || ':' || rolbypassrls::text FROM pg_roles WHERE rolname IN ('taskflow_app','taskflow_superadmin') ORDER BY rolname;",
            ]
        )
        assert role_check.stdout.strip().splitlines() == [
            "taskflow_app:false:false",
            "taskflow_superadmin:false:false",
        ]

        # Login with parameterized passwords works via TCP, dev password fails
        ok_app = _run(
            [
                "docker",
                "exec",
                "-e",
                f"PGPASSWORD={app_pw}",
                c_pg,
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                "taskflow_app",
                "-d",
                "taskflow",
                "-Atc",
                "SELECT 1;",
            ]
        )
        assert ok_app.stdout.strip() == "1"

        bad_dev_login = _run(
            [
                "docker",
                "exec",
                "-e",
                "PGPASSWORD=taskflow_app_dev_password",
                c_pg,
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                "taskflow_app",
                "-d",
                "taskflow",
                "-c",
                "SELECT 1;",
            ],
            check=False,
        )
        assert bad_dev_login.returncode != 0

        # Non-reconcile run preserves existing password without silent rotation
        _run(
            [
                "docker",
                "exec",
                "-e",
                "POSTGRES_USER=taskflow_migrator",
                "-e",
                "POSTGRES_DB=taskflow",
                "-e",
                f"POSTGRES_APP_PASSWORD={app_pw_rotated}",
                "-e",
                f"POSTGRES_SUPERADMIN_PASSWORD={sa_pw_rotated}",
                "-e",
                "POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true",
                c_pg,
                "/usr/local/bin/ensure-runtime-roles.sh",
            ]
        )
        still_old_app = _run(
            [
                "docker",
                "exec",
                "-e",
                f"PGPASSWORD={app_pw}",
                c_pg,
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                "taskflow_app",
                "-d",
                "taskflow",
                "-Atc",
                "SELECT 1;",
            ]
        )
        assert still_old_app.stdout.strip() == "1"

        # 3. Run Alembic migrations + JWT keyring sync via ephemeral one-off container (NO migration URL kept on runtime containers)
        mig_url = f"postgresql+asyncpg://taskflow_migrator:{mig_pw}@postgres:5432/taskflow"
        app_url = f"postgresql+asyncpg://taskflow_app:{app_pw}@postgres:5432/taskflow"
        sa_url = f"postgresql+asyncpg://taskflow_superadmin:{sa_pw}@postgres:5432/taskflow"

        _run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                net,
                "-e",
                "APP_ENV=production",
                "-e",
                "DEBUG=false",
                "-e",
                "COOKIE_SECURE=true",
                "-e",
                "APP_BASE_URL=https://taskflow.internal.company.com",
                "-e",
                "CORS_ORIGINS=https://taskflow.internal.company.com",
                "-e",
                "EDGE_TLS_MODE=external_ingress",
                "-e",
                "PROXY_HEADERS_ENABLED=true",
                "-e",
                "TRUSTED_PROXY_IPS=172.28.10.0/24",
                "-e",
                f"DATABASE_URL={app_url}",
                "-e",
                f"SUPERADMIN_DATABASE_URL={sa_url}",
                "-e",
                f"MIGRATION_DATABASE_URL={mig_url}",
                "-e",
                f"POSTGRES_APP_PASSWORD={app_pw}",
                "-e",
                f"POSTGRES_SUPERADMIN_PASSWORD={sa_pw}",
                "-e",
                f"REDIS_URL=redis://:{redis_pw}@redis:6379/0",
                "-e",
                f"CELERY_BROKER_URL=redis://:{redis_pw}@redis:6379/1",
                "-e",
                f"CELERY_RESULT_BACKEND=redis://:{redis_pw}@redis:6379/2",
                "-e",
                f"STORAGE_ACCESS_KEY={minio_app_user}",
                "-e",
                f"STORAGE_SECRET_KEY={minio_app_pw}",
                "-e",
                f"STORAGE_BUCKET={bucket}",
                "-e",
                f"JWT_KEY_ID={jwt_kid}",
                "-e",
                f"JWT_SECRET_KEY={jwt_secret}",
                app_img,
                "sh",
                "-c",
                "alembic upgrade head && python -m app.modules.auth.jwt_keyring sync",
            ]
        )

        # Verify explicit existing-volume role reconciliation updates passwords and emits zero secrets
        rec_out = _run(
            [
                "docker",
                "exec",
                "-e",
                "POSTGRES_USER=taskflow_migrator",
                "-e",
                "POSTGRES_DB=taskflow",
                "-e",
                f"POSTGRES_APP_PASSWORD={app_pw_rotated}",
                "-e",
                f"POSTGRES_SUPERADMIN_PASSWORD={sa_pw_rotated}",
                "-e",
                "POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true",
                c_pg,
                "/usr/local/bin/ensure-runtime-roles.sh",
                "--reconcile-passwords",
            ]
        )
        assert app_pw_rotated not in rec_out.stdout
        assert sa_pw_rotated not in rec_out.stdout
        ok_rot_app = _run(
            [
                "docker",
                "exec",
                "-e",
                f"PGPASSWORD={app_pw_rotated}",
                c_pg,
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                "taskflow_app",
                "-d",
                "taskflow",
                "-Atc",
                "SELECT 1;",
            ]
        )
        assert ok_rot_app.stdout.strip() == "1"

        # 4. Boot Redis with production requirepass + non-leaking healthcheck
        _run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_redis,
                "--network",
                net,
                "--network-alias",
                "redis",
                "-e",
                f"REDIS_PASSWORD={redis_pw}",
                "--health-cmd",
                "if [ -n \"$REDIS_PASSWORD\" ]; then REDISCLI_AUTH=\"$REDIS_PASSWORD\" redis-cli --no-auth-warning ping; else redis-cli ping; fi | grep -q PONG",
                "--health-interval=3s",
                "--health-timeout=3s",
                "--health-retries=10",
                "redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe",
                "/bin/sh",
                "-c",
                "umask 077; esc_pw=\"$(printf '%s' \"$REDIS_PASSWORD\" | sed 's/\\\\/\\\\\\\\/g; s/\"/\\\\\"/g')\"; printf 'requirepass \"%s\"\\n' \"$esc_pw\" > /tmp/redis-auth.conf; exec redis-server /tmp/redis-auth.conf --maxmemory 96mb --maxmemory-policy allkeys-lru",
            ]
        )
        _wait_container_healthy(c_redis)

        unauth_redis = _run(["docker", "exec", c_redis, "redis-cli", "ping"], check=False)
        assert unauth_redis.returncode != 0 or "NOAUTH" in (unauth_redis.stdout + unauth_redis.stderr)
        wrong_redis = _run(
            ["docker", "exec", "-e", "REDISCLI_AUTH=wrong_pw", c_redis, "redis-cli", "--no-auth-warning", "ping"],
            check=False,
        )
        assert "WRONGPASS" in (wrong_redis.stdout + wrong_redis.stderr) or wrong_redis.returncode != 0

        # 5. Boot MinIO + run init-buckets-and-users.sh with separated root and scoped app credentials
        _run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_minio,
                "--network",
                net,
                "--network-alias",
                "minio",
                "-p",
                "127.0.0.1::9000",
                "-v",
                f"{v_minio}:/data",
                "-e",
                f"MINIO_ROOT_USER={minio_root_user}",
                "-e",
                f"MINIO_ROOT_PASSWORD={minio_root_pw}",
                "--health-cmd",
                "curl -sf http://localhost:9000/minio/health/live || exit 1",
                "--health-interval=3s",
                "--health-timeout=3s",
                "--health-retries=15",
                "pgsty/minio@sha256:b6bfe7239bfc83fb90d31612d9704d86039dd714f7904b3f1ad68f211e602372",
                "server",
                "/data",
            ]
        )
        _wait_container_healthy(c_minio)

        minio_script_host = str(REPO_ROOT / "infra" / "minio" / "init-buckets-and-users.sh")
        # Negative check: root == app must fail closed
        bad_minio_init = _run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                net,
                "-v",
                f"{minio_script_host}:/opt/taskflow/init-buckets-and-users.sh:ro",
                "-e",
                "APP_ENV=production",
                "-e",
                "MINIO_INIT_ENDPOINT=http://minio:9000",
                "-e",
                f"MINIO_ROOT_USER={minio_root_user}",
                "-e",
                f"MINIO_ROOT_PASSWORD={minio_root_pw}",
                "-e",
                f"MINIO_APP_USER={minio_root_user}",
                "-e",
                f"MINIO_APP_PASSWORD={minio_app_pw}",
                "-e",
                f"EXPECTED_STORAGE_ACCESS_KEY={minio_root_user}",
                "-e",
                f"MINIO_BACKUP_USER={minio_bak_user}",
                "-e",
                f"MINIO_BACKUP_PASSWORD={minio_bak_pw}",
                "-e",
                f"STORAGE_BUCKET={bucket}",
                "--entrypoint",
                "/bin/sh",
                "pgsty/mc@sha256:a06865b0188e26e91e710f38ade6025c71de209a90035607822f1518f949e6b9",
                "-c",
                "tr -d '\\r' < /opt/taskflow/init-buckets-and-users.sh > /tmp/init-minio.sh && sh /tmp/init-minio.sh",
            ],
            check=False,
        )
        assert bad_minio_init.returncode != 0

        # Valid MinIO init
        _run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                net,
                "-v",
                f"{minio_script_host}:/opt/taskflow/init-buckets-and-users.sh:ro",
                "-e",
                "APP_ENV=production",
                "-e",
                "MINIO_INIT_ENDPOINT=http://minio:9000",
                "-e",
                f"MINIO_ROOT_USER={minio_root_user}",
                "-e",
                f"MINIO_ROOT_PASSWORD={minio_root_pw}",
                "-e",
                f"MINIO_APP_USER={minio_app_user}",
                "-e",
                f"MINIO_APP_PASSWORD={minio_app_pw}",
                "-e",
                f"EXPECTED_STORAGE_ACCESS_KEY={minio_app_user}",
                "-e",
                f"MINIO_BACKUP_USER={minio_bak_user}",
                "-e",
                f"MINIO_BACKUP_PASSWORD={minio_bak_pw}",
                "-e",
                f"STORAGE_BUCKET={bucket}",
                "--entrypoint",
                "/bin/sh",
                "pgsty/mc@sha256:a06865b0188e26e91e710f38ade6025c71de209a90035607822f1518f949e6b9",
                "-c",
                "tr -d '\\r' < /opt/taskflow/init-buckets-and-users.sh > /tmp/init-minio.sh && sh /tmp/init-minio.sh",
            ]
        )

        # Verify scoped MinIO app account permissions via host-mapped port
        minio_port = _run(["docker", "port", c_minio, "9000/tcp"]).stdout.strip().splitlines()[0].rsplit(":", 1)[-1]
        app_s3 = boto3.client(
            "s3",
            endpoint_url=f"http://127.0.0.1:{minio_port}",
            aws_access_key_id=minio_app_user,
            aws_secret_access_key=minio_app_pw,
            region_name="us-east-1",
            use_ssl=False,
            config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        obj_key = f"attachments/{suffix}.txt"
        put_resp = app_s3.put_object(Bucket=bucket, Key=obj_key, Body=b"hello-taskflow", ContentType="text/plain")
        version_id = put_resp.get("VersionId")
        assert version_id
        assert app_s3.get_object(Bucket=bucket, Key=obj_key)["Body"].read() == b"hello-taskflow"
        app_s3.delete_object(Bucket=bucket, Key=obj_key)
        with pytest.raises(ClientError):
            app_s3.delete_object(Bucket=bucket, Key=obj_key, VersionId=version_id)
        with pytest.raises(ClientError):
            app_s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Suspended"})

        # 6. Boot disposable production backend WITHOUT MIGRATION_DATABASE_URL & WITHOUT MINIO_ROOT_*
        rot_app_url = f"postgresql+asyncpg://taskflow_app:{app_pw_rotated}@postgres:5432/taskflow"
        rot_sa_url = f"postgresql+asyncpg://taskflow_superadmin:{sa_pw_rotated}@postgres:5432/taskflow"
        _run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_api,
                "--network",
                net,
                "--network-alias",
                "backend",
                "-p",
                "127.0.0.1::8000",
                "-e",
                "TASKFLOW_RUNTIME_ROLE=api",
                "-e",
                "APP_ENV=production",
                "-e",
                "DEBUG=false",
                "-e",
                "COOKIE_SECURE=true",
                "-e",
                "APP_BASE_URL=https://taskflow.internal.company.com",
                "-e",
                "CORS_ORIGINS=https://taskflow.internal.company.com",
                "-e",
                "EDGE_TLS_MODE=external_ingress",
                "-e",
                "PROXY_HEADERS_ENABLED=true",
                "-e",
                "TRUSTED_PROXY_IPS=172.16.0.0/12",
                "-e",
                f"DATABASE_URL={rot_app_url}",
                "-e",
                f"SUPERADMIN_DATABASE_URL={rot_sa_url}",
                "-e",
                f"REDIS_URL=redis://:{redis_pw}@redis:6379/0",
                "-e",
                f"CELERY_BROKER_URL=redis://:{redis_pw}@redis:6379/1",
                "-e",
                f"CELERY_RESULT_BACKEND=redis://:{redis_pw}@redis:6379/2",
                "-e",
                "STORAGE_BACKEND=s3",
                "-e",
                "STORAGE_ENDPOINT_URL=http://minio:9000",
                "-e",
                f"STORAGE_ACCESS_KEY={minio_app_user}",
                "-e",
                f"STORAGE_SECRET_KEY={minio_app_pw}",
                "-e",
                f"STORAGE_BUCKET={bucket}",
                "-e",
                "STORAGE_SECURE=false",
                "-e",
                f"JWT_KEY_ID={jwt_kid}",
                "-e",
                f"JWT_SECRET_KEY={jwt_secret}",
                "--health-cmd",
                "curl -fsS http://127.0.0.1:8000/health/ready",
                "--health-interval=5s",
                "--health-timeout=5s",
                "--health-retries=12",
                "--health-start-period=5s",
                app_img,
            ]
        )
        _wait_container_healthy(c_api)

        api_port = _run(["docker", "port", c_api, "8000/tcp"]).stdout.strip().splitlines()[0].rsplit(":", 1)[-1]
        with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/health/ready", timeout=5) as resp:
            assert resp.status == 200
            ready_json = json.loads(resp.read().decode("utf-8"))
        assert ready_json["checks"] == {
            "database": "ok",
            "jwt_sync": "ok",
            "redis": "ok",
            "storage": "ok",
        }
        api_env_check = _run(
            [
                "docker",
                "exec",
                c_api,
                "python",
                "-c",
                (
                    "import os; "
                    "assert 'MIGRATION_DATABASE_URL' not in os.environ and 'MINIO_ROOT_USER' not in os.environ and 'MINIO_ROOT_PASSWORD' not in os.environ; "
                    "from app.integrations.storage import get_storage_backend; "
                    "st = get_storage_backend(); "
                    "assert st.check_health() is True; "
                    "st.put_object('smoke/p0d.txt', b'smoke-bytes', 'text/plain'); "
                    "assert st.get_object_bytes('smoke/p0d.txt') == b'smoke-bytes'; "
                    "st.delete_object('smoke/p0d.txt')"
                ),
            ]
        )
        assert api_env_check.returncode == 0
        # Negative worker healthcheck check: running healthcheck inside API container (no worker daemon) must fail closed
        neg_hc = _run(["docker", "exec", c_api, "python", "-m", "app.workers.healthcheck"], check=False)
        assert neg_hc.returncode != 0
        # Unreachable broker must fail closed quickly (no multi-retry hang) well under Compose's 10s timeout
        t0 = time.monotonic()
        dead_broker_hc = _run(
            [
                "docker",
                "exec",
                "-e",
                "CELERY_BROKER_URL=redis://127.0.0.1:59999/1",
                c_api,
                "python",
                "-m",
                "app.workers.healthcheck",
            ],
            check=False,
        )
        dead_elapsed = time.monotonic() - t0
        assert dead_broker_hc.returncode != 0
        assert dead_elapsed < 5.0

        # 7. Boot disposable Celery worker WITHOUT JWT_SECRET_KEY & WITHOUT MIGRATION_DATABASE_URL
        _run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_worker,
                "--network",
                net,
                "-e",
                "TASKFLOW_RUNTIME_ROLE=worker",
                "-e",
                "APP_ENV=production",
                "-e",
                "DEBUG=false",
                "-e",
                "APP_BASE_URL=https://taskflow.internal.company.com",
                "-e",
                f"DATABASE_URL={rot_app_url}",
                "-e",
                f"SUPERADMIN_DATABASE_URL={rot_sa_url}",
                "-e",
                f"REDIS_URL=redis://:{redis_pw}@redis:6379/0",
                "-e",
                f"CELERY_BROKER_URL=redis://:{redis_pw}@redis:6379/1",
                "-e",
                f"CELERY_RESULT_BACKEND=redis://:{redis_pw}@redis:6379/2",
                "-e",
                "STORAGE_BACKEND=s3",
                "-e",
                "STORAGE_ENDPOINT_URL=http://minio:9000",
                "-e",
                f"STORAGE_ACCESS_KEY={minio_app_user}",
                "-e",
                f"STORAGE_SECRET_KEY={minio_app_pw}",
                "-e",
                f"STORAGE_BUCKET={bucket}",
                "-e",
                "STORAGE_SECURE=false",
                "--health-cmd",
                "python -m app.workers.healthcheck",
                "--health-interval=5s",
                "--health-timeout=8s",
                "--health-retries=12",
                "--health-start-period=5s",
                app_img,
                "celery",
                "-A",
                "app.workers.celery_app",
                "worker",
                "--beat",
                "--schedule",
                "/tmp/celerybeat-schedule",
                "--loglevel=info",
                "--concurrency=1",
                "-Q",
                "celery,notifications,email,file_cleanup",
            ]
        )
        _wait_container_healthy(c_worker, timeout_s=90)
        worker_env_check = _run(
            [
                "docker",
                "exec",
                c_worker,
                "python",
                "-c",
                "import os; assert 'JWT_SECRET_KEY' not in os.environ and 'MIGRATION_DATABASE_URL' not in os.environ and 'MINIO_ROOT_USER' not in os.environ",
            ]
        )
        assert worker_env_check.returncode == 0
    finally:
        for cname in containers:
            _run(["docker", "rm", "-f", cname], check=False)
        _run(["docker", "network", "rm", net], check=False)
        _run(["docker", "volume", "rm", v_pg, v_minio], check=False)
        _run(["docker", "rmi", pg_img, app_img], check=False)
