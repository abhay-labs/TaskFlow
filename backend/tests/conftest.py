import asyncio
from collections.abc import AsyncGenerator
import os
import pytest
import pytest_asyncio
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from redis import asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET_KEY", "taskflow-test-secret-key-at-least-32-chars")

from app.core.security import hash_password
from app.database.base import Base
from app.database.redis import set_redis_client
from app.database.session import clear_tenant_context, get_db
from app.main import create_app
from app.modules.auth.models import User

TEST_PG_APP_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://taskflow_app:taskflow_app_dev_password@localhost:5432/taskflow_test",
)
TEST_PG_SUPERADMIN_URL = os.environ.get(
    "TEST_SUPERADMIN_DATABASE_URL",
    "postgresql+asyncpg://taskflow_superadmin:taskflow_superadmin_dev_password@localhost:5432/taskflow_test",
)
TEST_PG_ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://taskflow:taskflow_dev_password@localhost:5432/taskflow_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/2")


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def fake_redis():
    client = fake_aioredis.FakeRedis(decode_responses=True)
    set_redis_client(client)
    yield client
    await client.aclose()
    set_redis_client(None)


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, fake_redis) -> AsyncGenerator[AsyncClient, None]:
    app = create_app()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


@pytest_asyncio.fixture
async def real_redis():
    client = aioredis.from_url(TEST_REDIS_URL, encoding="utf-8", decode_responses=True)
    await client.flushdb()
    set_redis_client(client)
    yield client
    await client.flushdb()
    await client.aclose()
    set_redis_client(None)


@pytest_asyncio.fixture
async def pg_clean_db(monkeypatch) -> AsyncGenerator[AsyncEngine, None]:
    """Provides a clean real PostgreSQL test DB (taskflow_test) and disposes cleanly."""
    from app.core.config import get_settings

    monkeypatch.setenv("SUPERADMIN_DATABASE_URL", TEST_PG_SUPERADMIN_URL)
    get_settings.cache_clear()
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL, pool_size=2, max_overflow=0)
    app_engine = create_async_engine(TEST_PG_APP_URL, pool_size=3, max_overflow=0)

    async def _truncate():
        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE automation_executions, automation_outbox, automation_rules, "
                    "audit_events, email_delivery_logs, notification_outbox, notifications, notification_preferences, "
                    "attachments, comment_mentions, sprint_issues, sprints, board_memberships, "
                    "board_columns, boards, issue_history, issue_comments, "
                    "issue_custom_field_values, custom_field_definitions, issue_components, "
                    "issue_labels, issue_links, issues, workflow_transitions, workflow_statuses, workflows, "
                    "components, labels, project_invitations, project_memberships, projects, "
                    "team_members, teams, organization_invitations, organization_memberships, "
                    "organization_settings, organizations, password_reset_tokens, user_sessions, users CASCADE"
                )
            )
            await conn.execute(text("SET LOCAL ROLE taskflow_rls_fn"))
            await conn.execute(
                text(
                    "UPDATE internal_security.auth_secrets SET key_role = 'retired', is_active = false "
                    "WHERE key_id <> :kid"
                ),
                {"kid": get_settings().JWT_KEY_ID},
            )
            await conn.execute(
                text(
                    "INSERT INTO internal_security.auth_secrets (key_id, hmac_secret, key_role, is_active, expires_at) "
                    "VALUES (:kid, :secret, 'signing', true, NULL) "
                    "ON CONFLICT (key_id) DO UPDATE SET "
                    "hmac_secret = EXCLUDED.hmac_secret, key_role = 'signing', is_active = true, expires_at = NULL"
                ),
                {"kid": get_settings().JWT_KEY_ID, "secret": get_settings().JWT_SECRET_KEY},
            )
            await conn.execute(
                text(
                    "INSERT INTO internal_security.auth_jwt_policy (policy_id, issuer, audience) "
                    "VALUES (true, :iss, :aud) "
                    "ON CONFLICT (policy_id) DO UPDATE SET issuer = EXCLUDED.issuer, audience = EXCLUDED.audience"
                ),
                {"iss": get_settings().JWT_ISSUER, "aud": get_settings().JWT_AUDIENCE},
            )

    await _truncate()
    try:
        yield app_engine
    finally:
        await _truncate()
        await app_engine.dispose()
        await admin_engine.dispose()
        get_settings.cache_clear()


@pytest_asyncio.fixture
async def pg_client(pg_clean_db: AsyncEngine, real_redis) -> AsyncGenerator[AsyncClient, None]:
    """HTTPX AsyncClient wired to real PostgreSQL (taskflow_app NOBYPASSRLS) and real Redis."""
    app = create_app()
    session_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            finally:
                await clear_tenant_context(session)

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


@pytest.fixture
def pg_app_factory(pg_clean_db: AsyncEngine):
    """Provides a loop-safe FastAPI app bound to real PostgreSQL (NullPool) for WebSocket TestClient."""
    from sqlalchemy.pool import NullPool

    _ = pg_clean_db
    ws_engine = create_async_engine(TEST_PG_APP_URL, poolclass=NullPool)
    app = create_app()
    session_factory = async_sessionmaker(bind=ws_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            finally:
                await clear_tenant_context(session)

    app.dependency_overrides[get_db] = override_get_db
    yield app
    set_redis_client(None)


async def create_user_direct(
    engine: AsyncEngine,
    *,
    email: str,
    full_name: str,
    password: str = "EnterprisePass123",
    is_superadmin: bool = False,
) -> User:
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        user = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=hash_password(password),
            is_superadmin=is_superadmin,
            is_active=True,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user
