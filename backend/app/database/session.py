from collections.abc import AsyncGenerator
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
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
            text("SELECT set_config('app.rls_bypass', '', true)")
        )
        await session.execute(
            text("SELECT set_config('app.current_org_id', :org_id, true)"),
            {"org_id": str(parsed)},
        )
    session.info["current_org_id"] = str(parsed)
    session.info.pop("rls_bypass", None)
    return parsed


async def set_rls_bypass(session: AsyncSession, enabled: bool = True) -> None:
    """Explicitly enable/disable transaction-scoped RLS bypass for audited Super Admin / auth lookups."""
    dialect_name = session.bind.dialect.name if session.bind else ""
    if dialect_name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.rls_bypass', :val, true)"),
            {"val": "on" if enabled else ""},
        )
    if enabled:
        session.info["rls_bypass"] = True
    else:
        session.info.pop("rls_bypass", None)


async def clear_tenant_context(session: AsyncSession) -> None:
    """Clear transaction-scoped tenant context safely before connection reuse."""
    dialect_name = session.bind.dialect.name if session.bind else ""
    if dialect_name == "postgresql":
        await session.execute(text("SELECT set_config('app.current_org_id', '', true)"))
        await session.execute(text("SELECT set_config('app.rls_bypass', '', true)"))
    session.info.pop("current_org_id", None)
    session.info.pop("rls_bypass", None)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await clear_tenant_context(session)
            session.info.pop("current_org_id", None)
            session.info.pop("rls_bypass", None)
