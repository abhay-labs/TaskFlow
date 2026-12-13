import asyncio
from datetime import datetime, timedelta
import logging
import random
from typing import Optional
import uuid
import anyio
import redis as sync_redis
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
import app.models  # noqa: F401 - register all SQLAlchemy mappers for standalone Celery workers
from app.core.config import get_settings
from app.database.base import utc_now
from app.database.session import clear_tenant_context, set_tenant_context, superadmin_session_scope
from app.integrations.email import (
    EmailMessage,
    classify_smtp_exception,
    get_email_backend,
    get_email_backend_override,
)
from app.integrations.storage import get_storage_backend, get_storage_backend_override
from app.modules.attachments.models import Attachment
from app.integrations.email_templates import (
    InvitationKind,
    build_invitation_accept_url,
    build_notification_issue_url,
    build_notification_settings_url,
    render_invitation_email,
    render_notification_email,
)
from app.modules.notifications.models import AuditEvent, EmailDeliveryLog, NotificationPreference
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
        from_email=settings.effective_from_email,
        from_name=settings.effective_from_name,
        reply_to=settings.effective_reply_to,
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


async def execute_notification_outbox_for_org(
    organization_id: str,
    *,
    outbox_id: Optional[str] = None,
    batch_size: int = 25,
    stale_lock_seconds: int = 300,
    max_attempts: int = 5,
    simulate_failure: bool = False,
    database_url: str | None = None,
) -> dict:
    """Process due notification outbox records inside an explicit least-privilege RLS transaction."""
    from app.modules.notifications.outbox import process_outbox_batch_in_session

    parsed_org_id = uuid.UUID(str(organization_id))
    parsed_outbox_id = uuid.UUID(str(outbox_id)) if outbox_id else None
    settings = get_settings()
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as session:
            try:
                await set_tenant_context(session, parsed_org_id)
                return await process_outbox_batch_in_session(
                    session,
                    parsed_org_id,
                    outbox_id=parsed_outbox_id,
                    batch_size=batch_size,
                    stale_lock_seconds=stale_lock_seconds,
                    max_attempts=max_attempts,
                    simulate_failure=simulate_failure,
                    database_url=database_url,
                )
            finally:
                if session.in_transaction():
                    await clear_tenant_context(session)
    finally:
        await task_engine.dispose()


async def execute_outbox_recovery_sweep(
    *,
    stale_lock_seconds: int = 300,
    batch_size: int = 25,
    max_attempts: int = 5,
    app_db_url: str | None = None,
    sa_db_url: str | None = None,
) -> dict:
    """Discover pending org UUIDs safely via `taskflow_superadmin` and process each org under `taskflow_app` RLS."""
    stale_cutoff = utc_now() - timedelta(seconds=stale_lock_seconds)
    org_ids: list[uuid.UUID] = []

    if sa_db_url:
        sa_engine = create_async_engine(sa_db_url, poolclass=NullPool)
        sa_factory = async_sessionmaker(bind=sa_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with sa_factory() as sa_session:
                org_ids = list(
                    (
                        await sa_session.execute(
                            text(
                                "SELECT organization_id "
                                "FROM public.tf_worker_pending_outbox_orgs(:cutoff)"
                            ),
                            {"cutoff": stale_cutoff},
                        )
                    )
                    .scalars()
                    .all()
                )
        finally:
            await sa_engine.dispose()
    else:
        if not get_settings().SUPERADMIN_DATABASE_URL:
            raise RuntimeError("SUPERADMIN_DATABASE_URL is required for outbox recovery org discovery")
        async with superadmin_session_scope() as sa_session:
            org_ids = list(
                (
                    await sa_session.execute(
                        text(
                            "SELECT organization_id "
                            "FROM public.tf_worker_pending_outbox_orgs(:cutoff)"
                        ),
                        {"cutoff": stale_cutoff},
                    )
                )
                .scalars()
                .all()
            )

    org_results: list[dict] = []
    for oid in org_ids:
        res = await execute_notification_outbox_for_org(
            str(oid),
            batch_size=batch_size,
            stale_lock_seconds=stale_lock_seconds,
            max_attempts=max_attempts,
            database_url=app_db_url,
        )
        org_results.append(res)

    return {
        "discovered_orgs": len(org_ids),
        "processed_total": sum(len(r["processed_ids"]) for r in org_results),
        "notifications_created": sum(r["notifications_created"] for r in org_results),
        "results": org_results,
    }


@celery_app.task(
    name="taskflow.notifications.process_org_outbox",
    bind=True,
    max_retries=5,
    default_retry_delay=10,
)
def process_org_notification_outbox_task(
    self, organization_id: str, outbox_id: Optional[str] = None
) -> dict:
    """Celery task dispatching pending notification outbox items for an organization."""
    try:
        return asyncio.run(
            execute_notification_outbox_for_org(organization_id, outbox_id=outbox_id)
        )
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            logger.error("Outbox dispatch failed permanently for org=%s: %s", organization_id, exc)
            raise
        raise self.retry(exc=exc, countdown=min(300, 10 * (2**self.request.retries)))


@celery_app.task(name="taskflow.notifications.recover_outbox")
def recover_pending_notification_outbox_task() -> dict:
    """Periodic Celery Beat task recovering pending, failed, and stale-locked outbox events."""
    return asyncio.run(execute_outbox_recovery_sweep())


def dispatch_notification_outbox(
    organization_id: uuid.UUID | str, outbox_id: Optional[uuid.UUID | str] = None
) -> None:
    """Best-effort enqueue onto `notifications` queue; outbox table guarantees recovery on broker outage."""
    if get_settings().APP_ENV == "test":
        return
    try:
        process_org_notification_outbox_task.delay(
            str(organization_id),
            outbox_id=str(outbox_id) if outbox_id else None,
        )
    except Exception as exc:
        logger.warning(
            "Unable to enqueue notification outbox org=%s (persisted for recovery): %s",
            organization_id,
            type(exc).__name__,
        )


TRANSIENT_DB_ERRORS = (
    OperationalError,
    SQLAlchemyTimeoutError,
    InterfaceError,
    ConnectionError,
    OSError,
    TimeoutError,
)


def _is_email_pipeline_active() -> bool:
    settings = get_settings()
    return bool(settings.EMAIL_NOTIFICATIONS_ENABLED or get_email_backend_override() is not None)


async def execute_notification_email_delivery(
    organization_id: str,
    delivery_log_id: str,
    *,
    database_url: str | None = None,
    max_retries: int | None = None,
    lease_seconds: int | None = None,
) -> dict:
    """Deliver one notification email idempotently under taskflow_app RLS with lease & SMTP classification."""
    from app.core.permissions import ProjectPermission, project_role_has_permission
    from app.modules.auth.models import User
    from app.modules.comments.models import IssueComment
    from app.modules.issues.models import Issue
    from app.modules.notifications.outbox import _is_email_enabled, _resolve_project_role
    from app.modules.organizations.models import Organization
    from app.modules.projects.models import Project, ProjectMembership

    parsed_org_id = uuid.UUID(str(organization_id))
    parsed_log_id = uuid.UUID(str(delivery_log_id))
    settings = get_settings()
    cfg_max = max_retries if max_retries is not None else settings.EMAIL_MAX_RETRIES
    lease_ttl = lease_seconds if lease_seconds is not None else settings.EMAIL_PROCESSING_LEASE_SECONDS
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)

    try:
        rendered_message: Optional[EmailMessage] = None
        attempt_num = 0
        async with session_factory() as session:
            try:
                now = utc_now()
                stale_cutoff = now - timedelta(seconds=lease_ttl)
                await set_tenant_context(session, parsed_org_id)
                stmt = select(EmailDeliveryLog).where(
                    EmailDeliveryLog.id == parsed_log_id,
                    EmailDeliveryLog.organization_id == parsed_org_id,
                )
                if session.bind and session.bind.dialect.name == "postgresql":
                    stmt = stmt.with_for_update()
                log_row = (await session.execute(stmt)).scalar_one_or_none()
                if log_row is None:
                    return {"status": "not_found", "should_retry": False}
                if log_row.status == "SENT":
                    return {
                        "status": "SKIPPED_DUPLICATE",
                        "delivery_log_id": str(parsed_log_id),
                        "should_retry": False,
                    }
                if log_row.status == "DEAD_LETTER":
                    return {
                        "status": "DEAD_LETTER",
                        "delivery_log_id": str(parsed_log_id),
                        "error_code": log_row.last_error_code,
                        "should_retry": False,
                    }
                if log_row.status == "PROCESSING":
                    if log_row.locked_at is not None and log_row.locked_at >= stale_cutoff:
                        return {
                            "status": "SKIPPED_IN_FLIGHT",
                            "delivery_log_id": str(parsed_log_id),
                            "should_retry": False,
                        }
                    if log_row.attempts >= cfg_max:
                        log_row.status = "DEAD_LETTER"
                        log_row.locked_at = None
                        log_row.last_error_code = "processing_lease_exhausted"
                        await session.commit()
                        return {
                            "status": "DEAD_LETTER",
                            "delivery_log_id": str(parsed_log_id),
                            "error_code": log_row.last_error_code,
                            "should_retry": False,
                        }

                if log_row.attempts >= cfg_max:
                    log_row.status = "DEAD_LETTER"
                    log_row.locked_at = None
                    log_row.last_error_code = log_row.last_error_code or "max_retries_exceeded"
                    await session.commit()
                    return {
                        "status": "DEAD_LETTER",
                        "delivery_log_id": str(parsed_log_id),
                        "error_code": log_row.last_error_code,
                        "should_retry": False,
                    }

                if not _is_email_pipeline_active():
                    log_row.status = "FAILED"
                    log_row.locked_at = None
                    log_row.last_error_code = "email_notifications_disabled"
                    await session.commit()
                    return {
                        "status": "FAILED",
                        "delivery_log_id": str(parsed_log_id),
                        "error_code": "email_notifications_disabled",
                        "should_retry": False,
                    }

                # Revalidate active org, user, org membership, project/issue/comment state, role, visibility & preference
                user_row = (
                    await session.execute(
                        select(User, OrganizationMembership, Project, Issue)
                        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
                        .join(Organization, Organization.id == OrganizationMembership.organization_id)
                        .join(Project, Project.id == log_row.project_id)
                        .join(Issue, Issue.id == log_row.issue_id)
                        .where(
                            User.id == log_row.recipient_user_id,
                            User.is_active.is_(True),
                            Organization.id == parsed_org_id,
                            Organization.status == "ACTIVE",
                            OrganizationMembership.organization_id == parsed_org_id,
                            OrganizationMembership.status == "ACTIVE",
                            Project.organization_id == parsed_org_id,
                            Project.deleted_at.is_(None),
                            Issue.organization_id == parsed_org_id,
                            Issue.deleted_at.is_(None),
                        )
                    )
                ).first()
                if user_row is None:
                    log_row.status = "DEAD_LETTER"
                    log_row.locked_at = None
                    log_row.last_error_code = "recipient_or_resource_ineligible"
                    await session.commit()
                    return {
                        "status": "DEAD_LETTER",
                        "delivery_log_id": str(parsed_log_id),
                        "should_retry": False,
                        "error_code": log_row.last_error_code,
                    }

                rcpt_user, om, project, issue = user_row
                if (
                    not rcpt_user.email
                    or "@" not in rcpt_user.email
                    or "\r" in rcpt_user.email
                    or "\n" in rcpt_user.email
                ):
                    log_row.status = "DEAD_LETTER"
                    log_row.locked_at = None
                    log_row.last_error_code = "invalid_recipient_address"
                    await session.commit()
                    return {
                        "status": "DEAD_LETTER",
                        "delivery_log_id": str(parsed_log_id),
                        "should_retry": False,
                        "error_code": "invalid_recipient_address",
                    }

                pm = (
                    await session.execute(
                        select(ProjectMembership).where(
                            ProjectMembership.project_id == project.id,
                            ProjectMembership.user_id == rcpt_user.id,
                        )
                    )
                ).scalar_one_or_none()
                role = _resolve_project_role(om.role, project, pm)
                effective_vis = log_row.visibility
                if log_row.comment_id is not None:
                    c_row = (
                        await session.execute(
                            select(IssueComment).where(
                                IssueComment.id == log_row.comment_id,
                                IssueComment.organization_id == parsed_org_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if c_row is None or c_row.is_deleted:
                        log_row.status = "DEAD_LETTER"
                        log_row.locked_at = None
                        log_row.last_error_code = "comment_deleted"
                        await session.commit()
                        return {
                            "status": "DEAD_LETTER",
                            "delivery_log_id": str(parsed_log_id),
                            "should_retry": False,
                            "error_code": "comment_deleted",
                        }
                    effective_vis = c_row.visibility

                if role is None or (
                    effective_vis == "INTERNAL"
                    and not project_role_has_permission(role, ProjectPermission.VIEW_INTERNAL_COMMENTS)
                ):
                    log_row.status = "DEAD_LETTER"
                    log_row.locked_at = None
                    log_row.last_error_code = "permission_revoked"
                    await session.commit()
                    return {
                        "status": "DEAD_LETTER",
                        "delivery_log_id": str(parsed_log_id),
                        "should_retry": False,
                        "error_code": "permission_revoked",
                    }

                pref = (
                    await session.execute(
                        select(NotificationPreference).where(
                            NotificationPreference.organization_id == parsed_org_id,
                            NotificationPreference.user_id == rcpt_user.id,
                        )
                    )
                ).scalar_one_or_none()
                if not _is_email_enabled(pref, log_row.email_type):
                    log_row.status = "DEAD_LETTER"
                    log_row.locked_at = None
                    log_row.last_error_code = "unsubscribed_by_preference"
                    await session.commit()
                    return {
                        "status": "DEAD_LETTER",
                        "delivery_log_id": str(parsed_log_id),
                        "should_retry": False,
                        "error_code": "unsubscribed_by_preference",
                    }

                ctx = dict(log_row.payload_context_json or {})
                actor_name = str(ctx.get("actor_name") or "A team member")
                issue_url = build_notification_issue_url(
                    app_base_url=settings.APP_BASE_URL,
                    project_id=str(project.id),
                    issue_id=str(issue.id),
                )
                settings_url = build_notification_settings_url(app_base_url=settings.APP_BASE_URL)
                subj, html_body, text_body = render_notification_email(
                    event_type=log_row.email_type,
                    recipient_name=rcpt_user.full_name,
                    actor_name=actor_name,
                    project_name=project.name,
                    issue_key=issue.issue_key,
                    issue_summary=issue.summary,
                    issue_url=issue_url,
                    settings_url=settings_url,
                    visibility=effective_vis,
                    context=ctx,
                )
                log_row.status = "PROCESSING"
                log_row.locked_at = now
                log_row.attempts += 1
                log_row.recipient_email = rcpt_user.email
                log_row.subject = subj[:255]
                attempt_num = log_row.attempts
                await session.commit()

                rendered_message = EmailMessage(
                    to_email=rcpt_user.email,
                    subject=subj,
                    text_body=text_body,
                    html_body=html_body,
                    from_email=settings.effective_from_email,
                    from_name=settings.effective_from_name,
                    reply_to=settings.effective_reply_to,
                    idempotency_key=log_row.idempotency_key,
                )
            finally:
                if session.in_transaction():
                    await clear_tenant_context(session)

        # Perform SMTP transport outside DB row lock
        backend = get_email_backend()
        delivery_status = "FAILED"
        error_code: Optional[str] = None
        provider_msg_id: Optional[str] = None
        should_retry = False
        retry_countdown: Optional[int] = None
        next_available_at: Optional[datetime] = None

        try:
            result = await anyio.to_thread.run_sync(backend.send, rendered_message)
            if result.status == "SENT":
                delivery_status = "SENT"
                provider_msg_id = result.message_id
            elif result.status == "SKIPPED_UNCONFIGURED":
                delivery_status = "FAILED"
                error_code = "smtp_unconfigured"
                should_retry = False
                next_available_at = utc_now() + timedelta(seconds=300)
            else:
                delivery_status = "FAILED"
                error_code = result.status[:120]
                should_retry = attempt_num < cfg_max
                if not should_retry:
                    delivery_status = "DEAD_LETTER"
                else:
                    retry_countdown = min(
                        600,
                        int(10 * (2 ** max(0, attempt_num - 1)) + random.uniform(0.5, 3.0)),
                    )
                    next_available_at = utc_now() + timedelta(seconds=retry_countdown)
        except Exception as exc:
            is_permanent, error_code = classify_smtp_exception(exc)
            if is_permanent or attempt_num >= cfg_max:
                delivery_status = "DEAD_LETTER"
                should_retry = False
            else:
                delivery_status = "FAILED"
                should_retry = True
                retry_countdown = min(
                    600,
                    int(10 * (2 ** max(0, attempt_num - 1)) + random.uniform(0.5, 3.0)),
                )
                next_available_at = utc_now() + timedelta(seconds=retry_countdown)
            logger.warning(
                "Notification email delivery attempt=%s failed log=%s permanent=%s code=%s",
                attempt_num,
                delivery_log_id,
                is_permanent,
                error_code,
            )

        async with session_factory() as session:
            try:
                await set_tenant_context(session, parsed_org_id)
                stmt2 = select(EmailDeliveryLog).where(
                    EmailDeliveryLog.id == parsed_log_id,
                    EmailDeliveryLog.organization_id == parsed_org_id,
                )
                if session.bind and session.bind.dialect.name == "postgresql":
                    stmt2 = stmt2.with_for_update()
                row = (await session.execute(stmt2)).scalar_one_or_none()
                if row is not None and row.status != "SENT":
                    row.status = delivery_status
                    row.locked_at = None
                    row.last_error_code = error_code
                    if delivery_status == "SENT":
                        row.sent_at = utc_now()
                        row.provider_message_id = provider_msg_id
                    elif next_available_at is not None:
                        row.available_at = next_available_at
                    await session.commit()
            finally:
                if session.in_transaction():
                    await clear_tenant_context(session)

        return {
            "status": delivery_status,
            "delivery_log_id": str(parsed_log_id),
            "provider_message_id": provider_msg_id,
            "error_code": error_code,
            "should_retry": should_retry,
            "retry_countdown": retry_countdown,
        }
    finally:
        await task_engine.dispose()


@celery_app.task(
    name="taskflow.email.send_notification",
    bind=True,
    soft_time_limit=25,
    time_limit=40,
)
def send_notification_email_task(self, organization_id: str, delivery_log_id: str) -> dict:
    """Celery task delivering a notification email with bounded DB/SMTP retries and dead-lettering."""
    cfg_max = get_settings().EMAIL_MAX_RETRIES
    max_celery_retries = max(0, cfg_max - 1)
    try:
        res = asyncio.run(
            execute_notification_email_delivery(
                organization_id,
                delivery_log_id,
                max_retries=cfg_max,
            )
        )
    except TRANSIENT_DB_ERRORS as exc:
        err_name = type(exc).__name__
        if self.request.retries >= max_celery_retries:
            logger.error(
                "Email delivery task permanently failed after DB retry exhaustion log=%s err=%s",
                delivery_log_id,
                err_name,
            )
            raise
        delay = min(600, int(10 * (2**self.request.retries) + random.uniform(0.5, 3.0)))
        logger.warning(
            "Transient DB failure in email delivery task log=%s retry=%s/%s err=%s",
            delivery_log_id,
            self.request.retries + 1,
            max_celery_retries,
            err_name,
        )
        raise self.retry(exc=exc, countdown=delay, max_retries=max_celery_retries)

    if res.get("should_retry") and self.request.retries < max_celery_retries:
        delay = int(
            res.get("retry_countdown")
            or min(600, int(10 * (2**self.request.retries) + random.uniform(0.5, 3.0)))
        )
        raise self.retry(
            exc=RuntimeError(res.get("error_code") or "smtp_delivery_retry"),
            countdown=delay,
            max_retries=max_celery_retries,
        )
    return res


async def execute_email_recovery_for_org(
    organization_id: str,
    *,
    batch_size: int = 25,
    lease_seconds: int | None = None,
    max_retries: int | None = None,
    database_url: str | None = None,
) -> dict:
    """Recover due PENDING/FAILED and expired PROCESSING email delivery logs inside org RLS."""
    parsed_org_id = uuid.UUID(str(organization_id))
    if not _is_email_pipeline_active():
        return {
            "organization_id": str(parsed_org_id),
            "skipped": "email_notifications_disabled",
            "recovered_stale": 0,
            "dead_lettered": 0,
            "dispatched": 0,
        }

    settings = get_settings()
    cfg_max = max_retries if max_retries is not None else settings.EMAIL_MAX_RETRIES
    lease_ttl = lease_seconds if lease_seconds is not None else settings.EMAIL_PROCESSING_LEASE_SECONDS
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)

    recovered_stale = 0
    dead_lettered = 0
    jobs: list[dict] = []

    try:
        async with session_factory() as session:
            try:
                now = utc_now()
                stale_cutoff = now - timedelta(seconds=lease_ttl)
                await set_tenant_context(session, parsed_org_id)

                # 1. Reclaim expired PROCESSING leases cleanly (never touch SENT or unexpired leases)
                stale_stmt = (
                    select(EmailDeliveryLog)
                    .where(
                        EmailDeliveryLog.organization_id == parsed_org_id,
                        EmailDeliveryLog.status == "PROCESSING",
                        or_(
                            EmailDeliveryLog.locked_at.is_(None),
                            EmailDeliveryLog.locked_at < stale_cutoff,
                        ),
                    )
                    .order_by(EmailDeliveryLog.created_at.asc())
                    .limit(batch_size)
                )
                if session.bind and session.bind.dialect.name == "postgresql":
                    stale_stmt = stale_stmt.with_for_update(skip_locked=True)
                stale_rows = (await session.execute(stale_stmt)).scalars().all()
                for sr in stale_rows:
                    sr.locked_at = None
                    if sr.attempts >= cfg_max:
                        sr.status = "DEAD_LETTER"
                        sr.last_error_code = "processing_lease_exhausted"
                        dead_lettered += 1
                    else:
                        sr.status = "PENDING"
                        sr.available_at = now
                        sr.last_error_code = "recovered_stale_lease"
                        recovered_stale += 1

                # 2. Discover due PENDING and retryable FAILED logs up to bounded batch_size
                due_stmt = (
                    select(EmailDeliveryLog)
                    .where(
                        EmailDeliveryLog.organization_id == parsed_org_id,
                        EmailDeliveryLog.status.in_(("PENDING", "FAILED")),
                        EmailDeliveryLog.available_at <= now,
                    )
                    .order_by(EmailDeliveryLog.available_at.asc(), EmailDeliveryLog.created_at.asc())
                    .limit(batch_size)
                )
                if session.bind and session.bind.dialect.name == "postgresql":
                    due_stmt = due_stmt.with_for_update(skip_locked=True)
                due_rows = (await session.execute(due_stmt)).scalars().all()
                for row in due_rows:
                    if row.attempts >= cfg_max:
                        row.status = "DEAD_LETTER"
                        row.locked_at = None
                        row.last_error_code = row.last_error_code or "max_retries_exceeded"
                        dead_lettered += 1
                        continue
                    if (
                        row.status == "FAILED"
                        and (row.last_error_code or "") in ("email_notifications_disabled", "smtp_unconfigured")
                    ):
                        continue
                    jobs.append(
                        {
                            "organization_id": str(parsed_org_id),
                            "delivery_log_id": str(row.id),
                        }
                    )

                await session.commit()
            finally:
                if session.in_transaction():
                    await clear_tenant_context(session)
    finally:
        await task_engine.dispose()

    if jobs:
        await dispatch_notification_email_jobs(jobs, database_url=database_url)

    return {
        "organization_id": str(parsed_org_id),
        "recovered_stale": recovered_stale,
        "dead_lettered": dead_lettered,
        "dispatched": len(jobs),
        "dispatched_ids": [j["delivery_log_id"] for j in jobs],
    }


async def execute_email_delivery_recovery_sweep(
    *,
    stale_lease_seconds: int | None = None,
    batch_size: int = 25,
    max_retries: int | None = None,
    app_db_url: str | None = None,
    sa_db_url: str | None = None,
) -> dict:
    """Discover org UUIDs with recoverable email logs via taskflow_superadmin and process via taskflow_app RLS."""
    if not _is_email_pipeline_active():
        return {"skipped": "email_notifications_disabled", "discovered_orgs": 0, "dispatched_total": 0}

    settings = get_settings()
    lease_ttl = (
        stale_lease_seconds
        if stale_lease_seconds is not None
        else settings.EMAIL_PROCESSING_LEASE_SECONDS
    )
    stale_cutoff = utc_now() - timedelta(seconds=lease_ttl)
    org_ids: list[uuid.UUID] = []

    if sa_db_url:
        sa_engine = create_async_engine(sa_db_url, poolclass=NullPool)
        sa_factory = async_sessionmaker(bind=sa_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with sa_factory() as sa_session:
                org_ids = list(
                    (
                        await sa_session.execute(
                            text(
                                "SELECT organization_id "
                                "FROM public.tf_worker_pending_email_logs_orgs(:cutoff)"
                            ),
                            {"cutoff": stale_cutoff},
                        )
                    )
                    .scalars()
                    .all()
                )
        finally:
            await sa_engine.dispose()
    else:
        if not settings.SUPERADMIN_DATABASE_URL:
            raise RuntimeError(
                "SUPERADMIN_DATABASE_URL is required for email recovery org discovery"
            )
        async with superadmin_session_scope() as sa_session:
            org_ids = list(
                (
                    await sa_session.execute(
                        text(
                            "SELECT organization_id "
                            "FROM public.tf_worker_pending_email_logs_orgs(:cutoff)"
                        ),
                        {"cutoff": stale_cutoff},
                    )
                )
                .scalars()
                .all()
            )

    org_results: list[dict] = []
    for oid in org_ids:
        res = await execute_email_recovery_for_org(
            str(oid),
            batch_size=batch_size,
            lease_seconds=lease_ttl,
            max_retries=max_retries,
            database_url=app_db_url,
        )
        org_results.append(res)

    return {
        "discovered_orgs": len(org_ids),
        "recovered_stale_total": sum(r.get("recovered_stale", 0) for r in org_results),
        "dead_lettered_total": sum(r.get("dead_lettered", 0) for r in org_results),
        "dispatched_total": sum(r.get("dispatched", 0) for r in org_results),
        "results": org_results,
    }


@celery_app.task(name="taskflow.email.recover_pending")
def recover_pending_email_deliveries_task() -> dict:
    """Periodic Celery Beat task recovering stranded PENDING, retryable FAILED, and expired PROCESSING email logs."""
    return asyncio.run(execute_email_delivery_recovery_sweep())


async def dispatch_notification_email_jobs(
    jobs: list[dict], *, database_url: Optional[str] = None
) -> None:
    """Schedule notification emails onto Celery `email` queue (or execute override inline in tests)."""
    if not jobs:
        return
    override = get_email_backend_override()
    if override is not None:
        for job in jobs:
            try:
                await execute_notification_email_delivery(
                    job["organization_id"],
                    job["delivery_log_id"],
                    database_url=database_url,
                )
            except Exception as exc:
                logger.warning(
                    "Notification email test dispatch failed id=%s: %s",
                    job.get("delivery_log_id"),
                    type(exc).__name__,
                )
        return
    if get_settings().APP_ENV == "test":
        return
    for job in jobs:
        try:
            send_notification_email_task.delay(
                job["organization_id"], job["delivery_log_id"]
            )
        except Exception as exc:
            logger.warning(
                "Unable to enqueue notification email id=%s: %s",
                job.get("delivery_log_id"),
                type(exc).__name__,
            )


# --- Stage 7D: Automation Outbox Worker & Least-Privilege Recovery ---


async def execute_automation_outbox_for_org(
    organization_id: str,
    *,
    outbox_id: Optional[str] = None,
    batch_size: int = 25,
    stale_lock_seconds: Optional[int] = None,
    max_attempts: Optional[int] = None,
    database_url: str | None = None,
) -> dict:
    """Process due automation outbox events for one organization inside explicit RLS tenant context."""
    from app.modules.automation.executor import process_automation_outbox_batch

    parsed_org_id = uuid.UUID(str(organization_id))
    parsed_outbox_id = uuid.UUID(str(outbox_id)) if outbox_id else None
    settings = get_settings()
    target_url = database_url or settings.DATABASE_URL
    task_engine = create_async_engine(target_url, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with session_factory() as session:
            try:
                await set_tenant_context(session, parsed_org_id)
                res = await process_automation_outbox_batch(
                    session,
                    organization_id=parsed_org_id,
                    outbox_id=parsed_outbox_id,
                    batch_size=batch_size,
                    stale_lock_seconds=stale_lock_seconds,
                    max_attempts=max_attempts,
                )
            finally:
                if session.in_transaction():
                    await clear_tenant_context(session)
    finally:
        await task_engine.dispose()

    if res.get("has_downstream_notif"):
        dispatch_notification_outbox(parsed_org_id)
    if res.get("has_downstream_auto"):
        dispatch_automation_outbox(parsed_org_id)
    return res


async def execute_automation_recovery_sweep(
    *,
    stale_lock_seconds: Optional[int] = None,
    batch_size: int = 25,
    max_attempts: Optional[int] = None,
    app_db_url: str | None = None,
    sa_db_url: str | None = None,
) -> dict:
    """Discover pending org UUIDs safely via `taskflow_superadmin` and process under `taskflow_app` RLS."""
    settings = get_settings()
    lease_secs = (
        stale_lock_seconds
        if stale_lock_seconds is not None
        else settings.AUTOMATION_PROCESSING_LEASE_SECONDS
    )
    stale_cutoff = utc_now() - timedelta(seconds=lease_secs)
    org_ids: list[uuid.UUID] = []

    if sa_db_url:
        sa_engine = create_async_engine(sa_db_url, poolclass=NullPool)
        sa_factory = async_sessionmaker(bind=sa_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with sa_factory() as sa_session:
                org_ids = list(
                    (
                        await sa_session.execute(
                            text(
                                "SELECT organization_id "
                                "FROM public.tf_worker_pending_automation_orgs(:cutoff)"
                            ),
                            {"cutoff": stale_cutoff},
                        )
                    )
                    .scalars()
                    .all()
                )
        finally:
            await sa_engine.dispose()
    else:
        if not settings.SUPERADMIN_DATABASE_URL:
            raise RuntimeError(
                "SUPERADMIN_DATABASE_URL is required for automation recovery org discovery"
            )
        async with superadmin_session_scope() as sa_session:
            org_ids = list(
                (
                    await sa_session.execute(
                        text(
                            "SELECT organization_id "
                            "FROM public.tf_worker_pending_automation_orgs(:cutoff)"
                        ),
                        {"cutoff": stale_cutoff},
                    )
                )
                .scalars()
                .all()
            )

    org_results: list[dict] = []
    for oid in org_ids:
        res = await execute_automation_outbox_for_org(
            str(oid),
            batch_size=batch_size,
            stale_lock_seconds=lease_secs,
            max_attempts=max_attempts,
            database_url=app_db_url,
        )
        org_results.append(res)

    return {
        "discovered_orgs": len(org_ids),
        "processed_total": sum(len(r["processed_ids"]) for r in org_results),
        "executions_created": sum(r["executions_created"] for r in org_results),
        "results": org_results,
    }


@celery_app.task(
    name="taskflow.automation.process_org_outbox",
    bind=True,
    max_retries=5,
    default_retry_delay=10,
)
def process_org_automation_outbox_task(
    self, organization_id: str, outbox_id: Optional[str] = None
) -> dict:
    """Celery task dispatching pending automation outbox items for an organization."""
    try:
        return asyncio.run(
            execute_automation_outbox_for_org(organization_id, outbox_id=outbox_id)
        )
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            logger.error("Automation outbox dispatch failed permanently for org=%s: %s", organization_id, exc)
            raise
        raise self.retry(exc=exc, countdown=min(300, 10 * (2**self.request.retries)))


@celery_app.task(name="taskflow.automation.recover_outbox")
def recover_pending_automation_outbox_task() -> dict:
    """Periodic Celery Beat task recovering pending, failed, and expired automation outbox leases."""
    return asyncio.run(execute_automation_recovery_sweep())


def dispatch_automation_outbox(
    organization_id: uuid.UUID | str, outbox_id: Optional[uuid.UUID | str] = None
) -> None:
    """Best-effort enqueue onto `automation` queue; outbox table guarantees recovery on outage."""
    if get_settings().APP_ENV == "test":
        return
    try:
        process_org_automation_outbox_task.delay(
            str(organization_id),
            outbox_id=str(outbox_id) if outbox_id else None,
        )
    except Exception as exc:
        logger.warning(
            "Unable to enqueue automation outbox org=%s (persisted for recovery): %s",
            organization_id,
            type(exc).__name__,
        )
