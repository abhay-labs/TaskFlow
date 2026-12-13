from datetime import timedelta
import logging
import random
import time
from typing import Any, Optional
import uuid
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.config import get_settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError
from app.core.logging import redact_sensitive
from app.database.base import utc_now
from app.database.redis import get_redis
from app.database.session import set_tenant_context
from app.modules.auth.models import User
from app.modules.automation.dsl import evaluate_condition_ast, render_safe_template
from app.modules.automation.models import (
    AutomationExecution,
    AutomationOutbox,
    AutomationRule,
)
from app.modules.automation.outbox import (
    AutomationChainContext,
    build_automation_idempotency_key,
    enqueue_automation_outbox,
)
from app.modules.comments.models import IssueComment
from app.modules.issues.history import record_issue_history
from app.modules.issues.models import Issue, IssueLabel
from app.modules.issues.resolution import sync_issue_resolved_at
from app.modules.notifications.audit import record_audit_event
from app.modules.notifications.outbox import (
    build_outbox_idempotency_key,
    enqueue_notification_outbox,
)
from app.modules.organizations.models import OrganizationMembership
from app.modules.projects.models import Label, Project, ProjectMembership
from app.modules.reports.cache import ReportsCache
from app.modules.workflows.models import Workflow, WorkflowStatus
from app.modules.workflows.service import WorkflowService
from app.websocket.publisher import publish_realtime_event

logger = logging.getLogger("taskflow.automation.executor")

CIRCUIT_BREAKER_THRESHOLD = 5


def _is_duplicate_execution_integrity_error(exc: IntegrityError) -> bool:
    """Detect conflicts specifically on uq_automation_exec_org_rule_event without hiding other DB errors."""
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint == "uq_automation_exec_org_rule_event":
        return True
    msg = f"{orig or ''} {exc}".lower()
    return "uq_automation_exec_org_rule_event" in msg or (
        "duplicate key" in msg and "automation_executions" in msg
    )


async def _check_rate_limits(
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    rule_id: uuid.UUID,
    issue_id: Optional[uuid.UUID],
    redis_client: Optional[aioredis.Redis] = None,
) -> Optional[str]:
    """Return error_code string if rate limit exceeded; None when within limits."""
    settings = get_settings()
    try:
        client = redis_client or await get_redis()
        proj_key = f"taskflow:auto:rl:proj:{organization_id}:{project_id}"
        p_cnt = await client.incr(proj_key)
        if p_cnt == 1:
            await client.expire(proj_key, 60)
        if p_cnt > settings.AUTOMATION_PROJECT_RATE_LIMIT_PER_MIN:
            return "project_rate_limit_exceeded"

        if issue_id is not None:
            iss_key = f"taskflow:auto:rl:rule_issue:{rule_id}:{issue_id}"
            i_cnt = await client.incr(iss_key)
            if i_cnt == 1:
                await client.expire(iss_key, 600)
            if i_cnt > settings.AUTOMATION_ISSUE_WINDOW_LIMIT:
                return "issue_rule_rate_limit_exceeded"
    except Exception as exc:
        logger.debug("Automation rate limit Redis check skipped: %s", type(exc).__name__)
    return None


async def _resolve_issue_status_category(
    db: AsyncSession, project_id: uuid.UUID, issue: Issue
) -> str:
    if issue.status_id is not None:
        cat = (
            await db.execute(
                select(WorkflowStatus.category).where(WorkflowStatus.id == issue.status_id)
            )
        ).scalar_one_or_none()
        if cat:
            return str(cat)
    cat = (
        await db.execute(
            select(WorkflowStatus.category)
            .join(Workflow, Workflow.id == WorkflowStatus.workflow_id)
            .where(
                Workflow.project_id == project_id,
                WorkflowStatus.status_key == issue.status,
            )
            .order_by(Workflow.is_default.desc())
        )
    ).scalar_one_or_none()
    return str(cat or "TO_DO")


async def _build_eval_context(
    db: AsyncSession, outbox: AutomationOutbox, issue: Issue
) -> dict[str, Any]:
    payload = dict(outbox.payload_json or {})
    label_rows = (
        await db.execute(
            select(Label.name)
            .join(IssueLabel, IssueLabel.label_id == Label.id)
            .where(IssueLabel.issue_id == issue.id)
        )
    ).scalars().all()
    cat = await _resolve_issue_status_category(db, issue.project_id, issue)
    return {
        "issue_type": issue.issue_type,
        "priority": issue.priority,
        "status_key": issue.status,
        "status_category": cat,
        "assignee_id": str(issue.assignee_id) if issue.assignee_id else None,
        "reporter_id": str(issue.reporter_id),
        "story_points": issue.story_points,
        "due_date": issue.due_date.isoformat() if issue.due_date else None,
        "labels": [str(n) for n in label_rows],
        "comment_visibility": payload.get("comment_visibility"),
        "old_status_key": payload.get("old_status"),
        "new_status_key": payload.get("new_status"),
        "old_priority": payload.get("old_priority"),
        "new_priority": payload.get("new_priority"),
        "_changed": payload.get("changed") or {},
    }


async def _validate_active_project_assignee(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project: Project,
    user_id: uuid.UUID,
) -> User:
    user = (
        await db.execute(
            select(User).where(User.id == user_id, User.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if user is None:
        raise AppError("Target assignee user not found or inactive", code="invalid_assignee")

    om = (
        await db.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()
    if om is None or om.role == "GUEST":
        # Check explicit project membership (note: guests cannot be assigned issues by policy or require project membership)
        pm = (
            await db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project.id,
                    ProjectMembership.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if om is None or pm is None:
            raise AppError(
                "Assignee is not an active member with access to this project",
                code="assignee_project_access_denied",
            )
    elif project.visibility == "PRIVATE" and om.role not in {"ORG_OWNER", "ORG_ADMIN"}:
        pm = (
            await db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project.id,
                    ProjectMembership.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if pm is None:
            raise AppError(
                "Assignee does not have membership in this private project",
                code="assignee_project_access_denied",
            )
    return user


async def _resolve_notification_recipients(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project: Project,
    issue: Issue,
    recipient_mode: str,
    explicit_user_id: Optional[uuid.UUID],
    visibility: str,
) -> list[uuid.UUID]:
    candidates: list[uuid.UUID] = []
    if recipient_mode == "ASSIGNEE" and issue.assignee_id:
        candidates = [issue.assignee_id]
    elif recipient_mode == "REPORTER":
        candidates = [issue.reporter_id]
    elif recipient_mode == "USER" and explicit_user_id:
        candidates = [explicit_user_id]
    elif recipient_mode == "PROJECT_ADMINS":
        pm_admins = (
            await db.execute(
                select(ProjectMembership.user_id).where(
                    ProjectMembership.project_id == project.id,
                    ProjectMembership.role.in_(["PROJECT_ADMIN", "PROJECT_LEAD"]),
                )
            )
        ).scalars().all()
        org_admins = (
            await db.execute(
                select(OrganizationMembership.user_id).where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.status == "ACTIVE",
                    OrganizationMembership.role.in_(["ORG_OWNER", "ORG_ADMIN"]),
                )
            )
        ).scalars().all()
        candidates = list(dict.fromkeys([*pm_admins, *org_admins]))

    if not candidates:
        return []

    # Filter strictly by active org membership, project access, and GUEST internal isolation
    valid: list[uuid.UUID] = []
    for uid in candidates:
        om = (
            await db.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.user_id == uid,
                    OrganizationMembership.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if om is None:
            continue
        if om.role == "GUEST":
            if visibility == "INTERNAL":
                continue
            pm = (
                await db.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == project.id,
                        ProjectMembership.user_id == uid,
                    )
                )
            ).scalar_one_or_none()
            if pm is None:
                continue
        elif project.visibility == "PRIVATE" and om.role not in {"ORG_OWNER", "ORG_ADMIN"}:
            pm = (
                await db.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == project.id,
                        ProjectMembership.user_id == uid,
                    )
                )
            ).scalar_one_or_none()
            if pm is None:
                continue
        valid.append(uid)
    return valid


async def _execute_rule_actions(
    db: AsyncSession,
    *,
    rule: AutomationRule,
    outbox: AutomationOutbox,
    project: Project,
    issue: Issue,
) -> tuple[list[dict[str, Any]], bool, list[dict[str, Any]]]:
    """Execute rule actions inside active savepoint; return (action_summaries, enqueued_notif_outbox, realtime_events)."""
    actor_id = rule.created_by_id or outbox.actor_user_id or issue.reporter_id
    next_chain = AutomationChainContext(
        correlation_id=outbox.correlation_id,
        causation_id=outbox.id,
        depth=outbox.depth + 1,
        visited_rule_ids=(*tuple(outbox.visited_rule_ids_json or []), str(rule.id)),
        source_type="AUTOMATION",
    )
    payload = dict(outbox.payload_json or {})
    trigger_comment_vis = payload.get("comment_visibility")

    summaries: list[dict[str, Any]] = []
    rt_events: list[dict[str, Any]] = []
    enqueued_notif = False
    issue_changed = False

    def _template_ctx() -> dict[str, Optional[str]]:
        return {
            "key": issue.issue_key,
            "summary": issue.summary,
            "priority": issue.priority,
            "status": issue.status,
            "issue_type": issue.issue_type,
        }

    for action in rule.actions_json or []:
        atype = action.get("type")
        if atype == "UPDATE_FIELDS":
            changed_fields: list[str] = []
            if action.get("priority") and action["priority"] != issue.priority:
                old_p = issue.priority
                new_p = action["priority"]
                issue.priority = new_p
                issue_changed = True
                changed_fields.append("priority")
                await record_issue_history(
                    db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    issue_id=issue.id,
                    actor_id=actor_id,
                    event_type="PRIORITY_CHANGED",
                    field_name="priority",
                    old_value=old_p,
                    new_value=new_p,
                    metadata={"automation_rule_id": str(rule.id), "correlation_id": str(outbox.correlation_id)},
                )
                await enqueue_notification_outbox(
                    db,
                    organization_id=issue.organization_id,
                    event_type="ISSUE_PRIORITY_CHANGED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "old_priority": old_p,
                        "new_priority": new_p,
                        "visibility": "EXTERNAL",
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "AUTO_PRIO", rule.id, outbox.id, issue.id, new_p
                    ),
                )
                enqueued_notif = True
                await enqueue_automation_outbox(
                    db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    event_type="ISSUE_PRIORITY_CHANGED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={
                        "issue_id": str(issue.id),
                        "old_priority": old_p,
                        "new_priority": new_p,
                    },
                    idempotency_key=build_automation_idempotency_key(
                        "ISSUE_PRIORITY_CHANGED", rule.id, outbox.id, issue.id, new_p
                    ),
                    chain_ctx=next_chain,
                )

            if "story_points" in action and action["story_points"] is not None:
                sp = float(action["story_points"])
                if issue.story_points != sp:
                    await record_issue_history(
                        db,
                        organization_id=issue.organization_id,
                        project_id=issue.project_id,
                        issue_id=issue.id,
                        actor_id=actor_id,
                        event_type="ESTIMATE_CHANGED",
                        field_name="story_points",
                        old_value=str(issue.story_points) if issue.story_points is not None else None,
                        new_value=str(sp),
                        metadata={"automation_rule_id": str(rule.id)},
                    )
                    issue.story_points = sp
                    issue_changed = True
                    changed_fields.append("story_points")

            target_due = None
            if action.get("due_date"):
                from datetime import date as date_cls

                target_due = date_cls.fromisoformat(str(action["due_date"]))
            elif action.get("due_in_days") is not None:
                target_due = utc_now().date() + timedelta(days=int(action["due_in_days"]))
            if target_due is not None and issue.due_date != target_due:
                old_due = issue.due_date
                issue.due_date = target_due
                issue_changed = True
                changed_fields.append("due_date")
                await record_issue_history(
                    db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    issue_id=issue.id,
                    actor_id=actor_id,
                    event_type="DUE_DATE_CHANGED",
                    field_name="due_date",
                    old_value=old_due.isoformat() if old_due else None,
                    new_value=target_due.isoformat(),
                    metadata={"automation_rule_id": str(rule.id)},
                )
                await enqueue_automation_outbox(
                    db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    event_type="ISSUE_DUE_DATE_CHANGED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={"issue_id": str(issue.id)},
                    idempotency_key=build_automation_idempotency_key(
                        "ISSUE_DUE_DATE_CHANGED", rule.id, outbox.id, issue.id, target_due.isoformat()
                    ),
                    chain_ctx=next_chain,
                )

            # Labels add / remove (validated strictly against project labels)
            add_lbls = [uuid.UUID(str(x)) for x in (action.get("add_label_ids") or [])]
            rem_lbls = {uuid.UUID(str(x)) for x in (action.get("remove_label_ids") or [])}
            if add_lbls or rem_lbls:
                existing_links = list(
                    (
                        await db.execute(
                            select(IssueLabel).where(IssueLabel.issue_id == issue.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                existing_ids = {el.label_id for el in existing_links}
                if add_lbls:
                    valid_lbls = set(
                        (
                            await db.execute(
                                select(Label.id).where(
                                    Label.project_id == project.id,
                                    Label.id.in_(add_lbls),
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if len(valid_lbls) != len(set(add_lbls)):
                        raise AppError("Rule references a label outside this project", code="invalid_project_label")
                    for lid in add_lbls:
                        if lid not in existing_ids:
                            db.add(
                                IssueLabel(
                                    organization_id=issue.organization_id,
                                    issue_id=issue.id,
                                    label_id=lid,
                                )
                            )
                            existing_ids.add(lid)
                            issue_changed = True
                            changed_fields.append("labels")
                if rem_lbls:
                    for link in existing_links:
                        if link.label_id in rem_lbls:
                            await db.delete(link)
                            issue_changed = True
                            changed_fields.append("labels")

            if issue_changed:
                issue.version += 1
                issue.updated_by_id = actor_id
                await db.flush()
                rt_events.append(
                    {
                        "event_type": "ISSUE_UPDATED",
                        "organization_id": issue.organization_id,
                        "project_id": issue.project_id,
                        "visibility": "EXTERNAL",
                        "payload": {
                            "issue_id": str(issue.id),
                            "issue_key": issue.issue_key,
                            "status": issue.status,
                            "version": issue.version,
                        },
                    }
                )
                if any(f in changed_fields for f in ("story_points", "labels")):
                    await enqueue_automation_outbox(
                        db,
                        organization_id=issue.organization_id,
                        project_id=issue.project_id,
                        event_type="ISSUE_UPDATED",
                        aggregate_type="issue",
                        aggregate_id=issue.id,
                        actor_user_id=actor_id,
                        payload={"issue_id": str(issue.id), "changed_fields": changed_fields},
                        idempotency_key=build_automation_idempotency_key(
                            "ISSUE_UPDATED", rule.id, outbox.id, issue.id, issue.version
                        ),
                        chain_ctx=next_chain,
                    )
            summaries.append(
                {
                    "type": atype,
                    "status": "APPLIED" if changed_fields else "NOOP",
                    "changed_fields": list(dict.fromkeys(changed_fields)),
                }
            )

        elif atype == "CHANGE_STATUS":
            target_key = action.get("target_status_key")
            target_id = uuid.UUID(str(action["target_status_id"])) if action.get("target_status_id") else None
            _from_st, to_st = await WorkflowService(db).validate_and_resolve_transition(
                project=project,
                issue=issue,
                effective_role="PROJECT_ADMIN",
                actor_id=actor_id,
                target_status_key=target_key,
                target_status_id=target_id,
            )
            if issue.status_id == to_st.id and issue.status == to_st.status_key:
                summaries.append({"type": atype, "status": "NOOP", "target": to_st.status_key})
                continue

            old_s = issue.status
            issue.status = to_st.status_key
            issue.status_id = to_st.id
            sync_issue_resolved_at(issue, target_category=to_st.category)
            issue.version += 1
            issue.updated_by_id = actor_id
            await db.flush()
            await record_issue_history(
                db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=actor_id,
                event_type="STATUS_CHANGED",
                field_name="status",
                old_value=old_s,
                new_value=to_st.status_key,
                metadata={"automation_rule_id": str(rule.id), "correlation_id": str(outbox.correlation_id)},
            )
            await enqueue_notification_outbox(
                db,
                organization_id=issue.organization_id,
                event_type="ISSUE_STATUS_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "old_status": old_s,
                    "new_status": to_st.status_key,
                    "visibility": "EXTERNAL",
                },
                idempotency_key=build_outbox_idempotency_key(
                    "AUTO_STATUS", rule.id, outbox.id, issue.id, to_st.status_key
                ),
            )
            enqueued_notif = True
            await enqueue_automation_outbox(
                db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_STATUS_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "issue_id": str(issue.id),
                    "old_status": old_s,
                    "new_status": to_st.status_key,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_STATUS_CHANGED", rule.id, outbox.id, issue.id, to_st.status_key
                ),
                chain_ctx=next_chain,
            )
            summaries.append({"type": atype, "status": "APPLIED", "old": old_s, "new": to_st.status_key})
            rt_events.append(
                {
                    "event_type": "ISSUE_STATUS_CHANGED",
                    "organization_id": issue.organization_id,
                    "project_id": issue.project_id,
                    "visibility": "EXTERNAL",
                    "payload": {
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "status": issue.status,
                        "version": issue.version,
                    },
                }
            )

        elif atype == "ASSIGN_ISSUE":
            mode = action.get("mode", "USER")
            target_uid: Optional[uuid.UUID] = None
            if mode == "REPORTER":
                target_uid = issue.reporter_id
            elif mode == "USER":
                target_uid = uuid.UUID(str(action["assignee_id"]))
            if target_uid is not None:
                await _validate_active_project_assignee(
                    db,
                    organization_id=issue.organization_id,
                    project=project,
                    user_id=target_uid,
                )
            if issue.assignee_id == target_uid:
                summaries.append({"type": atype, "status": "NOOP", "assignee_id": str(target_uid) if target_uid else None})
                continue

            old_a = issue.assignee_id
            issue.assignee_id = target_uid
            issue.version += 1
            issue.updated_by_id = actor_id
            await db.flush()
            await record_issue_history(
                db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=actor_id,
                event_type="ASSIGNEE_CHANGED",
                field_name="assignee_id",
                old_value=str(old_a) if old_a else None,
                new_value=str(target_uid) if target_uid else None,
                metadata={"automation_rule_id": str(rule.id), "correlation_id": str(outbox.correlation_id)},
            )
            if target_uid is not None:
                await enqueue_notification_outbox(
                    db,
                    organization_id=issue.organization_id,
                    event_type="ISSUE_ASSIGNED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "assignee_id": str(target_uid),
                        "visibility": "EXTERNAL",
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "AUTO_ASSIGN", rule.id, outbox.id, issue.id, target_uid
                    ),
                )
                enqueued_notif = True
            await enqueue_automation_outbox(
                db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_ASSIGNED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={"issue_id": str(issue.id), "assignee_id": str(target_uid) if target_uid else None},
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_ASSIGNED", rule.id, outbox.id, issue.id, target_uid
                ),
                chain_ctx=next_chain,
            )
            summaries.append({"type": atype, "status": "APPLIED", "assignee_id": str(target_uid) if target_uid else None})
            rt_events.append(
                {
                    "event_type": "ISSUE_ASSIGNED",
                    "organization_id": issue.organization_id,
                    "project_id": issue.project_id,
                    "visibility": "EXTERNAL",
                    "payload": {
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "assignee_id": str(target_uid) if target_uid else None,
                    },
                }
            )

        elif atype == "ADD_COMMENT":
            vis = str(action.get("visibility") or "INTERNAL")
            if trigger_comment_vis == "INTERNAL" and vis == "EXTERNAL":
                raise ForbiddenError(
                    "Rules triggered by INTERNAL comments cannot publish EXTERNAL comments",
                    code="internal_comment_leak_blocked",
                )
            body = render_safe_template(str(action.get("content") or ""), _template_ctx()).strip()
            if not body:
                summaries.append({"type": atype, "status": "NOOP"})
                continue
            comment = IssueComment(
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                author_id=actor_id,
                parent_comment_id=None,
                thread_depth=0,
                content=body,
                visibility=vis,
            )
            db.add(comment)
            await db.flush()
            await record_issue_history(
                db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=actor_id,
                event_type="COMMENT_CREATED",
                field_name="comment",
                new_value=vis,
                visibility=vis,
                metadata={"comment_id": str(comment.id), "automation_rule_id": str(rule.id)},
            )
            await enqueue_notification_outbox(
                db,
                organization_id=issue.organization_id,
                event_type="COMMENT_CREATED",
                aggregate_type="issue_comment",
                aggregate_id=comment.id,
                actor_user_id=actor_id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "comment_id": str(comment.id),
                    "visibility": vis,
                },
                idempotency_key=build_outbox_idempotency_key(
                    "AUTO_COMMENT", rule.id, outbox.id, comment.id
                ),
            )
            enqueued_notif = True
            await enqueue_automation_outbox(
                db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="COMMENT_CREATED",
                aggregate_type="issue_comment",
                aggregate_id=comment.id,
                actor_user_id=actor_id,
                payload={
                    "issue_id": str(issue.id),
                    "comment_id": str(comment.id),
                    "comment_visibility": vis,
                },
                idempotency_key=build_automation_idempotency_key(
                    "COMMENT_CREATED", rule.id, outbox.id, comment.id
                ),
                chain_ctx=next_chain,
            )
            summaries.append({"type": atype, "status": "APPLIED", "comment_id": str(comment.id), "visibility": vis})
            rt_events.append(
                {
                    "event_type": "COMMENT_CREATED",
                    "organization_id": issue.organization_id,
                    "project_id": issue.project_id,
                    "visibility": vis,
                    "payload": {
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "comment_id": str(comment.id),
                        "visibility": vis,
                    },
                }
            )

        elif atype == "SEND_NOTIFICATION":
            vis = str(action.get("visibility") or "INTERNAL")
            if trigger_comment_vis == "INTERNAL":
                vis = "INTERNAL"
            mode = str(action.get("recipient_mode") or "ASSIGNEE")
            explicit_uid = uuid.UUID(str(action["user_id"])) if action.get("user_id") else None
            rcpts = await _resolve_notification_recipients(
                db,
                organization_id=issue.organization_id,
                project=project,
                issue=issue,
                recipient_mode=mode,
                explicit_user_id=explicit_uid,
                visibility=vis,
            )
            if not rcpts:
                summaries.append({"type": atype, "status": "NOOP", "reason": "no_eligible_recipients"})
                continue
            rendered_msg = render_safe_template(str(action.get("message") or ""), _template_ctx()).strip()
            await enqueue_notification_outbox(
                db,
                organization_id=issue.organization_id,
                event_type="AUTOMATION_ALERT",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "rule_name": rule.name,
                    "message": rendered_msg,
                    "recipient_user_ids": [str(u) for u in rcpts],
                    "visibility": vis,
                },
                idempotency_key=build_outbox_idempotency_key(
                    "AUTO_NOTIFY", rule.id, outbox.id, issue.id
                ),
            )
            enqueued_notif = True
            summaries.append({"type": atype, "status": "APPLIED", "recipient_count": len(rcpts)})

    return summaries, enqueued_notif, rt_events


async def _handle_outbox_retry_or_dead_letter(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    ev_id: uuid.UUID,
    project_uuid: Optional[uuid.UUID],
    issue_uuid: Optional[uuid.UUID],
    last_attempted_rule_id: Optional[uuid.UUID],
    retries_limit: int,
    error_code: str,
    exc: Exception,
    failed_ids: list[str],
    dead_letter_ids: list[str],
) -> None:
    """Roll back failed automation work, restore tenant RLS context, and record retry backoff or DEAD_LETTER."""
    await db.rollback()
    await set_tenant_context(db, organization_id)
    refetched = (
        await db.execute(
            select(AutomationOutbox).where(
                AutomationOutbox.id == ev_id,
                AutomationOutbox.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if refetched is None:
        return

    if refetched.attempt_count >= retries_limit:
        refetched.status = "DEAD_LETTER"
        dead_letter_ids.append(str(ev_id))
        if last_attempted_rule_id is not None and project_uuid is not None and issue_uuid is not None:
            db.add(
                AutomationExecution(
                    organization_id=organization_id,
                    project_id=project_uuid,
                    rule_id=last_attempted_rule_id,
                    outbox_event_id=refetched.id,
                    issue_id=issue_uuid,
                    correlation_id=refetched.correlation_id,
                    depth=refetched.depth,
                    status="DEAD_LETTER",
                    attempt_count=refetched.attempt_count,
                    duration_ms=0,
                    actions_summary_json=[],
                    error_code=error_code,
                    error_message=f"{type(exc).__name__}: {str(exc)[:400]}",
                )
            )
    else:
        refetched.status = "FAILED"
        backoff_s = min(
            300,
            int(10 * (2 ** max(0, refetched.attempt_count - 1)) + random.uniform(0.5, 2.5)),
        )
        refetched.available_at = utc_now() + timedelta(seconds=backoff_s)
        failed_ids.append(str(ev_id))
    refetched.locked_at = None
    refetched.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
    await db.commit()


async def process_automation_outbox_batch(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    outbox_id: Optional[uuid.UUID] = None,
    batch_size: int = 25,
    stale_lock_seconds: Optional[int] = None,
    max_attempts: Optional[int] = None,
    redis_client: Optional[aioredis.Redis] = None,
) -> dict[str, Any]:
    """Claim due automation outbox events for one org under RLS and execute matching rules safely."""
    settings = get_settings()
    lease_secs = stale_lock_seconds if stale_lock_seconds is not None else settings.AUTOMATION_PROCESSING_LEASE_SECONDS
    retries_limit = max_attempts if max_attempts is not None else settings.AUTOMATION_MAX_RETRIES
    now = utc_now()
    stale_cutoff = now - timedelta(seconds=lease_secs)

    stmt = select(AutomationOutbox).where(AutomationOutbox.organization_id == organization_id)
    if outbox_id is not None:
        stmt = stmt.where(AutomationOutbox.id == outbox_id)
    stmt = stmt.where(
        ((AutomationOutbox.status.in_(["PENDING", "FAILED"])) & (AutomationOutbox.available_at <= now))
        | (
            (AutomationOutbox.status == "PROCESSING")
            & ((AutomationOutbox.locked_at.is_(None)) | (AutomationOutbox.locked_at < stale_cutoff))
        )
    )
    stmt = stmt.order_by(AutomationOutbox.created_at.asc()).limit(batch_size)
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    claimed_rows = list((await db.execute(stmt)).scalars().all())
    claimed_ids: list[uuid.UUID] = []
    for row in claimed_rows:
        row.status = "PROCESSING"
        row.locked_at = now
        row.attempt_count += 1
        claimed_ids.append(row.id)
    await db.commit()

    processed_ids: list[str] = []
    executions_created = 0
    failed_ids: list[str] = []
    dead_letter_ids: list[str] = []
    has_downstream_auto = False
    has_downstream_notif = False

    for ev_id in claimed_ids:
        await set_tenant_context(db, organization_id)
        event_row = (
            await db.execute(
                select(AutomationOutbox).where(
                    AutomationOutbox.id == ev_id,
                    AutomationOutbox.organization_id == organization_id,
                )
            )
        ).scalar_one_or_none()
        if event_row is None:
            continue

        payload = dict(event_row.payload_json or {})
        target_rule_id_raw = payload.get("target_rule_id")
        target_rule_id = uuid.UUID(str(target_rule_id_raw)) if target_rule_id_raw else None

        issue_id_raw = payload.get("issue_id") or (
            str(event_row.aggregate_id) if event_row.aggregate_type == "issue" else None
        )
        issue_uuid = uuid.UUID(str(issue_id_raw)) if issue_id_raw else None
        issue: Optional[Issue] = None
        project: Optional[Project] = None

        if issue_uuid is not None:
            issue = (
                await db.execute(
                    select(Issue).where(
                        Issue.id == issue_uuid,
                        Issue.organization_id == organization_id,
                        Issue.deleted_at.is_(None),
                        Issue.is_archived.is_(False),
                    )
                )
            ).scalar_one_or_none()
            if issue is not None:
                project = (
                    await db.execute(
                        select(Project).where(
                            Project.id == issue.project_id,
                            Project.organization_id == organization_id,
                            Project.deleted_at.is_(None),
                            Project.is_archived.is_(False),
                        )
                    )
                ).scalar_one_or_none()

        if issue is None or project is None:
            event_row.status = "PROCESSED"
            event_row.locked_at = None
            event_row.processed_at = utc_now()
            await db.commit()
            processed_ids.append(str(ev_id))
            continue

        project_uuid = project.id
        issue_uuid = issue.id

        # Discover matching rules
        rule_stmt = (
            select(AutomationRule)
            .where(
                AutomationRule.organization_id == organization_id,
                AutomationRule.trigger_event == event_row.event_type,
                AutomationRule.is_enabled.is_(True),
                (AutomationRule.project_id.is_(None) | (AutomationRule.project_id == project_uuid)),
            )
            .order_by(AutomationRule.priority_order.asc(), AutomationRule.created_at.asc())
        )
        if target_rule_id is not None:
            rule_stmt = rule_stmt.where(AutomationRule.id == target_rule_id)

        rules = list((await db.execute(rule_stmt)).scalars().all())
        visited_set = set(str(r) for r in (event_row.visited_rule_ids_json or []))
        trigger_comment_vis = payload.get("comment_visibility")
        pending_rt_events: list[dict[str, Any]] = []
        last_attempted_rule_id: Optional[uuid.UUID] = None
        mutated_project = False

        try:
            for rule in rules:
                t0 = time.monotonic()
                # Check idempotency if already recorded for (rule, outbox_event)
                already = (
                    await db.execute(
                        select(AutomationExecution.id).where(
                            AutomationExecution.organization_id == organization_id,
                            AutomationExecution.rule_id == rule.id,
                            AutomationExecution.outbox_event_id == event_row.id,
                        )
                    )
                ).scalar_one_or_none()
                if already is not None:
                    continue

                if event_row.event_type == "COMMENT_CREATED" and trigger_comment_vis == "INTERNAL" and rule.execution_scope == "EXTERNAL_ONLY":
                    continue

                # 1. Recursion depth limit check
                if event_row.depth >= settings.AUTOMATION_MAX_DEPTH:
                    db.add(
                        AutomationExecution(
                            organization_id=organization_id,
                            project_id=project.id,
                            rule_id=rule.id,
                            outbox_event_id=event_row.id,
                            issue_id=issue.id,
                            correlation_id=event_row.correlation_id,
                            depth=event_row.depth,
                            status="BLOCKED_DEPTH",
                            attempt_count=event_row.attempt_count,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            actions_summary_json=[],
                            error_code="max_automation_depth_reached",
                            error_message=f"Halted at depth {event_row.depth} (limit {settings.AUTOMATION_MAX_DEPTH})",
                        )
                    )
                    executions_created += 1
                    continue

                # 2. Cycle / Visited-rule loop check
                if str(rule.id) in visited_set:
                    db.add(
                        AutomationExecution(
                            organization_id=organization_id,
                            project_id=project.id,
                            rule_id=rule.id,
                            outbox_event_id=event_row.id,
                            issue_id=issue.id,
                            correlation_id=event_row.correlation_id,
                            depth=event_row.depth,
                            status="BLOCKED_LOOP",
                            attempt_count=event_row.attempt_count,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            actions_summary_json=[],
                            error_code="rule_cycle_detected",
                            error_message="Rule already executed inside this causal correlation chain",
                        )
                    )
                    executions_created += 1
                    continue

                # 3. Declarative condition evaluation
                eval_ctx = await _build_eval_context(db, event_row, issue)
                if not evaluate_condition_ast(rule.condition_json, eval_ctx):
                    continue

                # 4. Rate limits
                rl_err = await _check_rate_limits(
                    organization_id=organization_id,
                    project_id=project.id,
                    rule_id=rule.id,
                    issue_id=issue.id,
                    redis_client=redis_client,
                )
                if rl_err is not None:
                    db.add(
                        AutomationExecution(
                            organization_id=organization_id,
                            project_id=project.id,
                            rule_id=rule.id,
                            outbox_event_id=event_row.id,
                            issue_id=issue.id,
                            correlation_id=event_row.correlation_id,
                            depth=event_row.depth,
                            status="BLOCKED_RATE_LIMIT",
                            attempt_count=event_row.attempt_count,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            actions_summary_json=[],
                            error_code=rl_err,
                            error_message="Execution rate limit exceeded",
                        )
                    )
                    executions_created += 1
                    continue

                # 5. Execute actions + execution record flush inside rule-level savepoint
                last_attempted_rule_id = rule.id
                try:
                    async with db.begin_nested():
                        summaries, enq_notif, rt_events = await _execute_rule_actions(
                            db,
                            rule=rule,
                            outbox=event_row,
                            project=project,
                            issue=issue,
                        )
                        rule.last_triggered_at = utc_now()
                        rule.consecutive_failures = 0
                        db.add(
                            AutomationExecution(
                                organization_id=organization_id,
                                project_id=project.id,
                                rule_id=rule.id,
                                outbox_event_id=event_row.id,
                                issue_id=issue.id,
                                correlation_id=event_row.correlation_id,
                                depth=event_row.depth,
                                status="SUCCEEDED",
                                attempt_count=event_row.attempt_count,
                                duration_ms=int((time.monotonic() - t0) * 1000),
                                actions_summary_json=summaries,
                            )
                        )
                        await db.flush()
                    if enq_notif:
                        has_downstream_notif = True
                    if any(s.get("status") == "APPLIED" and s.get("type") != "SEND_NOTIFICATION" for s in summaries):
                        has_downstream_auto = True
                        mutated_project = True
                    pending_rt_events.extend(rt_events)
                    executions_created += 1
                except IntegrityError as ie:
                    if _is_duplicate_execution_integrity_error(ie):
                        logger.info(
                            "Duplicate automation execution ignored rule=%s outbox=%s",
                            rule.id,
                            event_row.id,
                        )
                        continue
                    raise
                except (AppError, ConflictError, ForbiddenError) as dom_exc:
                    rule.last_triggered_at = utc_now()
                    rule.consecutive_failures += 1
                    db.add(
                        AutomationExecution(
                            organization_id=organization_id,
                            project_id=project.id,
                            rule_id=rule.id,
                            outbox_event_id=event_row.id,
                            issue_id=issue.id,
                            correlation_id=event_row.correlation_id,
                            depth=event_row.depth,
                            status="FAILED",
                            attempt_count=event_row.attempt_count,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            actions_summary_json=[],
                            error_code=dom_exc.code,
                            error_message=dom_exc.message[:500],
                        )
                    )
                    executions_created += 1
                    if rule.consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
                        rule.is_enabled = False
                        rule.disabled_reason = (
                            f"Circuit breaker opened after {CIRCUIT_BREAKER_THRESHOLD} consecutive failures"
                        )
                        await record_audit_event(
                            db,
                            action="AUTOMATION_RULE_CIRCUIT_OPENED",
                            resource_type="automation_rule",
                            resource_id=str(rule.id),
                            organization_id=organization_id,
                            actor_id=rule.created_by_id,
                            metadata={"error_code": dom_exc.code},
                        )

            event_row.status = "PROCESSED"
            event_row.locked_at = None
            event_row.processed_at = utc_now()
            event_row.last_error = None
            await db.commit()
            processed_ids.append(str(ev_id))
            if mutated_project:
                await ReportsCache.invalidate_project_reports(organization_id, project_uuid)
            for rt_ev in pending_rt_events:
                await publish_realtime_event(**rt_ev)

        except IntegrityError as exc:
            if _is_duplicate_execution_integrity_error(exc):
                await db.rollback()
                processed_ids.append(str(ev_id))
            else:
                logger.exception("Unexpected IntegrityError executing automation outbox id=%s", ev_id)
                await _handle_outbox_retry_or_dead_letter(
                    db,
                    organization_id=organization_id,
                    ev_id=ev_id,
                    project_uuid=project_uuid,
                    issue_uuid=issue_uuid,
                    last_attempted_rule_id=last_attempted_rule_id,
                    retries_limit=retries_limit,
                    error_code="integrity_error",
                    exc=exc,
                    failed_ids=failed_ids,
                    dead_letter_ids=dead_letter_ids,
                )
        except Exception as exc:
            logger.exception("Transient failure executing automation outbox id=%s", ev_id)
            await _handle_outbox_retry_or_dead_letter(
                db,
                organization_id=organization_id,
                ev_id=ev_id,
                project_uuid=project_uuid,
                issue_uuid=issue_uuid,
                last_attempted_rule_id=last_attempted_rule_id,
                retries_limit=retries_limit,
                error_code="execution_dead_letter",
                exc=exc,
                failed_ids=failed_ids,
                dead_letter_ids=dead_letter_ids,
            )

    return {
        "organization_id": str(organization_id),
        "processed_ids": processed_ids,
        "executions_created": executions_created,
        "failed_ids": failed_ids,
        "dead_letter_ids": dead_letter_ids,
        "has_downstream_auto": has_downstream_auto,
        "has_downstream_notif": has_downstream_notif,
    }
