from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


class _HealthyStorageStub:
    def check_health(self) -> bool:
        return True


class _UnhealthyStorageStub:
    def check_health(self) -> bool:
        return False


@pytest.mark.asyncio
async def test_liveness_and_foundation_status(client: AsyncClient):
    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "TaskFlow"
    assert "X-Request-ID" in live.headers
    assert live.headers["X-Content-Type-Options"] == "nosniff"
    assert live.headers["X-Frame-Options"] == "DENY"

    status_res = await client.get("/api/v1/foundation/status")
    assert status_res.status_code == 200
    body = status_res.json()
    assert body["auth_modes"]["local_password"] is True
    assert body["auth_modes"]["oidc_ready"] is True
    assert body["storage_backend"] == "s3-compatible"


@pytest.mark.asyncio
async def test_readiness_checks_db_redis_and_storage(client: AsyncClient, monkeypatch):
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "get_storage_backend", lambda: _HealthyStorageStub())
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["checks"] == {"database": "ok", "redis": "ok", "storage": "ok"}

    monkeypatch.setattr(main_mod, "get_storage_backend", lambda: _UnhealthyStorageStub())
    degraded = await client.get("/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"
    assert degraded.json()["checks"]["storage"] == "unreachable"


@pytest.mark.asyncio
async def test_centralized_error_envelope(client: AsyncClient):
    missing = await client.get("/api/v1/does-not-exist")
    assert missing.status_code == 404
    err = missing.json()["error"]
    assert err["code"] == "http_404"
    assert "request_id" in err


@pytest.mark.asyncio
async def test_prometheus_metrics_endpoint_no_pii(client: AsyncClient):
    await client.get("/health/live")
    res = await client.get("/metrics")
    assert res.status_code == 200
    assert "taskflow_http_requests_total" in res.text
    assert 'route_group="/health"' in res.text
    assert "password" not in res.text.lower()


@pytest.mark.asyncio
async def test_alembic_migration_and_database_persistence(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alembic_stage1.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[2]
    env = {**__import__("os").environ, "MIGRATION_DATABASE_URL": db_url, "DATABASE_URL": db_url}

    up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up.returncode == 0, up.stderr

    engine = create_async_engine(db_url, future=True)
    marker_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO system_foundation_markers (id, marker_key, created_at) "
                "VALUES (:id, :k, :ts)"
            ),
            {"id": marker_id.hex, "k": "stage1_verified", "ts": now},
        )
        row = (
            await conn.execute(
                text("SELECT marker_key FROM system_foundation_markers WHERE marker_key = :k"),
                {"k": "stage1_verified"},
            )
        ).first()
        assert row is not None and row[0] == "stage1_verified"
    await engine.dispose()

    down = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert down.returncode == 0, down.stderr
