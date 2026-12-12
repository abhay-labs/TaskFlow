import asyncio
from datetime import datetime, timedelta
import logging
from typing import Optional
import uuid
import anyio
import redis as sync_redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import get_settings
from app.database.base import utc_now
from app.database.session import clear_tenant_context, set_tenant_context
from app.integrations.email import EmailMessage, get_email_backend, get_email_backend_override
from app.integrations.storage import get_storage_backend, get_storage_backend_override
from app.modules.attachments.models import Attachment
from app.integrations.email_templates import (
    InvitationKind,
    build_invitation_accept_url,
    render_invitation_email,
)
from app.modules.notifications.models import AuditEvent
from app.modules.organizations.models import OrganizationMembership
from app.workers.celery_app import celery_app

logger = logging.getLogger("taskflow.workers.email")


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


def _check_and_mark_idempotency(key: str, *, ttl_seconds: int = 604800) -> bool:
    """Return True if already sent previously; False if not yet sent."""
    try:
        settings = get_settings()
        r = sync_redis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1.0)
        try:
            return bool(r.get(f"taskflow:email_sent:{key}"))
        finally:
            r.close()
    except Exception:
        return False


def _persist_idempotency(key: str, *, ttl_seconds: int = 604800) -> None:
    try:
        settings = get_settings()
        r = sync_redis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1.0)
        try:
            r.setex(f"taskflow:email_sent:{key}", ttl_seconds, "1")
        finally:
            r.close()
    except Exception:
        pass


def deliver_invitation_email_sync(
    *,
    invitation_id: str,
    invitation_kind: InvitationKind,
    recipient_email: str,
    target_name: str,
    inviter_name: str,
    assigned_role: str,
    raw_token: str,
    expires_at_iso: Optional[str] = None,
    team_name: Optional[str] = None,
) -> dict:
    """Idempotently render and send a TaskFlow invitation email via the configured backend."""
    idempotency_key = f"invite:{invitation_kind}:{invitation_id}"
    if _check_and_mark_idempotency(idempotency_key):
        logger.info("Invitation email already sent; skipping duplicate delivery id=%s", invitation_id)
        return {"status": "SKIPPED_DUPLICATE", "invitation_id": invitation_id}

    settings = get_settings()
    accept_url = build_invitation_accept_url(
        app_base_url=settings.APP_BASE_URL,
        invitation_kind=invitation_kind,
        raw_token=raw_token,
    )
    exp_dt = datetime.fromisoformat(expires_at_iso) if expires_at_iso else None
    subject, html_body, text_body = render_invitation_email(
        invitation_kind=invitation_kind,
        target_name=target_name,
        inviter_name=inviter_name,
        assigned_role=assigned_role,
        accept_url=accept_url,
        expires_at=exp_dt,
        team_name=team_name,
    )

    msg = EmailMessage(
        to_email=recipient_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        from_email=settings.SMTP_FROM_EMAIL,
        from_name=settings.SMTP_FROM_NAME,
        reply_to=settings.SMTP_REPLY_TO,
        idempotency_key=idempotency_key,
    )
    backend = get_email_backend()
    result = backend.send(msg)
    if result.status == "SENT":
        _persist_idempotency(idempotency_key)
    logger.info(
        "Invitation email dispatch completed id=%s kind=%s status=%s",
        invitation_id,
        invitation_kind,
        result.status,
    )
    return {"status": result.status, "invitation_id": invitation_id, "message_id": result.message_id}


@celery_app.task(
    name="taskflow.email.send_invitation",
    bind=True,
    autoretry_for=(OSError, Exception),
    retry_backoff=True,
    retry_backoff_max=120,
    max_retries=4,
    soft_time_limit=20,
    time_limit=30,
)
def send_invitation_email_task(self, payload: dict) -> dict:
    """Async Celery worker task for sending invitation emails without blocking API handlers."""
    return deliver_invitation_email_sync(
        invitation_id=payload["invitation_id"],
        invitation_kind=payload["invitation_kind"],
        recipient_email=payload["recipient_email"],
        target_name=payload["target_name"],
        inviter_name=payload["inviter_name"],
        assigned_role=payload["assigned_role"],
        raw_token=payload["raw_token"],
        expires_at_iso=payload.get("expires_at_iso"),
        team_name=payload.get("team_name"),
    )


def dispatch_invitation_email(
    *,
    invitation_id: str,
    invitation_kind: InvitationKind,
    recipient_email: str,
    target_name: str,
    inviter_name: str,
    assigned_role: str,
    raw_token: str,
    expires_at: Optional[datetime] = None,
    team_name: Optional[str] = None,
) -> None:
    """Enqueue invitation email via Celery email queue (or execute test backend override directly)."""
    payload = {
        "invitation_id": str(invitation_id),
        "invitation_kind": invitation_kind,
        "recipient_email": recipient_email,
        "target_name": target_name,
        "inviter_name": inviter_name,
        "assigned_role": assigned_role,
        "raw_token": raw_token,
        "expires_at_iso": expires_at.isoformat() if expires_at else None,
        "team_name": team_name,
    }
    if get_email_backend_override() is not None:
        deliver_invitation_email_sync(**payload)
        return
    try:
        send_invitation_email_task.delay(payload)
    except Exception as exc:
        logger.warning(
            "Unable to enqueue invitation email id=%s: %s",
            invitation_id,
            type(exc).__name__,
        )


async def execute_attachment_object_cleanup(
    organization_id: str,
    attachment_id: str,
    *,
    mode: str = "deleted",
    database_url: str | None = None,
) -> dict:
    """Idempotently purge deleted or abandoned attachment objects inside tenant RLS context."""
    parsed_org_id = uuid.UUID(str(organization_id))
    parsed_att_id = uuid.UUID(str(attachment_id))
    settings = get_settings()
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as session:
            try:
                await set_tenant_context(session, parsed_org_id)
                att = (
                    await session.execute(
                        select(Attachment).where(
                            Attachment.id == parsed_att_id,
                            Attachment.organization_id == parsed_org_id,
                        )
                    )
                ).scalar_one_or_none()
                if att is None:
                    return {"status": "not_found", "purged": False, "attachment_id": str(parsed_att_id)}
                if att.status == "PURGED":
                    return {"status": "already_purged", "purged": True, "attachment_id": str(parsed_att_id)}
                expected_status = "DELETED" if mode == "deleted" else "PENDING"
                if att.status != expected_status:
                    return {
                        "status": f"skipped_status_{att.status}",
                        "purged": False,
                        "attachment_id": str(parsed_att_id),
                    }

                storage = get_storage_backend()
                await anyio.to_thread.run_sync(storage.delete_object, att.storage_key)

                att.status = "PURGED"
                att.deleted_at = att.deleted_at or utc_now()
                await session.commit()
                return {
                    "status": "purged",
                    "purged": True,
                    "attachment_id": str(parsed_att_id),
                }
            finally:
                await clear_tenant_context(session)
    finally:
        await task_engine.dispose()


async def execute_abandoned_uploads_cleanup(
    organization_id: str,
    *,
    ttl_seconds: Optional[int] = None,
    database_url: str | None = None,
) -> dict:
    """Sweep stale PENDING uploads within one organization's RLS context."""
    parsed_org_id = uuid.UUID(str(organization_id))
    settings = get_settings()
    effective_ttl = ttl_seconds if ttl_seconds is not None else settings.UPLOAD_ABANDONED_TTL_SECONDS
    cutoff = utc_now() - timedelta(seconds=effective_ttl)
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)
    purged_ids: list[str] = []
    failed_ids: list[str] = []
    try:
        async with session_factory() as session:
            try:
                await set_tenant_context(session, parsed_org_id)
                stale_rows = (
                    await session.execute(
                        select(Attachment).where(
                            Attachment.organization_id == parsed_org_id,
                            Attachment.status == "PENDING",
                            Attachment.created_at < cutoff,
                        )
                    )
                ).scalars().all()
                storage = get_storage_backend()
                for row in stale_rows:
                    try:
                        await anyio.to_thread.run_sync(storage.delete_object, row.storage_key)
                        row.status = "PURGED"
                        row.deleted_at = row.deleted_at or utc_now()
                        purged_ids.append(str(row.id))
                    except Exception:
                        logger.exception("Failed purging abandoned upload %s", row.id)
                        failed_ids.append(str(row.id))
                await session.commit()
                return {
                    "organization_id": str(parsed_org_id),
                    "purged_count": len(purged_ids),
                    "purged_ids": purged_ids,
                    "failed_ids": failed_ids,
                }
            finally:
                await clear_tenant_context(session)
    finally:
        await task_engine.dispose()


@celery_app.task(
    name="taskflow.files.cleanup_deleted_attachment",
    bind=True,
    max_retries=5,
    default_retry_delay=15,
)
def cleanup_deleted_attachment_task(self, organization_id: str, attachment_id: str, mode: str = "deleted") -> dict:
    """Celery task removing deleted/abandoned binary objects from MinIO/S3 idempotently."""
    try:
        return asyncio.run(
            execute_attachment_object_cleanup(organization_id, attachment_id, mode=mode)
        )
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            logger.error("Attachment cleanup permanently failed for %s: %s", attachment_id, exc)
            raise
        raise self.retry(exc=exc, countdown=min(300, 15 * (2**self.request.retries)))


@celery_app.task(name="taskflow.files.cleanup_abandoned_uploads")
def cleanup_abandoned_uploads_task(organization_id: str, ttl_seconds: Optional[int] = None) -> dict:
    """Celery task cleaning up stale PENDING uploads for an organization."""
    return asyncio.run(
        execute_abandoned_uploads_cleanup(organization_id, ttl_seconds=ttl_seconds)
    )


def dispatch_attachment_cleanup(organization_id: str, attachment_id: str, *, mode: str = "deleted") -> None:
    """Enqueue attachment binary cleanup on Celery `file_cleanup` queue."""
    if get_storage_backend_override() is not None:
        return
    try:
        cleanup_deleted_attachment_task.delay(str(organization_id), str(attachment_id), mode=mode)
    except Exception as exc:
        logger.warning(
            "Unable to enqueue attachment cleanup id=%s: %s",
            attachment_id,
            type(exc).__name__,
        )
