from datetime import timedelta
import hashlib
import logging
import random
from typing import Any, Optional
import uuid
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.logging import redact_sensitive
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.database.base import utc_now
from app.integrations.email import get_email_backend_override
from app.integrations.email_templates import (
    build_notification_issue_url,
    build_notification_settings_url,
    render_notification_email,
)
from app.modules.auth.models import User
from app.modules.comments.models import CommentMention, IssueComment
from app.modules.issues.models import Issue
from app.modules.notifications.models import (
    NOTIFICATION_EVENT_TYPES,
    EmailDeliveryLog,
    Notification,
    NotificationOutbox,
    NotificationPreference,
)
from app.modules.organizations.models import OrganizationMembership
from app.modules.projects.models import Project, ProjectMembership
from app.websocket.publisher import publish_realtime_event

logger = logging.getLogger("taskflow.notifications.outbox")


def build_outbox_idempotency_key(*parts: object) -> str:
    """Build a deterministic, fixed-length-safe idempotency key from domain event attributes."""
    canonical = ":".join("none" if p is None else str(p) for p in parts)
    if len(canonical) <= 180:
        return canonical
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return f"{canonical[:147]}:{digest}"


async def enqueue_notification_outbox(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    actor_user_id: Optional[uuid.UUID],
    payload: dict[str, Any],
    idempotency_key: Optional[str] = None,
) -> NotificationOutbox:
    """Append an outbox row inside the active DB transaction so domain state and event commit atomically."""
    if event_type not in NOTIFICATION_EVENT_TYPES:
        raise ValueError(f"Unsupported notification event_type: {event_type}")
    safe_key = idempotency_key or f"{event_type}:{aggregate_type}:{aggregate_id}:{uuid.uuid4().hex}"
    row = NotificationOutbox(
        organization_id=organization_id,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        actor_user_id=actor_user_id,
        payload_json=redact_sensitive(payload),
        idempotency_key=safe_key[:180],
        status="PENDING",
        attempt_count=0,
        available_at=utc_now(),
    )
    db.add(row)
    return row


def _resolve_project_role(
    org_role: str, project: Project, pm: Optional[ProjectMembership]
) -> Optional[str]:
    if org_role == "GUEST":
        return "GUEST" if pm is not None else None
    if pm is not None:
        return pm.role
    if org_role in ("ORG_OWNER", "ORG_ADMIN"):
        return "PROJECT_ADMIN"
    if project.visibility == "ORGANIZATION":
        return "VIEWER"
    return None


def _build_safe_copy(
    *,
    event_type: str,
    actor_name: str,
    issue_key: str,
    issue_summary: str,
    payload: dict[str, Any],
) -> tuple[str, str]:
    """Produce non-PII, INTERNAL-safe notification titles and bodies without leaking raw comment text."""
    short_summary = issue_summary[:90]
    if event_type == "ISSUE_ASSIGNED":
        return (
            f"Assigned to {issue_key}",
            f"{actor_name} assigned {issue_key} ({short_summary}) to you.",
        )
    if event_type == "ISSUE_MENTIONED":
        return (
            f"Mentioned on {issue_key}",
            f"{actor_name} mentioned you in {issue_key} ({short_summary}).",
        )
    if event_type == "COMMENT_MENTIONED":
        return (
            f"Mentioned in a comment on {issue_key}",
            f"{actor_name} mentioned you in a discussion on {issue_key}.",
        )
    if event_type == "COMMENT_REPLIED":
        return (
            f"New reply on {issue_key}",
            f"{actor_name} replied to a thread on {issue_key}.",
        )
    if event_type == "COMMENT_CREATED":
        return (
            f"New comment on {issue_key}",
            f"{actor_name} commented on {issue_key}.",
        )
    if event_type == "ISSUE_STATUS_CHANGED":
        old_s = payload.get("old_status") or "previous"
        new_s = payload.get("new_status") or "updated"
        return (
            f"Status updated on {issue_key}",
            f"{actor_name} moved {issue_key} from {old_s} to {new_s}.",
        )
    if event_type == "ISSUE_PRIORITY_CHANGED":
        old_p = payload.get("old_priority") or "previous"
        new_p = payload.get("new_priority") or "updated"
        return (
            f"Priority updated on {issue_key}",
            f"{actor_name} changed {issue_key} priority from {old_p} to {new_p}.",
        )
    if event_type == "ISSUE_DUE_DATE_CHANGED":
        new_d = payload.get("new_due_date") or "cleared"
        return (
            f"Due date updated on {issue_key}",
            f"{actor_name} updated {issue_key} due date ({new_d}).",
        )
    if event_type == "AUTOMATION_ALERT":
        rule_name = str(payload.get("rule_name") or "Automation Rule")[:80]
        msg = str(payload.get("message") or f"Rule '{rule_name}' ran on {issue_key}.")[:240]
        return (f"Automation ({issue_key}): {rule_name}", msg)
    return (f"Update on {issue_key}", f"{actor_name} updated {issue_key}.")


def _is_in_app_enabled(pref: Optional[NotificationPreference], event_type: str) -> bool:
    if pref is None:
        return True
    if not pref.in_app_enabled:
        return False
    evt_cfg = (pref.preferences_json or {}).get(event_type)
    if isinstance(evt_cfg, dict) and "in_app" in evt_cfg:
        return bool(evt_cfg["in_app"])
    return True


def _is_email_enabled(pref: Optional[NotificationPreference], event_type: str) -> bool:
    if pref is None:
        return True
    if not pref.email_enabled:
        return False
    evt_cfg = (pref.preferences_json or {}).get(event_type)
    if isinstance(evt_cfg, dict) and "email" in evt_cfg:
        return bool(evt_cfg["email"])
    return True


async def _resolve_recipients_for_outbox(
    session: AsyncSession, outbox: NotificationOutbox
) -> tuple[Optional[Issue], Optional[Project], list[uuid.UUID]]:
    payload = outbox.payload_json or {}
    issue_id_raw = payload.get("issue_id") or (
        str(outbox.aggregate_id) if outbox.aggregate_type == "issue" else None
    )
    if not issue_id_raw:
        return None, None, []

    issue = (
        await session.execute(
            select(Issue).where(
                Issue.id == uuid.UUID(str(issue_id_raw)),
                Issue.organization_id == outbox.organization_id,
                Issue.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if issue is None:
        return None, None, []

    project = (
        await session.execute(
            select(Project).where(
                Project.id == issue.project_id,
                Project.organization_id == outbox.organization_id,
                Project.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if project is None:
        return issue, None, []

    candidate_ids: list[uuid.UUID] = []
    if outbox.event_type == "ISSUE_ASSIGNED":
        aid = payload.get("assignee_id")
        if aid:
            candidate_ids.append(uuid.UUID(str(aid)))
    elif outbox.event_type in {"ISSUE_MENTIONED", "COMMENT_MENTIONED"}:
        for uid in payload.get("mentioned_user_ids", []):
            candidate_ids.append(uuid.UUID(str(uid)))
    elif outbox.event_type == "COMMENT_REPLIED":
        for uid in [payload.get("parent_author_id"), issue.assignee_id, issue.reporter_id]:
            if uid:
                candidate_ids.append(uuid.UUID(str(uid)))
        # Suppress duplicate COMMENT_REPLIED if user is already mentioned in the same comment
        cid = payload.get("comment_id")
        if cid:
            mentioned_in_comment = set(
                (
                    await session.execute(
                        select(CommentMention.mentioned_user_id).where(
                            CommentMention.comment_id == uuid.UUID(str(cid))
                        )
                    )
                )
                .scalars()
                .all()
            )
            candidate_ids = [u for u in candidate_ids if u not in mentioned_in_comment]
    elif outbox.event_type == "COMMENT_CREATED":
        for uid in [issue.assignee_id, issue.reporter_id]:
            if uid:
                candidate_ids.append(uuid.UUID(str(uid)))
        cid = payload.get("comment_id")
        if cid:
            mentioned_in_comment = set(
                (
                    await session.execute(
                        select(CommentMention.mentioned_user_id).where(
                            CommentMention.comment_id == uuid.UUID(str(cid))
                        )
                    )
                )
                .scalars()
                .all()
            )
            candidate_ids = [u for u in candidate_ids if u not in mentioned_in_comment]
    elif outbox.event_type in {
        "ISSUE_STATUS_CHANGED",
        "ISSUE_PRIORITY_CHANGED",
        "ISSUE_DUE_DATE_CHANGED",
    }:
        for uid in [issue.assignee_id, issue.reporter_id]:
            if uid:
                candidate_ids.append(uuid.UUID(str(uid)))
    elif outbox.event_type == "AUTOMATION_ALERT":
        for uid in payload.get("recipient_user_ids", []):
            candidate_ids.append(uuid.UUID(str(uid)))
        # Automation notifications intentionally deliver even if actor matches rule owner when explicitly targeted
        return issue, project, list(dict.fromkeys(candidate_ids))

    # Deduplicate and exclude self-notifications for the acting user
    deduped = [
        uid
        for uid in dict.fromkeys(candidate_ids)
        if outbox.actor_user_id is None or uid != outbox.actor_user_id
    ]
    return issue, project, deduped


async def _materialize_outbox_event(
    session: AsyncSession, outbox: NotificationOutbox
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Create validated Notification + EmailDeliveryLog records inside savepoint and return post-commit jobs."""
    issue, project, raw_candidates = await _resolve_recipients_for_outbox(session, outbox)
    if issue is None or project is None or not raw_candidates:
        return [], []

    payload = outbox.payload_json or {}
    visibility = str(payload.get("visibility") or "EXTERNAL")
    comment_id_str = payload.get("comment_id")
    comment_uuid = uuid.UUID(str(comment_id_str)) if comment_id_str else None
    if comment_uuid is not None:
        comment_row = (
            await session.execute(
                select(IssueComment).where(
                    IssueComment.id == comment_uuid,
                    IssueComment.organization_id == outbox.organization_id,
                )
            )
        ).scalar_one_or_none()
        if comment_row is None or comment_row.is_deleted:
            return [], []
        visibility = comment_row.visibility

    actor_name = "System"
    if outbox.actor_user_id is not None:
        actor = (
            await session.execute(select(User.full_name).where(User.id == outbox.actor_user_id))
        ).scalar_one_or_none()
        if actor:
            actor_name = actor

    # Re-verify user active state, active org membership, project access, and visibility eligibility
    user_rows = (
        await session.execute(
            select(User, OrganizationMembership, ProjectMembership)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .outerjoin(
                ProjectMembership,
                (ProjectMembership.project_id == project.id)
                & (ProjectMembership.user_id == User.id),
            )
            .where(
                User.id.in_(raw_candidates),
                User.is_active.is_(True),
                OrganizationMembership.organization_id == outbox.organization_id,
                OrganizationMembership.status == "ACTIVE",
            )
        )
    ).all()

    eligible_ids: list[uuid.UUID] = []
    users_by_id: dict[uuid.UUID, User] = {}
    for user, om, pm in user_rows:
        role = _resolve_project_role(om.role, project, pm)
        if role is None:
            continue
        if visibility == "INTERNAL" and not project_role_has_permission(
            role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        ):
            continue
        eligible_ids.append(user.id)
        users_by_id[user.id] = user

    if not eligible_ids:
        return [], []

    prefs_by_user = {
        p.user_id: p
        for p in (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.organization_id == outbox.organization_id,
                    NotificationPreference.user_id.in_(eligible_ids),
                )
            )
        )
        .scalars()
        .all()
    }

    title, body = _build_safe_copy(
        event_type=outbox.event_type,
        actor_name=actor_name,
        issue_key=issue.issue_key,
        issue_summary=issue.summary,
        payload=payload,
    )

    settings = get_settings()
    email_pipeline_active = settings.EMAIL_NOTIFICATIONS_ENABLED or (
        get_email_backend_override() is not None
    )
    safe_ctx = {
        k: payload[k]
        for k in ("old_status", "new_status", "old_priority", "new_priority", "new_due_date")
        if k in payload
    }
    safe_ctx["actor_name"] = actor_name

    ws_envelopes: list[dict[str, Any]] = []
    email_jobs: list[dict[str, Any]] = []
    for uid in eligible_ids:
        pref = prefs_by_user.get(uid)
        notif: Optional[Notification] = None

        if _is_in_app_enabled(pref, outbox.event_type):
            existing = (
                await session.execute(
                    select(Notification).where(
                        Notification.recipient_user_id == uid,
                        Notification.idempotency_key == outbox.idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                notif = Notification(
                    organization_id=outbox.organization_id,
                    recipient_user_id=uid,
                    actor_user_id=outbox.actor_user_id,
                    event_type=outbox.event_type,
                    title=title[:200],
                    body=body[:500],
                    resource_type="comment" if comment_uuid else "issue",
                    resource_id=comment_uuid or issue.id,
                    project_id=project.id,
                    issue_id=issue.id,
                    comment_id=comment_uuid,
                    visibility=visibility,
                    is_read=False,
                    idempotency_key=outbox.idempotency_key,
                )
                session.add(notif)
                await session.flush()

                ws_envelopes.append(
                    {
                        "event_type": "NOTIFICATION_CREATED",
                        "organization_id": outbox.organization_id,
                        "recipient_user_id": uid,
                        "visibility": visibility,
                        "payload": {
                            "notification_id": str(notif.id),
                            "event_type": notif.event_type,
                            "title": notif.title,
                            "body": notif.body,
                            "resource_type": notif.resource_type,
                            "resource_id": str(notif.resource_id),
                            "project_id": str(notif.project_id),
                            "issue_id": str(notif.issue_id),
                            "comment_id": str(notif.comment_id) if notif.comment_id else None,
                            "visibility": visibility,
                            "is_read": False,
                            "created_at": notif.created_at.isoformat(),
                        },
                    }
                )
            else:
                notif = existing

        # Schedule outbound email delivery cleanly & idempotently when user preference + config allow
        if email_pipeline_active and _is_email_enabled(pref, outbox.event_type):
            rcpt_user = users_by_id.get(uid)
            if rcpt_user is not None and rcpt_user.email:
                email_idem = build_outbox_idempotency_key(
                    "notif-email", outbox.idempotency_key, uid
                )
                existing_log = (
                    await session.execute(
                        select(EmailDeliveryLog.id).where(
                            EmailDeliveryLog.idempotency_key == email_idem
                        )
                    )
                ).scalar_one_or_none()
                if existing_log is None:
                    issue_url = build_notification_issue_url(
                        app_base_url=settings.APP_BASE_URL,
                        project_id=str(project.id),
                        issue_id=str(issue.id),
                    )
                    settings_url = build_notification_settings_url(app_base_url=settings.APP_BASE_URL)
                    subj, _, _ = render_notification_email(
                        event_type=outbox.event_type,
                        recipient_name=rcpt_user.full_name,
                        actor_name=actor_name,
                        project_name=project.name,
                        issue_key=issue.issue_key,
                        issue_summary=issue.summary,
                        issue_url=issue_url,
                        settings_url=settings_url,
                        visibility=visibility,
                        context=safe_ctx,
                    )
                    log_row = EmailDeliveryLog(
                        organization_id=outbox.organization_id,
                        recipient_user_id=uid,
                        notification_id=notif.id if notif else None,
                        actor_user_id=outbox.actor_user_id,
                        project_id=project.id,
                        issue_id=issue.id,
                        comment_id=comment_uuid,
                        visibility=visibility,
                        email_type=outbox.event_type,
                        recipient_email=rcpt_user.email,
                        subject=subj[:255],
                        payload_context_json=safe_ctx,
                        status="PENDING",
                        attempts=0,
                        idempotency_key=email_idem,
                        available_at=utc_now(),
                        locked_at=None,
                    )
                    session.add(log_row)
                    await session.flush()
                    email_jobs.append(
                        {
                            "organization_id": str(outbox.organization_id),
                            "delivery_log_id": str(log_row.id),
                        }
                    )
    return ws_envelopes, email_jobs


async def process_outbox_batch_in_session(
    session: AsyncSession,
    org_id: uuid.UUID,
    *,
    outbox_id: Optional[uuid.UUID] = None,
    batch_size: int = 25,
    stale_lock_seconds: int = 300,
    max_attempts: int = 5,
    simulate_failure: bool = False,
    database_url: Optional[str] = None,
) -> dict[str, Any]:
    """Claim pending/recoverable outbox rows safely with FOR UPDATE SKIP LOCKED and generate notifications."""
    now = utc_now()
    stale_cutoff = now - timedelta(seconds=stale_lock_seconds)

    # 1. Recover stale PROCESSING rows after worker crash (skip locked so concurrent sweeps never race)
    stale_stmt = select(NotificationOutbox).where(
        NotificationOutbox.organization_id == org_id,
        NotificationOutbox.status == "PROCESSING",
        or_(
            NotificationOutbox.locked_at.is_(None),
            NotificationOutbox.locked_at < stale_cutoff,
        ),
    )
    if session.bind and session.bind.dialect.name == "postgresql":
        stale_stmt = stale_stmt.with_for_update(skip_locked=True)
    stale_rows = (await session.execute(stale_stmt)).scalars().all()
    recovered_count = 0
    for sr in stale_rows:
        recovered_count += 1
        sr.locked_at = None
        if sr.attempt_count >= max_attempts:
            sr.status = "DEAD_LETTER"
            sr.last_error = "Worker lock timed out after max attempts"
        else:
            sr.status = "PENDING"
            sr.available_at = now
            sr.last_error = "Recovered from stale worker lock"

    # 2. Claim due PENDING / FAILED rows cleanly
    stmt = select(NotificationOutbox).where(
        NotificationOutbox.organization_id == org_id,
        or_(
            NotificationOutbox.status == "PENDING",
            NotificationOutbox.status == "FAILED",
        ),
        NotificationOutbox.available_at <= now,
    )
    if outbox_id is not None:
        stmt = stmt.where(NotificationOutbox.id == outbox_id)
    stmt = stmt.order_by(NotificationOutbox.available_at.asc(), NotificationOutbox.created_at.asc()).limit(batch_size)
    if session.bind and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    claimed = (await session.execute(stmt)).scalars().all()
    for row in claimed:
        row.status = "PROCESSING"
        row.locked_at = now
        row.attempt_count += 1
    await session.flush()

    processed_ids: list[str] = []
    failed_ids: list[str] = []
    dead_letter_ids: list[str] = []
    notifications_created = 0
    pending_ws: list[dict[str, Any]] = []
    pending_emails: list[dict[str, Any]] = []

    for row in claimed:
        try:
            async with session.begin_nested():
                if simulate_failure:
                    raise RuntimeError("Simulated notification processor failure")
                envelopes, email_jobs = await _materialize_outbox_event(session, row)
            row.status = "PROCESSED"
            row.processed_at = utc_now()
            row.locked_at = None
            row.last_error = None
            processed_ids.append(str(row.id))
            notifications_created += len(envelopes)
            pending_ws.extend(envelopes)
            pending_emails.extend(email_jobs)
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {str(exc)}"[:400]
            row.locked_at = None
            row.last_error = err_msg
            if row.attempt_count >= max_attempts:
                row.status = "DEAD_LETTER"
                dead_letter_ids.append(str(row.id))
            else:
                row.status = "FAILED"
                backoff_sec = min(600.0, float(2**row.attempt_count) + random.uniform(0.1, 1.5))
                row.available_at = utc_now() + timedelta(seconds=backoff_sec)
                failed_ids.append(str(row.id))

    await session.commit()

    # Fan out private WS notifications and schedule outbound emails only AFTER DB commit
    for env in pending_ws:
        try:
            await publish_realtime_event(
                event_type=env["event_type"],
                organization_id=env["organization_id"],
                recipient_user_id=env["recipient_user_id"],
                visibility=env["visibility"],
                payload=env["payload"],
            )
        except Exception:
            logger.warning("Failed pushing notification WS event for %s", env["recipient_user_id"])

    if pending_emails:
        from app.workers.tasks import dispatch_notification_email_jobs

        await dispatch_notification_email_jobs(pending_emails, database_url=database_url)

    return {
        "organization_id": str(org_id),
        "recovered_stale": recovered_count,
        "claimed": len(claimed),
        "processed_ids": processed_ids,
        "failed_ids": failed_ids,
        "dead_letter_ids": dead_letter_ids,
        "notifications_created": notifications_created,
        "email_jobs_scheduled": len(pending_emails),
    }
