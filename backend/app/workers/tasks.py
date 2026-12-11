import asyncio
import uuid
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import get_settings
from app.database.session import clear_tenant_context, set_tenant_context
from app.modules.notifications.models import AuditEvent
from app.modules.organizations.models import OrganizationMembership
from app.workers.celery_app import celery_app


async def execute_tenant_org_digest(organization_id: str, database_url: str | None = None) -> dict:
    """Execute a tenant-scoped summary query inside an explicit RLS `app.current_org_id` transaction."""
    parsed_org_id = uuid.UUID(str(organization_id))
    settings = get_settings()
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as session:
            try:
                await set_tenant_context(session, parsed_org_id)
                member_count = int(
                    (
                        await session.execute(
                            select(func.count()).select_from(OrganizationMembership)
                        )
                    ).scalar_one()
                )
                audit_count = int(
                    (await session.execute(select(func.count()).select_from(AuditEvent))).scalar_one()
                )
                return {
                    "organization_id": str(parsed_org_id),
                    "active_members_visible": member_count,
                    "audit_events_visible": audit_count,
                }
            finally:
                await clear_tenant_context(session)
    finally:
        await task_engine.dispose()


@celery_app.task(name="taskflow.organizations.tenant_digest")
def tenant_org_digest_task(organization_id: str) -> dict:
    """Celery task proving explicit tenant context propagation under NOBYPASSRLS."""
    return asyncio.run(execute_tenant_org_digest(organization_id))
