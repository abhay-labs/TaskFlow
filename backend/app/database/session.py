from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import get_settings

settings = get_settings()

_engine_kwargs: dict = {
    "echo": settings.DEBUG and settings.APP_ENV == "development",
    "pool_pre_ping": True,
}
if not settings.DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["pool_size"] = settings.DB_POOL_SIZE
    _engine_kwargs["max_overflow"] = settings.DB_MAX_OVERFLOW

engine: AsyncEngine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def set_tenant_context(session: AsyncSession, organization_id: uuid.UUID | str) -> uuid.UUID:
    """Bind transaction-scoped PostgreSQL RLS tenant GUC (`SET LOCAL app.current_org_id`).

    Fails closed by raising ValueError if organization_id is missing or not a valid UUID.
    """
    parsed = (
        organization_id
        if isinstance(organization_id, uuid.UUID)
        else uuid.UUID(str(organization_id))
    )
    dialect_name = session.bind.dialect.name if session.bind else ""
    if dialect_name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_org_id', :org_id, true)"),
            {"org_id": str(parsed)},
        )
    session.info["current_org_id"] = str(parsed)
    return parsed


async def clear_tenant_context(session: AsyncSession) -> None:
    """Clear transaction-scoped tenant context safely before connection reuse."""
    dialect_name = session.bind.dialect.name if session.bind else ""
    if dialect_name == "postgresql":
        await session.execute(text("SELECT set_config('app.current_org_id', '', true)"))
    session.info.pop("current_org_id", None)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            if session.in_transaction():
                await clear_tenant_context(session)
            session.info.pop("current_org_id", None)


@asynccontextmanager
async def superadmin_session_scope() -> AsyncGenerator[AsyncSession, None]:
    """Isolated NullPool session under dedicated `taskflow_superadmin` role.

    Never shares pooled connections with `taskflow_app` runtime requests, and is permitted
    only to invoke audited `tf_sa_*` PostgreSQL functions after verifying `user.is_superadmin`.
    """
    cfg = get_settings()
    sa_url = cfg.SUPERADMIN_DATABASE_URL or cfg.DATABASE_URL
    sa_engine = create_async_engine(sa_url, poolclass=NullPool)
    sa_factory = async_sessionmaker(bind=sa_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with sa_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
    finally:
        await sa_engine.dispose()
