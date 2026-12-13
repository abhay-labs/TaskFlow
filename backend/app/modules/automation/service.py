import math
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.permissions import ProjectPermission
from app.database.base import utc_now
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
from app.modules.automation.schemas import (
    AutomationExecutionRead,
    AutomationRetryResponse,
    AutomationRuleCreateRequest,
    AutomationRuleRead,
    AutomationRuleToggleRequest,
    AutomationRuleUpdateRequest,
    PaginatedExecutionsRead,
)
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import OrganizationMembership
from app.modules.projects.dependencies import load_project_context
from app.modules.projects.models import Label, Project
from app.modules.workflows.models import Workflow, WorkflowStatus


class AutomationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _validate_rule_references(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: Optional[uuid.UUID],
        actions: list[dict],
        trigger_event: str,
    ) -> None:
        for act in actions:
            atype = act.get("type")
            if atype == "UPDATE_FIELDS":
                lbls = [uuid.UUID(str(x)) for x in (act.get("add_label_ids") or []) + (act.get("remove_label_ids") or [])]
                if lbls:
                    if project_id is None:
                        raise AppError(
                            "Label updates can only be configured on project-scoped rules",
                            code="org_rule_label_denied",
                        )
                    valid = set(
                        (
                            await self.db.execute(
                                select(Label.id).where(
                                    Label.organization_id == organization_id,
                                    Label.project_id == project_id,
                                    Label.id.in_(lbls),
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if len(valid) != len(set(lbls)):
                        raise AppError("Referenced label does not belong to this project", code="invalid_project_label")

            elif atype == "CHANGE_STATUS":
                tid = act.get("target_status_id")
                tkey = act.get("target_status_key")
                if tid is not None and project_id is not None:
                    ws = (
                        await self.db.execute(
                            select(WorkflowStatus)
                            .join(Workflow, Workflow.id == WorkflowStatus.workflow_id)
                            .where(
                                WorkflowStatus.id == uuid.UUID(str(tid)),
                                Workflow.organization_id == organization_id,
                                Workflow.project_id == project_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if ws is None:
                        raise AppError("Target workflow status not found in this project", code="workflow_invalid_status")
                elif tid is not None and project_id is None:
                    raise AppError(
                        "Organization-wide rules must target status by status_key rather than a single project status_id",
                        code="org_rule_status_id_denied",
                    )
                elif tkey and project_id is not None:
                    ws = (
                        await self.db.execute(
                            select(WorkflowStatus)
                            .join(Workflow, Workflow.id == WorkflowStatus.workflow_id)
                            .where(
                                Workflow.organization_id == organization_id,
                                Workflow.project_id == project_id,
                                WorkflowStatus.status_key == tkey,
                            )
                        )
                    ).first()
                    if ws is None:
                        raise AppError(f"Status key '{tkey}' not defined in project workflows", code="workflow_invalid_status")

            elif atype == "ASSIGN_ISSUE" and act.get("mode") == "USER":
                uid = uuid.UUID(str(act["assignee_id"]))
                om = (
                    await self.db.execute(
                        select(OrganizationMembership).where(
                            OrganizationMembership.organization_id == organization_id,
                            OrganizationMembership.user_id == uid,
                            OrganizationMembership.status == "ACTIVE",
                        )
                    )
                ).scalar_one_or_none()
                if om is None or om.role == "GUEST":
                    raise AppError("Assignee must be an active internal organization member", code="invalid_assignee")

            elif atype == "ADD_COMMENT":
                if trigger_event == "COMMENT_CREATED" and act.get("visibility") == "EXTERNAL":
                    # Rule creators can still set INTERNAL_ONLY scope or use INTERNAL visibility safely
                    pass

            elif atype == "SEND_NOTIFICATION" and act.get("recipient_mode") == "USER":
                uid = uuid.UUID(str(act["user_id"]))
                om = (
                    await self.db.execute(
                        select(OrganizationMembership).where(
                            OrganizationMembership.organization_id == organization_id,
                            OrganizationMembership.user_id == uid,
                            OrganizationMembership.status == "ACTIVE",
                        )
                    )
                ).scalar_one_or_none()
                if om is None:
                    raise AppError("Notification recipient is not an active organization member", code="invalid_recipient")

    async def list_rules(
        self,
        org_ctx: OrganizationContext,
        *,
        project_id: Optional[uuid.UUID] = None,
    ) -> list[AutomationRuleRead]:
        stmt = select(AutomationRule).where(
            AutomationRule.organization_id == org_ctx.organization.id
        )
        if project_id is not None:
            await load_project_context(org_ctx, project_id, self.db, ProjectPermission.MANAGE_AUTOMATION)
            stmt = stmt.where(AutomationRule.project_id == project_id)
        rows = (
            await self.db.execute(
                stmt.order_by(AutomationRule.priority_order.asc(), AutomationRule.created_at.desc())
            )
        ).scalars().all()
        return [AutomationRuleRead.model_validate(r) for r in rows]

    async def create_rule(
        self,
        org_ctx: OrganizationContext,
        payload: AutomationRuleCreateRequest,
        *,
        project_id: Optional[uuid.UUID] = None,
        request: Optional[Request] = None,
    ) -> AutomationRuleRead:
        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.MANAGE_AUTOMATION)
            if pctx.project.is_archived:
                raise AppError("Cannot create automation rules on an archived project", code="project_archived")

        raw_actions = [a.model_dump(mode="json") for a in payload.actions]
        await self._validate_rule_references(
            organization_id=org_ctx.organization.id,
            project_id=project_id,
            actions=raw_actions,
            trigger_event=payload.trigger_event,
        )

        rule = AutomationRule(
            organization_id=org_ctx.organization.id,
            project_id=project_id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            is_enabled=payload.is_enabled,
            priority_order=payload.priority_order,
            trigger_event=payload.trigger_event,
            condition_json=payload.condition.model_dump(mode="json"),
            actions_json=raw_actions,
            execution_scope=payload.execution_scope,
            created_by_id=org_ctx.user.id,
            updated_by_id=org_ctx.user.id,
        )
        self.db.add(rule)
        await self.db.flush()
        await record_audit_event(
            self.db,
            action="AUTOMATION_RULE_CREATED",
            resource_type="automation_rule",
            resource_id=str(rule.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"name": rule.name, "trigger_event": rule.trigger_event, "project_id": str(project_id) if project_id else None},
        )
        await self.db.flush()
        out = AutomationRuleRead.model_validate(rule)
        await self.db.commit()
        return out

    async def _load_rule_checked(
        self,
        org_ctx: OrganizationContext,
        rule_id: uuid.UUID,
        *,
        project_id: Optional[uuid.UUID] = None,
    ) -> AutomationRule:
        rule = (
            await self.db.execute(
                select(AutomationRule).where(
                    AutomationRule.id == rule_id,
                    AutomationRule.organization_id == org_ctx.organization.id,
                )
            )
        ).scalar_one_or_none()
        if rule is None:
            raise NotFoundError("Automation rule not found", code="automation_rule_not_found")
        if project_id is not None and rule.project_id != project_id:
            raise NotFoundError("Automation rule not found in this project", code="automation_rule_not_found")
        if rule.project_id is not None:
            await load_project_context(org_ctx, rule.project_id, self.db, ProjectPermission.MANAGE_AUTOMATION)
        return rule

    async def update_rule(
        self,
        org_ctx: OrganizationContext,
        rule_id: uuid.UUID,
        payload: AutomationRuleUpdateRequest,
        *,
        project_id: Optional[uuid.UUID] = None,
        request: Optional[Request] = None,
    ) -> AutomationRuleRead:
        rule = await self._load_rule_checked(org_ctx, rule_id, project_id=project_id)
        next_trigger = payload.trigger_event or rule.trigger_event
        next_actions = (
            [a.model_dump(mode="json") for a in payload.actions]
            if payload.actions is not None
            else list(rule.actions_json or [])
        )
        await self._validate_rule_references(
            organization_id=org_ctx.organization.id,
            project_id=rule.project_id,
            actions=next_actions,
            trigger_event=next_trigger,
        )

        if payload.name is not None:
            rule.name = payload.name.strip()
        if "description" in payload.model_fields_set:
            rule.description = payload.description.strip() if payload.description else None
        if payload.is_enabled is not None:
            rule.is_enabled = payload.is_enabled
            if payload.is_enabled:
                rule.consecutive_failures = 0
                rule.disabled_reason = None
        if payload.priority_order is not None:
            rule.priority_order = payload.priority_order
        if payload.trigger_event is not None:
            rule.trigger_event = payload.trigger_event
        if payload.condition is not None:
            rule.condition_json = payload.condition.model_dump(mode="json")
        if payload.actions is not None:
            rule.actions_json = next_actions
        if payload.execution_scope is not None:
            rule.execution_scope = payload.execution_scope
        rule.updated_by_id = org_ctx.user.id

        await record_audit_event(
            self.db,
            action="AUTOMATION_RULE_UPDATED",
            resource_type="automation_rule",
            resource_id=str(rule.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"name": rule.name, "is_enabled": rule.is_enabled},
        )
        await self.db.flush()
        out = AutomationRuleRead.model_validate(rule)
        await self.db.commit()
        return out

    async def toggle_rule(
        self,
        org_ctx: OrganizationContext,
        rule_id: uuid.UUID,
        payload: AutomationRuleToggleRequest,
        *,
        project_id: Optional[uuid.UUID] = None,
        request: Optional[Request] = None,
    ) -> AutomationRuleRead:
        rule = await self._load_rule_checked(org_ctx, rule_id, project_id=project_id)
        rule.is_enabled = payload.is_enabled
        if payload.is_enabled:
            rule.consecutive_failures = 0
            rule.disabled_reason = None
        rule.updated_by_id = org_ctx.user.id

        await record_audit_event(
            self.db,
            action="AUTOMATION_RULE_TOGGLED",
            resource_type="automation_rule",
            resource_id=str(rule.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"is_enabled": rule.is_enabled},
        )
        await self.db.flush()
        out = AutomationRuleRead.model_validate(rule)
        await self.db.commit()
        return out

    async def delete_rule(
        self,
        org_ctx: OrganizationContext,
        rule_id: uuid.UUID,
        *,
        project_id: Optional[uuid.UUID] = None,
        request: Optional[Request] = None,
    ) -> None:
        rule = await self._load_rule_checked(org_ctx, rule_id, project_id=project_id)
        await record_audit_event(
            self.db,
            action="AUTOMATION_RULE_DELETED",
            resource_type="automation_rule",
            resource_id=str(rule.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"name": rule.name},
        )
        await self.db.delete(rule)
        await self.db.commit()

    async def list_executions(
        self,
        org_ctx: OrganizationContext,
        *,
        project_id: Optional[uuid.UUID] = None,
        rule_id: Optional[uuid.UUID] = None,
        status_filter: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedExecutionsRead:
        if project_id is not None:
            await load_project_context(org_ctx, project_id, self.db, ProjectPermission.MANAGE_AUTOMATION)

        filters = [AutomationExecution.organization_id == org_ctx.organization.id]
        if project_id is not None:
            filters.append(AutomationExecution.project_id == project_id)
        if rule_id is not None:
            filters.append(AutomationExecution.rule_id == rule_id)
        if status_filter:
            filters.append(AutomationExecution.status == status_filter)

        total = int(
            (await self.db.execute(select(func.count(AutomationExecution.id)).where(*filters))).scalar_one()
        )
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        rows = (
            await self.db.execute(
                select(AutomationExecution)
                .where(*filters)
                .order_by(desc(AutomationExecution.created_at))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        rule_meta: dict[uuid.UUID, tuple[str, Optional[uuid.UUID]]] = {}
        rule_ids = {r.rule_id for r in rows}
        if rule_ids:
            rule_rows = (
                await self.db.execute(
                    select(AutomationRule.id, AutomationRule.name, AutomationRule.project_id).where(
                        AutomationRule.organization_id == org_ctx.organization.id,
                        AutomationRule.id.in_(rule_ids),
                    )
                )
            ).all()
            rule_meta = {rid: (rname, rproj) for rid, rname, rproj in rule_rows}

        serialized: list[AutomationExecutionRead] = []
        for r in rows:
            item = AutomationExecutionRead.model_validate(r)
            meta = rule_meta.get(r.rule_id)
            if meta is not None:
                item.rule_name = meta[0]
                item.rule_scope = "ORGANIZATION" if meta[1] is None else "PROJECT"
            serialized.append(item)

        return PaginatedExecutionsRead(
            items=serialized,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def retry_execution(
        self,
        org_ctx: OrganizationContext,
        execution_id: uuid.UUID,
        *,
        project_id: Optional[uuid.UUID] = None,
        request: Optional[Request] = None,
    ) -> AutomationRetryResponse:
        from app.workers.tasks import dispatch_automation_outbox

        exe = (
            await self.db.execute(
                select(AutomationExecution).where(
                    AutomationExecution.id == execution_id,
                    AutomationExecution.organization_id == org_ctx.organization.id,
                )
            )
        ).scalar_one_or_none()
        if exe is None:
            raise NotFoundError("Execution record not found", code="execution_not_found")
        if project_id is not None and exe.project_id != project_id:
            raise NotFoundError("Execution record not found in project", code="execution_not_found")

        rule = await self._load_rule_checked(org_ctx, exe.rule_id, project_id=project_id)
        if exe.status not in {"FAILED", "DEAD_LETTER", "BLOCKED_RATE_LIMIT"}:
            raise ConflictError(
                f"Execution in status '{exe.status}' cannot be retried",
                code="execution_not_retryable",
            )
        if not rule.is_enabled:
            raise ConflictError(
                "Enable this automation rule before retrying failed executions",
                code="rule_disabled",
            )
        if exe.issue_id is None:
            raise AppError("Cannot retry execution without an issue reference", code="missing_issue_reference")

        retry_key = build_automation_idempotency_key(
            "MANUAL_RETRY", exe.id, int(utc_now().timestamp() * 1000), uuid.uuid4().hex[:8]
        )
        row = await enqueue_automation_outbox(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=exe.project_id,
            event_type=rule.trigger_event,
            aggregate_type="issue",
            aggregate_id=exe.issue_id,
            actor_user_id=org_ctx.user.id,
            payload={
                "issue_id": str(exe.issue_id),
                "target_rule_id": str(rule.id),
                "retry_of_execution_id": str(exe.id),
            },
            idempotency_key=retry_key,
            chain_ctx=AutomationChainContext(correlation_id=exe.correlation_id, depth=0),
        )
        await self.db.flush()
        await record_audit_event(
            self.db,
            action="AUTOMATION_EXECUTION_RETRIED",
            resource_type="automation_execution",
            resource_id=str(exe.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"rule_id": str(rule.id), "new_outbox_id": str(row.id)},
        )
        await self.db.commit()
        dispatch_automation_outbox(org_ctx.organization.id, outbox_id=row.id)
        return AutomationRetryResponse(queued=True, outbox_id=row.id, execution_id=exe.id)
