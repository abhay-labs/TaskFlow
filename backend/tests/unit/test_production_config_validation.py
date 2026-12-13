from datetime import datetime, timedelta, timezone
import json
import pytest
from app.core.config import DEV_JWT_SECRET_DEFAULT, Settings


def _valid_prod_kwargs(**overrides) -> dict:
    base = {
        "_env_file": None,
        "APP_ENV": "production",
        "DEBUG": False,
        "COOKIE_SECURE": True,
        "APP_BASE_URL": "https://taskflow.internal.company.com",
        "CORS_ORIGINS": "https://taskflow.internal.company.com",
        "DATABASE_URL": "postgresql+asyncpg://taskflow_app:Str0ngProdAppPw_8472!@postgres:5432/taskflow",
        "SUPERADMIN_DATABASE_URL": "postgresql+asyncpg://taskflow_superadmin:Str0ngProdSaPw_9153!@postgres:5432/taskflow",
        "STORAGE_BACKEND": "s3",
        "STORAGE_ACCESS_KEY": "PROD_ACCESS_KEY_918273",
        "STORAGE_SECRET_KEY": "Pr0dS3cretKey!849201746281",
        "STORAGE_SECURE": True,
        "REDIS_URL": "redis://:ProdRedisAuth_7182!@redis:6379/0",
        "CELERY_BROKER_URL": "redis://:ProdRedisAuth_7182!@redis:6379/1",
        "CELERY_RESULT_BACKEND": "redis://:ProdRedisAuth_7182!@redis:6379/2",
        "JWT_KEY_ID": "key-2026-12",
        "JWT_SECRET_KEY": "A9#kP2$mV7!xQ4@nR8^tL5&wZ1*yC6%bD3+hF0=jN",
        "JWT_PREVIOUS_KEYS_JSON": "[]",
        "JWT_ALGORITHM": "HS256",
        "JWT_ISSUER": "taskflow.api",
        "JWT_AUDIENCE": "taskflow.clients",
    }
    base.update(overrides)
    return base


def test_production_accepts_hardened_configuration():
    future_exp = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    prev = [
        {
            "kid": "key-2026-11",
            "secret": "B8@qM4#zW9!pT6$vN3^kR7&xJ2*cL5%dF1+gH0=mY",
            "expires_at": future_exp,
        }
    ]
    cfg = Settings(**_valid_prod_kwargs(JWT_PREVIOUS_KEYS_JSON=json.dumps(prev)))
    assert cfg.APP_ENV == "production"
    assert cfg.JWT_KEY_ID == "key-2026-12"
    assert len(cfg.parsed_previous_jwt_keys()) == 1


@pytest.mark.parametrize(
    "bad_jwt",
    [
        "",
        "short-secret",
        DEV_JWT_SECRET_DEFAULT,
        "REPLACE_WITH_64_BYTE_RANDOM_SECRET_12345",
        "changeme-super-long-placeholder-secret-1234",
        "x" * 64,
    ],
)
def test_production_rejects_default_weak_or_placeholder_jwt_secret_without_leaking(bad_jwt: str):
    with pytest.raises(ValueError) as exc_info:
        Settings(**_valid_prod_kwargs(JWT_SECRET_KEY=bad_jwt))
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    if len(bad_jwt) >= 12:
        assert bad_jwt not in msg


@pytest.mark.parametrize(
    "field_name,bad_url",
    [
        ("DATABASE_URL", "postgresql+asyncpg://taskflow_app:taskflow_app_dev_password@postgres:5432/taskflow"),
        ("DATABASE_URL", "postgresql+asyncpg://taskflow_app:REPLACE_WITH_STRONG_SECRET@postgres:5432/taskflow"),
        ("DATABASE_URL", "sqlite+aiosqlite:///./prod.db"),
        ("SUPERADMIN_DATABASE_URL", None),
        (
            "SUPERADMIN_DATABASE_URL",
            "postgresql+asyncpg://taskflow_superadmin:taskflow_superadmin_dev_password@postgres:5432/taskflow",
        ),
        (
            "MIGRATION_DATABASE_URL",
            "postgresql+asyncpg://taskflow_migrator:taskflow_dev_password@postgres:5432/taskflow",
        ),
    ],
)
def test_production_rejects_default_db_credentials(field_name: str, bad_url):
    with pytest.raises(ValueError) as exc_info:
        Settings(**_valid_prod_kwargs(**{field_name: bad_url}))
    assert field_name in str(exc_info.value)


@pytest.mark.parametrize(
    "field_name,bad_val",
    [
        ("STORAGE_ACCESS_KEY", "taskflow_minio"),
        ("STORAGE_ACCESS_KEY", "REPLACE_WITH_S3_ACCESS_KEY"),
        ("STORAGE_SECRET_KEY", "taskflow_minio_secret"),
        ("STORAGE_SECRET_KEY", "REPLACE_WITH_S3_SECRET_KEY"),
    ],
)
def test_production_rejects_default_minio_credentials_without_leaking(field_name: str, bad_val: str):
    with pytest.raises(ValueError) as exc_info:
        Settings(**_valid_prod_kwargs(**{field_name: bad_val}))
    msg = str(exc_info.value)
    assert field_name in msg
    assert bad_val not in msg


def test_production_rejects_debug_insecure_cookie_and_bad_issuer_audience_or_cors():
    with pytest.raises(ValueError, match="DEBUG"):
        Settings(**_valid_prod_kwargs(DEBUG=True))

    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(**_valid_prod_kwargs(COOKIE_SECURE=False))

    with pytest.raises(ValueError, match="JWT_ISSUER"):
        Settings(**_valid_prod_kwargs(JWT_ISSUER=""))

    with pytest.raises(ValueError, match="JWT_ISSUER"):
        Settings(**_valid_prod_kwargs(JWT_ISSUER="REPLACE_WITH_ISSUER"))

    with pytest.raises(ValueError, match="JWT_AUDIENCE"):
        Settings(**_valid_prod_kwargs(JWT_AUDIENCE=" "))

    with pytest.raises(ValueError, match="JWT_ALGORITHM"):
        Settings(**_valid_prod_kwargs(JWT_ALGORITHM="none"))

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(**_valid_prod_kwargs(CORS_ORIGINS="*"))


def test_production_requires_explicit_expiry_for_rotation_overlap_keys():
    prev_no_exp = [
        {
            "kid": "key-2026-11",
            "secret": "B8@qM4#zW9!pT6$vN3^kR7&xJ2*cL5%dF1+gH0=mY",
        }
    ]
    with pytest.raises(ValueError, match="expires_at"):
        Settings(**_valid_prod_kwargs(JWT_PREVIOUS_KEYS_JSON=json.dumps(prev_no_exp)))


def test_development_and_test_configs_continue_working():
    dev = Settings(APP_ENV="development")
    tst = Settings(APP_ENV="test")
    assert dev.JWT_KEY_ID == "primary"
    assert dev.JWT_ISSUER == "taskflow.api"
    assert tst.APP_ENV == "test"


def test_worker_production_role_enforces_least_privilege_without_api_jwt_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("JWT_KEY_ID", raising=False)
    monkeypatch.delenv("JWT_PREVIOUS_KEYS_JSON", raising=False)
    worker_cfg = Settings(
        _env_file=None,
        APP_ENV="production",
        TASKFLOW_RUNTIME_ROLE="worker",
        DEBUG=False,
        APP_BASE_URL="https://taskflow.internal.company.com",
        DATABASE_URL="postgresql+asyncpg://taskflow_app:Str0ngProdAppPw_8472!@postgres:5432/taskflow",
        SUPERADMIN_DATABASE_URL="postgresql+asyncpg://taskflow_superadmin:Str0ngProdSaPw_9153!@postgres:5432/taskflow",
        STORAGE_BACKEND="s3",
        STORAGE_ACCESS_KEY="taskflow_minio_app",
        STORAGE_SECRET_KEY="Pr0dS3cretKey!849201746281",
        STORAGE_BUCKET="taskflow-prod-attachments",
        STORAGE_SECURE=False,
        REDIS_URL="redis://:ProdRedisAuth_7182!@redis:6379/0",
        CELERY_BROKER_URL="redis://:ProdRedisAuth_7182!@redis:6379/1",
        CELERY_RESULT_BACKEND="redis://:ProdRedisAuth_7182!@redis:6379/2",
    )
    assert worker_cfg.TASKFLOW_RUNTIME_ROLE == "worker"
    assert worker_cfg.JWT_SECRET_KEY == DEV_JWT_SECRET_DEFAULT

    with pytest.raises(ValueError, match="REDIS_URL"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            TASKFLOW_RUNTIME_ROLE="worker",
            DEBUG=False,
            APP_BASE_URL="https://taskflow.internal.company.com",
            DATABASE_URL="postgresql+asyncpg://taskflow_app:Str0ngProdAppPw_8472!@postgres:5432/taskflow",
            SUPERADMIN_DATABASE_URL="postgresql+asyncpg://taskflow_superadmin:Str0ngProdSaPw_9153!@postgres:5432/taskflow",
            STORAGE_BACKEND="s3",
            STORAGE_ACCESS_KEY="taskflow_minio_app",
            STORAGE_SECRET_KEY="Pr0dS3cretKey!849201746281",
            STORAGE_BUCKET="taskflow-prod-attachments",
            REDIS_URL="redis://redis:6379/0",
            CELERY_BROKER_URL="redis://:ProdRedisAuth_7182!@redis:6379/1",
            CELERY_RESULT_BACKEND="redis://:ProdRedisAuth_7182!@redis:6379/2",
        )

    with pytest.raises(ValueError, match="STORAGE_ACCESS_KEY"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            TASKFLOW_RUNTIME_ROLE="worker",
            DEBUG=False,
            APP_BASE_URL="https://taskflow.internal.company.com",
            DATABASE_URL="postgresql+asyncpg://taskflow_app:Str0ngProdAppPw_8472!@postgres:5432/taskflow",
            SUPERADMIN_DATABASE_URL="postgresql+asyncpg://taskflow_superadmin:Str0ngProdSaPw_9153!@postgres:5432/taskflow",
            STORAGE_BACKEND="s3",
            STORAGE_ACCESS_KEY="taskflow_minio_root",
            STORAGE_SECRET_KEY="Pr0dS3cretKey!849201746281",
            STORAGE_BUCKET="taskflow-prod-attachments",
            REDIS_URL="redis://:ProdRedisAuth_7182!@redis:6379/0",
            CELERY_BROKER_URL="redis://:ProdRedisAuth_7182!@redis:6379/1",
            CELERY_RESULT_BACKEND="redis://:ProdRedisAuth_7182!@redis:6379/2",
        )

    with pytest.raises(ValueError, match="STORAGE_SECRET_KEY"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            TASKFLOW_RUNTIME_ROLE="worker",
            DEBUG=False,
            APP_BASE_URL="https://taskflow.internal.company.com",
            DATABASE_URL="postgresql+asyncpg://taskflow_app:Str0ngProdAppPw_8472!@postgres:5432/taskflow",
            SUPERADMIN_DATABASE_URL="postgresql+asyncpg://taskflow_superadmin:Str0ngProdSaPw_9153!@postgres:5432/taskflow",
            STORAGE_BACKEND="s3",
            STORAGE_ACCESS_KEY="taskflow_minio_app",
            STORAGE_SECRET_KEY="taskflow_minio_app_dev_password",
            STORAGE_BUCKET="taskflow-prod-attachments",
            REDIS_URL="redis://:ProdRedisAuth_7182!@redis:6379/0",
            CELERY_BROKER_URL="redis://:ProdRedisAuth_7182!@redis:6379/1",
            CELERY_RESULT_BACKEND="redis://:ProdRedisAuth_7182!@redis:6379/2",
        )


def test_celery_worker_healthcheck_bounded_response(monkeypatch):
    from app.workers import healthcheck

    monkeypatch.setattr(healthcheck.socket, "gethostname", lambda: "worker-node-1")

    conn_calls: list[dict] = []

    class FakeConn:
        transport_options: dict = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def ensure_connection(self, **kwargs):
            conn_calls.append({"ensure": kwargs, "transport": dict(self.transport_options)})

    class FakeInspector:
        def __init__(self, reply):
            self._reply = reply

        def ping(self):
            return self._reply

    monkeypatch.setattr(healthcheck.celery_app, "connection_for_write", lambda: FakeConn())
    monkeypatch.setattr(
        healthcheck.celery_app.control,
        "inspect",
        lambda **_kwargs: FakeInspector({"celery@worker-node-1": {"ok": "pong"}}),
    )
    assert healthcheck.check_worker_health(timeout_seconds=1.0) is True
    assert conn_calls[0]["ensure"] == {"max_retries": 0}
    assert conn_calls[0]["transport"]["retry_on_timeout"] is False

    monkeypatch.setattr(
        healthcheck.celery_app.control,
        "inspect",
        lambda **_kwargs: FakeInspector({}),
    )
    assert healthcheck.check_worker_health(timeout_seconds=1.0) is False

    def raise_timeout(**_kwargs):
        raise TimeoutError("broker timeout")

    monkeypatch.setattr(healthcheck.celery_app.control, "inspect", raise_timeout)
    assert healthcheck.check_worker_health(timeout_seconds=1.0) is False


def test_migration_bootstrap_password_resolver_fails_closed_in_prod(monkeypatch):
    import importlib.util
    from pathlib import Path

    versions_dir = Path(__file__).resolve().parents[2] / "alembic" / "versions"

    def _load_mod(name: str, filename: str):
        spec = importlib.util.spec_from_file_location(name, versions_dir / filename)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    mig0002 = _load_mod("mig0002_test", "0002_stage2_identity_orgs_teams_rls.py")
    mig0003 = _load_mod("mig0003_test", "0003_stage2_rls_hardening.py")

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("POSTGRES_APP_PASSWORD", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_SUPERADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("SUPERADMIN_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="POSTGRES_APP_PASSWORD"):
        mig0002._resolve_bootstrap_role_password(
            "POSTGRES_APP_PASSWORD", "DATABASE_URL", "taskflow_app_dev_password", "taskflow_app"
        )

    with pytest.raises(RuntimeError, match="POSTGRES_SUPERADMIN_PASSWORD"):
        mig0003._resolve_bootstrap_superadmin_password()

    monkeypatch.setenv("POSTGRES_APP_PASSWORD", "Str0ngProdAppPw_8472!")
    monkeypatch.setenv("POSTGRES_SUPERADMIN_PASSWORD", "Str0ngProdSaPw_9153!")
    assert (
        mig0002._resolve_bootstrap_role_password(
            "POSTGRES_APP_PASSWORD", "DATABASE_URL", "taskflow_app_dev_password", "taskflow_app"
        )
        == "Str0ngProdAppPw_8472!"
    )
    assert mig0003._resolve_bootstrap_superadmin_password() == "Str0ngProdSaPw_9153!"
