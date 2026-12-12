import pytest
from app.core.config import Settings
from app.server import run as server_run


def _prod_base(**overrides) -> dict:
    cfg = {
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
        "EDGE_TLS_MODE": "external_ingress",
        "PROXY_HEADERS_ENABLED": True,
        "TRUSTED_PROXY_IPS": "172.28.10.0/24,10.20.0.0/16",
    }
    cfg.update(overrides)
    return cfg


def test_production_accepts_explicit_trusted_proxy_cidrs():
    cfg = Settings(**_prod_base())
    assert cfg.EDGE_TLS_MODE == "external_ingress"
    assert cfg.PROXY_HEADERS_ENABLED is True
    assert cfg.trusted_proxy_ip_list == ["172.28.10.0/24", "10.20.0.0/16"]


def test_production_rejects_wildcard_or_incomplete_proxy_tls_config():
    with pytest.raises(ValueError, match="TRUSTED_PROXY_IPS"):
        Settings(**_prod_base(TRUSTED_PROXY_IPS="*"))

    with pytest.raises(ValueError, match="TRUSTED_PROXY_IPS"):
        Settings(**_prod_base(TRUSTED_PROXY_IPS="172.28.10.0/24, *"))

    with pytest.raises(ValueError, match="TRUSTED_PROXY_IPS"):
        Settings(**_prod_base(PROXY_HEADERS_ENABLED=True, TRUSTED_PROXY_IPS=""))

    with pytest.raises(ValueError, match="EDGE_TLS_MODE"):
        Settings(**_prod_base(EDGE_TLS_MODE="nginx_tls", PROXY_HEADERS_ENABLED=False))

    with pytest.raises(ValueError, match="TRUSTED_PROXY_IPS"):
        Settings(**_prod_base(TRUSTED_PROXY_IPS="not-an-ip-or-cidr"))


def test_uvicorn_runner_passes_explicit_forwarded_allow_ips(monkeypatch):
    import uvicorn

    captured: dict = {}

    def fake_run(app_str: str, **kwargs):
        captured["app"] = app_str
        captured["kwargs"] = kwargs

    monkeypatch.setattr(uvicorn, "run", fake_run)

    # Direct exposure mode: proxy headers strictly disabled
    monkeypatch.setenv("PROXY_HEADERS_ENABLED", "false")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "")
    from app.core.config import get_settings

    get_settings.cache_clear()
    server_run()
    assert captured["kwargs"]["proxy_headers"] is False
    assert captured["kwargs"]["forwarded_allow_ips"] is None

    # Proxied mode: explicit trusted proxy list only
    monkeypatch.setenv("PROXY_HEADERS_ENABLED", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "172.28.10.0/24,127.0.0.1")
    get_settings.cache_clear()
    server_run()
    assert captured["kwargs"]["proxy_headers"] is True
    assert captured["kwargs"]["forwarded_allow_ips"] == ["172.28.10.0/24", "127.0.0.1"]
    get_settings.cache_clear()
