from datetime import date, datetime, timezone
import math
from typing import Any, Optional
import uuid
from fastapi import Request
from sqlalchemy import asc, case, desc, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.modules.auth.models import User
from app.modules.issues.custom_fields import CustomFieldService, extract_field_value
from app.modules.issues.history import record_issue_history
from app.modules.issues.resolution import sync_issue_resolved_at
from app.modules.reports.cache import ReportsCache
from app.modules.notifications.outbox import (
    build_outbox_idempotency_key,
    enqueue_notification_outbox,
)
from app.modules.automation.outbox import (
    build_automation_idempotency_key,
    enqueue_automation_outbox,
)
from app.workers.tasks import dispatch_automation_outbox, dispatch_notification_outbox
from app.modules.issues.models import (
    CustomFieldDefinition,
    Issue,
    IssueComponent,
    IssueCustomFieldValue,
    IssueHistory,
    IssueLabel,
    IssueLink,
)
from app.modules.issues.schemas import (
    IssueAssigneeUpdateRequest,
    IssueComponentSummary,
    IssueCreateRequest,
    IssueCustomFieldValueRead,
    IssueHistoryRead,
    IssueLabelSummary,
    IssueLinkCreateRequest,
    IssueLinkRead,
    IssueRead,
    IssueStatusUpdateRequest,
    IssueSummaryRef,
    IssueUpdateRequest,
    IssueUserSummary,
    MyAssignedIssueRead,
    PaginatedHistoryRead,
    PaginatedIssuesRead,
)
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import OrganizationMembership
from app.modules.projects.dependencies import ProjectContext, load_project_context
from app.modules.projects.models import Component, Label, Project, ProjectMembership
from app.modules.sprints.models import Sprint
from app.modules.workflows.service import WorkflowService
from app.websocket.publisher import publish_realtime_event

PRIORITY_ORDER_CASE = case(
    (Issue.priority == "HIGHEST", 5),
    (Issue.priority == "HIGH", 4),
    (Issue.priority == "MEDIUM", 3),
    (Issue.priority == "LOW", 2),
    (Issue.priority == "LOWEST", 1),
    else_=0,
)

ALLOWED_CHILD_PARENT_TYPES: dict[str, set[str]] = {
    "EPIC": set(),
    "STORY": {"EPIC"},
    "TASK": {"EPIC"},
    "BUG": {"EPIC"},
    "SUBTASK": {"STORY", "TASK", "BUG"},
}


class IssueService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.custom_field_service = CustomFieldService(db)

    async def _load_issue_full(self, issue_id: uuid.UUID, organization_id: uuid.UUID) -> Optional[Issue]:
        stmt = (
            select(Issue)
            .execution_options(populate_existing=True)
            .options(
                selectinload(Issue.project),
                selectinload(Issue.workflow_status),
                selectinload(Issue.reporter),
                selectinload(Issue.assignee),
                selectinload(Issue.parent),
                selectinload(Issue.children),
                selectinload(Issue.label_links).selectinload(IssueLabel.label),
                selectinload(Issue.component_links).selectinload(IssueComponent.component),
                selectinload(Issue.custom_field_values).selectinload(IssueCustomFieldValue.field),
            )
            .where(
                Issue.id == issue_id,
                Issue.organization_id == organization_id,
                Issue.deleted_at.is_(None),
            )
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def _get_project_defs(self, project_id: uuid.UUID) -> list[CustomFieldDefinition]:
        return list(
            (
                await self.db.execute(
                    select(CustomFieldDefinition)
                    .where(
                        CustomFieldDefinition.project_id == project_id,
                        CustomFieldDefinition.is_archived.is_(False),
                    )
                    .order_by(CustomFieldDefinition.created_at.asc())
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def _to_user_summary(user: Optional[User], *, hide_email: bool) -> Optional[IssueUserSummary]:
        if user is None:
            return None
        return IssueUserSummary(
            id=user.id,
            full_name=user.full_name,
            email=None if hide_email else user.email,
        )

    @staticmethod
    def _to_ref(issue: Issue) -> IssueSummaryRef:
        return IssueSummaryRef(
            id=issue.id,
            issue_key=issue.issue_key,
            issue_type=issue.issue_type,
            status=issue.status,
            priority=issue.priority,
            summary=issue.summary,
        )

    def _serialize_issue(
        self,
        issue: Issue,
        *,
        hide_emails: bool,
        project_defs: Optional[list[CustomFieldDefinition]] = None,
    ) -> IssueRead:
        vals_by_fid = {v.field_id: v for v in (issue.custom_field_values or [])}
        if project_defs is not None:
            cf_list = [
                IssueCustomFieldValueRead(
                    field_id=d.id,
                    field_key=d.field_key,
                    field_name=d.name,
                    field_type=d.field_type,
                    is_required=d.is_required,
                    value=extract_field_value(d, vals_by_fid.get(d.id)),
                )
                for d in project_defs
            ]
        else:
            cf_list = [
                IssueCustomFieldValueRead(
                    field_id=v.field_id,
                    field_key=v.field.field_key,
                    field_name=v.field.name,
                    field_type=v.field.field_type,
                    is_required=v.field.is_required,
                    value=extract_field_value(v.field, v),
                )
                for v in (issue.custom_field_values or [])
                if v.field and not v.field.is_archived
            ]

        children_refs = [
            self._to_ref(c)
            for c in sorted(
                (c for c in (issue.children or []) if c.deleted_at is None),
                key=lambda x: x.issue_number,
            )
        ]

        status_cat = "TO_DO"
        if issue.workflow_status is not None:
            status_cat = issue.workflow_status.category
        elif issue.status == "IN_PROGRESS":
            status_cat = "IN_PROGRESS"
        elif issue.status in {"RESOLVED", "CLOSED", "DONE"}:
            status_cat = "DONE"

        return IssueRead(
            id=issue.id,
            organization_id=issue.organization_id,
            project_id=issue.project_id,
            project_key=issue.project.key if issue.project else issue.issue_key.split("-")[0],
            issue_number=issue.issue_number,
            issue_key=issue.issue_key,
            issue_type=issue.issue_type,
            status=issue.status,
            status_id=issue.status_id,
            status_category=status_cat,
            priority=issue.priority,
            sprint_id=issue.sprint_id,
            story_points=issue.story_points,
            rank_order=issue.rank_order,
            version=issue.version,
            summary=issue.summary,
            description=issue.description,
            reporter_id=issue.reporter_id,
            reporter=self._to_user_summary(issue.reporter, hide_email=hide_emails),
            assignee_id=issue.assignee_id,
            assignee=self._to_user_summary(issue.assignee, hide_email=hide_emails),
            parent_id=issue.parent_id,
            parent=self._to_ref(issue.parent) if issue.parent and issue.parent.deleted_at is None else None,
            children=children_refs,
            start_date=issue.start_date,
            due_date=issue.due_date,
            original_estimate_minutes=issue.original_estimate_minutes,
            remaining_estimate_minutes=issue.remaining_estimate_minutes,
            time_spent_minutes=issue.time_spent_minutes,
            is_archived=issue.is_archived,
            archived_at=issue.archived_at,
            resolved_at=issue.resolved_at,
            labels=[
                IssueLabelSummary(id=il.label.id, name=il.label.name, color=il.label.color)
                for il in (issue.label_links or [])
                if il.label
            ],
            components=[
                IssueComponentSummary(id=ic.component.id, name=ic.component.name)
                for ic in (issue.component_links or [])
                if ic.component and not ic.component.is_archived
            ],
            custom_fields=cf_list,
            created_at=issue.created_at,
            updated_at=issue.updated_at,
        )

    async def _allocate_issue_key(self, project_id: uuid.UUID, organization_id: uuid.UUID) -> tuple[int, str]:
        row = (
            await self.db.execute(
                update(Project)
                .where(
                    Project.id == project_id,
                    Project.organization_id == organization_id,
                    Project.deleted_at.is_(None),
                    Project.is_archived.is_(False),
                )
                .values(next_issue_number=Project.next_issue_number + 1)
                .returning(Project.next_issue_number, Project.key)
            )
        ).first()
        if row is None:
            raise AppError("Project is archived or unavailable", code="project_archived")
        next_num, proj_key = int(row[0]), str(row[1])
        return next_num, f"{proj_key}-{next_num}"

    async def _validate_project_user_membership(
        self, project: Project, user_id: uuid.UUID, *, field_label: str
    ) -> User:
        row = (
            await self.db.execute(
                select(OrganizationMembership, User)
                .join(User, User.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == project.organization_id,
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == "ACTIVE",
                    User.is_active.is_(True),
                )
            )
        ).first()
        if row is None:
            raise AppError(
                f"{field_label} must be an active member of this organization",
                code="invalid_issue_user",
            )
        org_mem, user = row
        pm = (
            await self.db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project.id,
                    ProjectMembership.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        is_org_privileged = org_mem.role in ("ORG_OWNER", "ORG_ADMIN")
        if pm is None and not is_org_privileged:
            if project.visibility == "ORGANIZATION" and org_mem.role != "GUEST":
                return user
            raise AppError(
                f"{field_label} does not have access to this project",
                code="user_not_project_member",
            )
        return user

    async def _validate_parent_hierarchy(
        self,
        *,
        project_id: uuid.UUID,
        organization_id: uuid.UUID,
        child_type: str,
        parent_id: Optional[uuid.UUID],
        self_issue_id: Optional[uuid.UUID] = None,
    ) -> Optional[Issue]:
        if child_type == "EPIC" and parent_id is not None:
            raise AppError("EPIC issues cannot have a parent issue", code="invalid_issue_hierarchy")
        if child_type == "SUBTASK" and parent_id is None:
            raise AppError("SUBTASK issues require a valid parent issue", code="subtask_requires_parent")
        if parent_id is None:
            return None

        if self_issue_id is not None and parent_id == self_issue_id:
            raise AppError("An issue cannot be its own parent", code="self_parent_forbidden")

        parent = (
            await self.db.execute(
                select(Issue).where(
                    Issue.id == parent_id,
                    Issue.organization_id == organization_id,
                    Issue.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("Parent issue not found", code="parent_issue_not_found")
        if parent.project_id != project_id:
            raise AppError(
                "Parent issue must belong to the same project",
                code="cross_project_hierarchy_denied",
            )
        if parent.is_archived:
            raise AppError("Cannot link to an archived parent issue", code="parent_issue_archived")

        allowed_parents = ALLOWED_CHILD_PARENT_TYPES.get(child_type, set())
        if parent.issue_type not in allowed_parents:
            raise AppError(
                f"{child_type} cannot have parent of type {parent.issue_type}",
                code="invalid_issue_hierarchy",
            )

        if self_issue_id is not None:
            # Traverse ancestor chain to prevent hierarchy cycles
            cursor_parent_id = parent.parent_id
            visited: set[uuid.UUID] = {parent.id}
            while cursor_parent_id is not None:
                if cursor_parent_id == self_issue_id:
                    raise ConflictError("Circular issue hierarchy is not permitted", code="hierarchy_cycle_detected")
                if cursor_parent_id in visited:
                    raise ConflictError("Circular issue hierarchy is not permitted", code="hierarchy_cycle_detected")
                visited.add(cursor_parent_id)
                cursor_parent_id = (
                    await self.db.execute(
                        select(Issue.parent_id).where(Issue.id == cursor_parent_id)
                    )
                ).scalar_one_or_none()
                if len(visited) > 50:
                    raise ConflictError("Hierarchy depth limit exceeded", code="hierarchy_cycle_detected")

        return parent

    async def _sync_issue_labels(
        self, issue: Issue, label_ids: list[uuid.UUID]
    ) -> tuple[list[str], list[str]]:
        deduped = list(dict.fromkeys(label_ids))
        valid_labels = []
        if deduped:
            valid_labels = list(
                (
                    await self.db.execute(
                        select(Label).where(
                            Label.project_id == issue.project_id,
                            Label.id.in_(deduped),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(valid_labels) != len(deduped):
                raise AppError("One or more labels do not belong to this project", code="invalid_project_label")

        existing = list(
            (
                await self.db.execute(
                    select(IssueLabel)
                    .options(selectinload(IssueLabel.label))
                    .where(IssueLabel.issue_id == issue.id)
                )
            )
            .scalars()
            .all()
        )
        old_names = sorted([e.label.name for e in existing if e.label])
        new_names = sorted([lbl.name for lbl in valid_labels])

        existing_ids = {e.label_id for e in existing}
        target_ids = set(deduped)
        for row in existing:
            if row.label_id not in target_ids:
                await self.db.delete(row)
        for lid in deduped:
            if lid not in existing_ids:
                self.db.add(
                    IssueLabel(
                        organization_id=issue.organization_id,
                        issue_id=issue.id,
                        label_id=lid,
                    )
                )
        await self.db.flush()
        return old_names, new_names

    async def _sync_issue_components(
        self, issue: Issue, component_ids: list[uuid.UUID]
    ) -> tuple[list[str], list[str]]:
        deduped = list(dict.fromkeys(component_ids))
        valid_comps = []
        if deduped:
            valid_comps = list(
                (
                    await self.db.execute(
                        select(Component).where(
                            Component.project_id == issue.project_id,
                            Component.is_archived.is_(False),
                            Component.id.in_(deduped),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(valid_comps) != len(deduped):
                raise AppError(
                    "One or more components do not belong to this project or are archived",
                    code="invalid_project_component",
                )

        existing = list(
            (
                await self.db.execute(
                    select(IssueComponent)
                    .options(selectinload(IssueComponent.component))
                    .where(IssueComponent.issue_id == issue.id)
                )
            )
            .scalars()
            .all()
        )
        old_names = sorted([e.component.name for e in existing if e.component])
        new_names = sorted([c.name for c in valid_comps])

        existing_ids = {e.component_id for e in existing}
        target_ids = set(deduped)
        for row in existing:
            if row.component_id not in target_ids:
                await self.db.delete(row)
        for cid in deduped:
            if cid not in existing_ids:
                self.db.add(
                    IssueComponent(
                        organization_id=issue.organization_id,
                        issue_id=issue.id,
                        component_id=cid,
                    )
                )
        await self.db.flush()
        return old_names, new_names

    async def create_issue(
        self,
        pctx: ProjectContext,
        payload: IssueCreateRequest,
        request: Optional[Request] = None,
    ) -> IssueRead:
        if pctx.project.is_archived:
            raise AppError("Cannot create issues in an archived project", code="project_archived")

        is_guest = pctx.effective_role == "GUEST"
        if is_guest and payload.issue_type == "EPIC":
            raise ForbiddenError("External guests cannot create EPIC issues", code="guest_epic_denied")

        reporter_id = pctx.org_ctx.user.id
        if payload.reporter_id is not None and payload.reporter_id != pctx.org_ctx.user.id:
            if not project_role_has_permission(pctx.effective_role, ProjectPermission.EDIT_PROJECT_SETTINGS):
                raise ForbiddenError(
                    "You are not permitted to forge or override issue reporter",
                    code="reporter_override_denied",
                )
            await self._validate_project_user_membership(
                pctx.project, payload.reporter_id, field_label="Reporter"
            )
            reporter_id = payload.reporter_id

        assignee_id = payload.assignee_id
        if assignee_id is not None:
            if is_guest:
                raise ForbiddenError("External guests cannot assign issues", code="insufficient_project_permission")
            await self._validate_project_user_membership(
                pctx.project, assignee_id, field_label="Assignee"
            )

        await self._validate_parent_hierarchy(
            project_id=pctx.project.id,
            organization_id=pctx.org_ctx.organization.id,
            child_type=payload.issue_type,
            parent_id=payload.parent_id,
        )

        wf = await WorkflowService(self.db).ensure_project_default_workflow(
            pctx.project, pctx.org_ctx.user.id
        )
        init_status = next(
            (s for s in wf.statuses if s.is_initial),
            sorted(wf.statuses, key=lambda x: x.position)[0],
        )

        if payload.sprint_id is not None:
            sprint = (
                await self.db.execute(
                    select(Sprint).where(
                        Sprint.id == payload.sprint_id,
                        Sprint.project_id == pctx.project.id,
                        Sprint.organization_id == pctx.org_ctx.organization.id,
                    )
                )
            ).scalar_one_or_none()
            if sprint is None or sprint.status in {"COMPLETED", "CANCELLED"}:
                raise AppError("Target sprint is invalid or closed", code="invalid_sprint")

        issue_number, issue_key = await self._allocate_issue_key(
            pctx.project.id, pctx.org_ctx.organization.id
        )
        issue = Issue(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            issue_number=issue_number,
            issue_key=issue_key,
            issue_type=payload.issue_type,
            status=init_status.status_key,
            status_id=init_status.id,
            sprint_id=payload.sprint_id,
            story_points=payload.story_points,
            rank_order=float(issue_number * 1000.0),
            version=1,
            priority=payload.priority,
            summary=payload.summary.strip(),
            description=payload.description.strip() if payload.description else None,
            reporter_id=reporter_id,
            assignee_id=assignee_id,
            parent_id=payload.parent_id,
            start_date=payload.start_date,
            due_date=payload.due_date,
            original_estimate_minutes=payload.original_estimate_minutes,
            remaining_estimate_minutes=payload.remaining_estimate_minutes
            if payload.remaining_estimate_minutes is not None
            else payload.original_estimate_minutes,
            time_spent_minutes=0,
            created_by_id=pctx.org_ctx.user.id,
            updated_by_id=pctx.org_ctx.user.id,
        )
        sync_issue_resolved_at(issue, target_category=init_status.category)
        self.db.add(issue)
        await self.db.flush()

        if payload.label_ids:
            await self._sync_issue_labels(issue, payload.label_ids)
        if payload.component_ids:
            await self._sync_issue_components(issue, payload.component_ids)

        await self.custom_field_service.apply_values_in_transaction(
            issue=issue,
            values_by_key=payload.custom_fields,
            actor_id=pctx.org_ctx.user.id,
            enforce_all_required=True,
            record_history=False,
        )

        await record_issue_history(
            self.db,
            organization_id=issue.organization_id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=pctx.org_ctx.user.id,
            event_type="ISSUE_CREATED",
            new_value=issue.issue_key,
            visibility="EXTERNAL",
            metadata={"issue_type": issue.issue_type, "priority": issue.priority},
        )
        enqueued_outbox = False
        if assignee_id is not None and assignee_id != pctx.org_ctx.user.id:
            await enqueue_notification_outbox(
                self.db,
                organization_id=issue.organization_id,
                event_type="ISSUE_ASSIGNED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=pctx.org_ctx.user.id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "assignee_id": str(assignee_id),
                    "visibility": "EXTERNAL",
                },
                idempotency_key=build_outbox_idempotency_key(
                    "ISSUE_ASSIGNED", "issue", issue.id, f"v{issue.version}", assignee_id
                ),
            )
            enqueued_outbox = True
        await enqueue_automation_outbox(
            self.db,
            organization_id=issue.organization_id,
            project_id=issue.project_id,
            event_type="ISSUE_CREATED",
            aggregate_type="issue",
            aggregate_id=issue.id,
            actor_user_id=pctx.org_ctx.user.id,
            payload={
                "issue_id": str(issue.id),
                "issue_key": issue.issue_key,
                "issue_type": issue.issue_type,
                "priority": issue.priority,
            },
            idempotency_key=build_automation_idempotency_key(
                "ISSUE_CREATED", "issue", issue.id, f"v{issue.version}"
            ),
        )
        await self.db.flush()

        loaded = await self._load_issue_full(issue.id, issue.organization_id)
        project_defs = await self._get_project_defs(issue.project_id)
        out = self._serialize_issue(
            loaded,  # type: ignore[arg-type]
            hide_emails=is_guest,
            project_defs=project_defs,
        )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(out.organization_id, out.project_id)
        if enqueued_outbox:
            dispatch_notification_outbox(out.organization_id)
        dispatch_automation_outbox(out.organization_id)
        await publish_realtime_event(
            event_type="ISSUE_CREATED",
            organization_id=out.organization_id,
            project_id=out.project_id,
            visibility="EXTERNAL",
            payload={
                "issue_id": str(out.id),
                "issue_key": out.issue_key,
                "status": out.status,
                "summary": out.summary,
            },
        )
        return out

    async def get_issue_by_id(
        self, org_ctx: OrganizationContext, issue_id: uuid.UUID
    ) -> IssueRead:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        project_defs = await self._get_project_defs(issue.project_id)
        return self._serialize_issue(
            issue,
            hide_emails=(pctx.effective_role == "GUEST"),
            project_defs=project_defs,
        )

    async def get_issue_by_key(
        self, org_ctx: OrganizationContext, issue_key: str
    ) -> IssueRead:
        normalized = issue_key.strip().upper()
        issue_id = (
            await self.db.execute(
                select(Issue.id).where(
                    Issue.organization_id == org_ctx.organization.id,
                    Issue.issue_key == normalized,
                    Issue.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if issue_id is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        return await self.get_issue_by_id(org_ctx, issue_id)

    async def update_issue(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        payload: IssueUpdateRequest,
    ) -> IssueRead:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.EDIT_ISSUE)
        if pctx.project.is_archived or issue.is_archived:
            raise AppError("Archived project or issue cannot be edited", code="record_archived")

        target_type = payload.issue_type or issue.issue_type
        target_parent_id = payload.parent_id if "parent_id" in payload.model_fields_set else issue.parent_id

        if payload.issue_type is not None and payload.issue_type != issue.issue_type:
            active_children = [c for c in issue.children if c.deleted_at is None]
            for child in active_children:
                if target_type not in ALLOWED_CHILD_PARENT_TYPES.get(child.issue_type, set()):
                    raise AppError(
                        f"Cannot change type to {target_type} because child {child.issue_key} ({child.issue_type}) is incompatible",
                        code="invalid_issue_hierarchy",
                    )

        if "issue_type" in payload.model_fields_set or "parent_id" in payload.model_fields_set:
            await self._validate_parent_hierarchy(
                project_id=issue.project_id,
                organization_id=issue.organization_id,
                child_type=target_type,
                parent_id=target_parent_id,
                self_issue_id=issue.id,
            )

        if "assignee_id" in payload.model_fields_set:
            if not project_role_has_permission(pctx.effective_role, ProjectPermission.ASSIGN_ISSUE):
                raise ForbiddenError("Missing issue assign permission", code="insufficient_project_permission")
            if payload.assignee_id is not None:
                await self._validate_project_user_membership(
                    pctx.project, payload.assignee_id, field_label="Assignee"
                )

        if "reporter_id" in payload.model_fields_set:
            if payload.reporter_id is None:
                raise AppError("Reporter cannot be cleared", code="reporter_required")
            if payload.reporter_id != issue.reporter_id:
                if not project_role_has_permission(pctx.effective_role, ProjectPermission.EDIT_PROJECT_SETTINGS):
                    raise ForbiddenError(
                        "Only Project Leads/Admins may reassign reporter",
                        code="reporter_override_denied",
                    )
                await self._validate_project_user_membership(
                    pctx.project, payload.reporter_id, field_label="Reporter"
                )

        start_val = payload.start_date if "start_date" in payload.model_fields_set else issue.start_date
        due_val = payload.due_date if "due_date" in payload.model_fields_set else issue.due_date
        if start_val and due_val and due_val < start_val:
            raise AppError("due_date cannot precede start_date", code="invalid_issue_dates")

        actor_id = org_ctx.user.id

        async def _log(evt: str, field: str, old_v: Any, new_v: Any) -> None:
            if old_v != new_v:
                await record_issue_history(
                    self.db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    issue_id=issue.id,
                    actor_id=actor_id,
                    event_type=evt,
                    field_name=field,
                    old_value=str(old_v) if old_v is not None else None,
                    new_value=str(new_v) if new_v is not None else None,
                )

        if payload.expected_version is not None and issue.version != payload.expected_version:
            raise ConflictError(
                "Issue was modified concurrently; refresh and retry",
                code="issue_version_conflict",
            )

        if payload.summary is not None:
            clean_sum = payload.summary.strip()
            await _log("ISSUE_UPDATED", "summary", issue.summary, clean_sum)
            issue.summary = clean_sum
        if "description" in payload.model_fields_set:
            clean_desc = payload.description.strip() if payload.description else None
            if issue.description != clean_desc:
                await _log("ISSUE_UPDATED", "description", "updated", "updated")
            issue.description = clean_desc
        if payload.issue_type is not None:
            await _log("ISSUE_UPDATED", "issue_type", issue.issue_type, payload.issue_type)
            issue.issue_type = payload.issue_type
        outbox_events_count = 0
        if payload.status is not None or payload.status_id is not None:
            _from_st, to_st = await WorkflowService(self.db).validate_and_resolve_transition(
                project=pctx.project,
                issue=issue,
                effective_role=pctx.effective_role,
                actor_id=actor_id,
                target_status_key=payload.status,
                target_status_id=payload.status_id,
            )
            if issue.status_id != to_st.id or issue.status != to_st.status_key:
                old_status_val = issue.status
                await _log("STATUS_CHANGED", "status", old_status_val, to_st.status_key)
                issue.status = to_st.status_key
                issue.status_id = to_st.id
                sync_issue_resolved_at(issue, target_category=to_st.category)
                await enqueue_notification_outbox(
                    self.db,
                    organization_id=issue.organization_id,
                    event_type="ISSUE_STATUS_CHANGED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "old_status": old_status_val,
                        "new_status": to_st.status_key,
                        "visibility": "EXTERNAL",
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "ISSUE_STATUS_CHANGED",
                        "issue",
                        issue.id,
                        f"v{issue.version + 1}",
                        old_status_val,
                        to_st.status_key,
                    ),
                )
                outbox_events_count += 1
                await enqueue_automation_outbox(
                    self.db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    event_type="ISSUE_STATUS_CHANGED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={
                        "issue_id": str(issue.id),
                        "old_status": old_status_val,
                        "new_status": to_st.status_key,
                    },
                    idempotency_key=build_automation_idempotency_key(
                        "ISSUE_STATUS_CHANGED",
                        "issue",
                        issue.id,
                        f"v{issue.version + 1}",
                        to_st.status_key,
                    ),
                )
        if "story_points" in payload.model_fields_set:
            await _log("ESTIMATE_CHANGED", "story_points", issue.story_points, payload.story_points)
            issue.story_points = payload.story_points
        if "sprint_id" in payload.model_fields_set:
            if payload.sprint_id is not None:
                sprint = (
                    await self.db.execute(
                        select(Sprint).where(
                            Sprint.id == payload.sprint_id,
                            Sprint.project_id == pctx.project.id,
                            Sprint.organization_id == pctx.org_ctx.organization.id,
                        )
                    )
                ).scalar_one_or_none()
                if sprint is None or sprint.status in {"COMPLETED", "CANCELLED"}:
                    raise AppError("Target sprint is invalid or closed", code="invalid_sprint")
            await _log("SPRINT_CHANGED", "sprint_id", issue.sprint_id, payload.sprint_id)
            issue.sprint_id = payload.sprint_id
        if payload.priority is not None and payload.priority != issue.priority:
            old_prio = issue.priority
            await _log("PRIORITY_CHANGED", "priority", old_prio, payload.priority)
            issue.priority = payload.priority
            await enqueue_notification_outbox(
                self.db,
                organization_id=issue.organization_id,
                event_type="ISSUE_PRIORITY_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "old_priority": old_prio,
                    "new_priority": payload.priority,
                    "visibility": "EXTERNAL",
                },
                idempotency_key=build_outbox_idempotency_key(
                    "ISSUE_PRIORITY_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version + 1}",
                    old_prio,
                    payload.priority,
                ),
            )
            outbox_events_count += 1
            await enqueue_automation_outbox(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_PRIORITY_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "issue_id": str(issue.id),
                    "old_priority": old_prio,
                    "new_priority": payload.priority,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_PRIORITY_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version + 1}",
                    payload.priority,
                ),
            )
        if "assignee_id" in payload.model_fields_set and payload.assignee_id != issue.assignee_id:
            await _log("ASSIGNEE_CHANGED", "assignee_id", issue.assignee_id, payload.assignee_id)
            issue.assignee_id = payload.assignee_id
            await enqueue_automation_outbox(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_ASSIGNED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "issue_id": str(issue.id),
                    "assignee_id": str(payload.assignee_id) if payload.assignee_id else None,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_ASSIGNED",
                    "issue",
                    issue.id,
                    f"v{issue.version + 1}",
                    payload.assignee_id,
                ),
            )
            if payload.assignee_id is not None and payload.assignee_id != actor_id:
                await enqueue_notification_outbox(
                    self.db,
                    organization_id=issue.organization_id,
                    event_type="ISSUE_ASSIGNED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=actor_id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "assignee_id": str(payload.assignee_id),
                        "visibility": "EXTERNAL",
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "ISSUE_ASSIGNED",
                        "issue",
                        issue.id,
                        f"v{issue.version + 1}",
                        payload.assignee_id,
                    ),
                )
                outbox_events_count += 1
        if "reporter_id" in payload.model_fields_set and payload.reporter_id is not None:
            await _log("REPORTER_CHANGED", "reporter_id", issue.reporter_id, payload.reporter_id)
            issue.reporter_id = payload.reporter_id
        if "parent_id" in payload.model_fields_set:
            await _log("PARENT_CHANGED", "parent_id", issue.parent_id, payload.parent_id)
            issue.parent_id = payload.parent_id
        if "start_date" in payload.model_fields_set:
            await _log("ISSUE_UPDATED", "start_date", issue.start_date, payload.start_date)
            issue.start_date = payload.start_date
        if "due_date" in payload.model_fields_set and payload.due_date != issue.due_date:
            old_due = issue.due_date
            await _log("DUE_DATE_CHANGED", "due_date", old_due, payload.due_date)
            issue.due_date = payload.due_date
            await enqueue_notification_outbox(
                self.db,
                organization_id=issue.organization_id,
                event_type="ISSUE_DUE_DATE_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "old_due_date": old_due.isoformat() if old_due else None,
                    "new_due_date": payload.due_date.isoformat() if payload.due_date else None,
                    "visibility": "EXTERNAL",
                },
                idempotency_key=build_outbox_idempotency_key(
                    "ISSUE_DUE_DATE_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version + 1}",
                    old_due.isoformat() if old_due else None,
                    payload.due_date.isoformat() if payload.due_date else None,
                ),
            )
            outbox_events_count += 1
            await enqueue_automation_outbox(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_DUE_DATE_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=actor_id,
                payload={
                    "issue_id": str(issue.id),
                    "old_due_date": old_due.isoformat() if old_due else None,
                    "new_due_date": payload.due_date.isoformat() if payload.due_date else None,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_DUE_DATE_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version + 1}",
                    payload.due_date.isoformat() if payload.due_date else None,
                ),
            )
        if "original_estimate_minutes" in payload.model_fields_set:
            await _log(
                "ESTIMATE_CHANGED",
                "original_estimate_minutes",
                issue.original_estimate_minutes,
                payload.original_estimate_minutes,
            )
            issue.original_estimate_minutes = payload.original_estimate_minutes
        if "remaining_estimate_minutes" in payload.model_fields_set:
            await _log(
                "ESTIMATE_CHANGED",
                "remaining_estimate_minutes",
                issue.remaining_estimate_minutes,
                payload.remaining_estimate_minutes,
            )
            issue.remaining_estimate_minutes = payload.remaining_estimate_minutes
        if payload.time_spent_minutes is not None:
            await _log("ESTIMATE_CHANGED", "time_spent_minutes", issue.time_spent_minutes, payload.time_spent_minutes)
            issue.time_spent_minutes = payload.time_spent_minutes

        if payload.label_ids is not None:
            old_lbls, new_lbls = await self._sync_issue_labels(issue, payload.label_ids)
            if old_lbls != new_lbls:
                await _log("LABELS_CHANGED", "labels", ", ".join(old_lbls), ", ".join(new_lbls))
        if payload.component_ids is not None:
            old_comps, new_comps = await self._sync_issue_components(issue, payload.component_ids)
            if old_comps != new_comps:
                await _log("COMPONENTS_CHANGED", "components", ", ".join(old_comps), ", ".join(new_comps))

        issue.version += 1
        issue.updated_by_id = actor_id
        await enqueue_automation_outbox(
            self.db,
            organization_id=issue.organization_id,
            project_id=issue.project_id,
            event_type="ISSUE_UPDATED",
            aggregate_type="issue",
            aggregate_id=issue.id,
            actor_user_id=actor_id,
            payload={"issue_id": str(issue.id), "issue_key": issue.issue_key},
            idempotency_key=build_automation_idempotency_key(
                "ISSUE_UPDATED", "issue", issue.id, f"v{issue.version}"
            ),
        )
        await self.db.flush()
        refreshed = await self._load_issue_full(issue.id, issue.organization_id)
        project_defs = await self._get_project_defs(issue.project_id)
        out = self._serialize_issue(
            refreshed,  # type: ignore[arg-type]
            hide_emails=False,
            project_defs=project_defs,
        )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(out.organization_id, out.project_id)
        if outbox_events_count > 0:
            dispatch_notification_outbox(out.organization_id)
        dispatch_automation_outbox(out.organization_id)
        await publish_realtime_event(
            event_type="ISSUE_UPDATED",
            organization_id=out.organization_id,
            project_id=out.project_id,
            visibility="EXTERNAL",
            payload={
                "issue_id": str(out.id),
                "issue_key": out.issue_key,
                "status": out.status,
                "assignee_id": str(out.assignee_id) if out.assignee_id else None,
                "version": out.version,
            },
        )
        return out

    async def change_assignee(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        payload: IssueAssigneeUpdateRequest,
    ) -> IssueRead:
        # Acquire PostgreSQL row-level lock before loading state so concurrent assignments serialize safely
        if self.db.bind and self.db.bind.dialect.name == "postgresql":
            await self.db.execute(
                select(Issue.id)
                .where(
                    Issue.id == issue_id,
                    Issue.organization_id == org_ctx.organization.id,
                    Issue.deleted_at.is_(None),
                )
                .with_for_update()
            )
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.ASSIGN_ISSUE)
        if pctx.project.is_archived or issue.is_archived:
            raise AppError("Archived project or issue cannot be updated", code="record_archived")
        if payload.expected_version is not None and issue.version != payload.expected_version:
            raise ConflictError(
                "Issue was modified concurrently; refresh and retry",
                code="issue_version_conflict",
            )
        if payload.assignee_id is not None:
            await self._validate_project_user_membership(
                pctx.project, payload.assignee_id, field_label="Assignee"
            )
        if issue.assignee_id != payload.assignee_id:
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="ASSIGNEE_CHANGED",
                field_name="assignee_id",
                old_value=str(issue.assignee_id) if issue.assignee_id else None,
                new_value=str(payload.assignee_id) if payload.assignee_id else None,
            )
            issue.assignee_id = payload.assignee_id
            issue.version += 1
            issue.updated_by_id = org_ctx.user.id
            enqueued = False
            if payload.assignee_id is not None and payload.assignee_id != org_ctx.user.id:
                await enqueue_notification_outbox(
                    self.db,
                    organization_id=issue.organization_id,
                    event_type="ISSUE_ASSIGNED",
                    aggregate_type="issue",
                    aggregate_id=issue.id,
                    actor_user_id=org_ctx.user.id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "assignee_id": str(payload.assignee_id),
                        "visibility": "EXTERNAL",
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "ISSUE_ASSIGNED", "issue", issue.id, f"v{issue.version}", payload.assignee_id
                    ),
                )
                enqueued = True
            await enqueue_automation_outbox(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_ASSIGNED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=org_ctx.user.id,
                payload={
                    "issue_id": str(issue.id),
                    "assignee_id": str(payload.assignee_id) if payload.assignee_id else None,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_ASSIGNED", "issue", issue.id, f"v{issue.version}", payload.assignee_id
                ),
            )
            await self.db.flush()
            refreshed = await self._load_issue_full(issue.id, issue.organization_id)
            out = self._serialize_issue(
                refreshed,  # type: ignore[arg-type]
                hide_emails=False,
                project_defs=await self._get_project_defs(issue.project_id),
            )
            await self.db.commit()
            await ReportsCache.invalidate_project_reports(out.organization_id, out.project_id)
            if enqueued:
                dispatch_notification_outbox(out.organization_id)
            dispatch_automation_outbox(out.organization_id)
            await publish_realtime_event(
                event_type="ISSUE_ASSIGNED",
                organization_id=out.organization_id,
                project_id=out.project_id,
                visibility="EXTERNAL",
                payload={
                    "issue_id": str(out.id),
                    "issue_key": out.issue_key,
                    "assignee_id": str(out.assignee_id) if out.assignee_id else None,
                },
            )
            return out
        return self._serialize_issue(
            issue,
            hide_emails=False,
            project_defs=await self._get_project_defs(issue.project_id),
        )

    async def change_status(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        payload: IssueStatusUpdateRequest,
    ) -> IssueRead:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.MOVE_ISSUE)
        if pctx.project.is_archived or issue.is_archived:
            raise AppError("Archived project or issue status cannot change", code="record_archived")
        if payload.expected_version is not None and issue.version != payload.expected_version:
            raise ConflictError(
                "Issue was modified concurrently; refresh and retry",
                code="issue_version_conflict",
            )
        _from_st, to_st = await WorkflowService(self.db).validate_and_resolve_transition(
            project=pctx.project,
            issue=issue,
            effective_role=pctx.effective_role,
            actor_id=org_ctx.user.id,
            target_status_key=payload.status,
            target_status_id=payload.status_id,
        )
        if issue.status != to_st.status_key or issue.status_id != to_st.id:
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="STATUS_CHANGED",
                field_name="status",
                old_value=issue.status,
                new_value=to_st.status_key,
            )
            old_s = issue.status
            issue.status = to_st.status_key
            issue.status_id = to_st.id
            sync_issue_resolved_at(issue, target_category=to_st.category)
            issue.version += 1
            issue.updated_by_id = org_ctx.user.id
            await enqueue_notification_outbox(
                self.db,
                organization_id=issue.organization_id,
                event_type="ISSUE_STATUS_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=org_ctx.user.id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "old_status": old_s,
                    "new_status": to_st.status_key,
                    "visibility": "EXTERNAL",
                },
                idempotency_key=build_outbox_idempotency_key(
                    "ISSUE_STATUS_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version}",
                    old_s,
                    to_st.status_key,
                ),
            )
            await enqueue_automation_outbox(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                event_type="ISSUE_STATUS_CHANGED",
                aggregate_type="issue",
                aggregate_id=issue.id,
                actor_user_id=org_ctx.user.id,
                payload={
                    "issue_id": str(issue.id),
                    "old_status": old_s,
                    "new_status": to_st.status_key,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_STATUS_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version}",
                    to_st.status_key,
                ),
            )
            await self.db.flush()
            refreshed = await self._load_issue_full(issue.id, issue.organization_id)
            out = self._serialize_issue(
                refreshed,  # type: ignore[arg-type]
                hide_emails=False,
                project_defs=await self._get_project_defs(issue.project_id),
            )
            await self.db.commit()
            await ReportsCache.invalidate_project_reports(out.organization_id, out.project_id)
            dispatch_notification_outbox(out.organization_id)
            dispatch_automation_outbox(out.organization_id)
            await publish_realtime_event(
                event_type="ISSUE_STATUS_CHANGED",
                organization_id=out.organization_id,
                project_id=out.project_id,
                visibility="EXTERNAL",
                payload={
                    "issue_id": str(out.id),
                    "issue_key": out.issue_key,
                    "status": out.status,
                    "version": out.version,
                },
            )
            return out
        return self._serialize_issue(
            issue,
            hide_emails=False,
            project_defs=await self._get_project_defs(issue.project_id),
        )

    async def archive_issue(self, org_ctx: OrganizationContext, issue_id: uuid.UUID) -> IssueRead:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.ARCHIVE_ISSUE)
        if pctx.project.is_archived:
            raise AppError("Project is already archived", code="project_archived")

        if (
            pctx.effective_role == "PROJECT_LEAD"
            and issue.issue_type == "EPIC"
            and any(c.deleted_at is None and not c.is_archived for c in issue.children)
        ):
            raise ForbiddenError(
                "Only Project Admins can archive an EPIC that still has active child issues",
                code="insufficient_project_permission",
            )

        if not issue.is_archived:
            issue.is_archived = True
            issue.archived_at = datetime.now(timezone.utc)
            issue.updated_by_id = org_ctx.user.id
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="ISSUE_ARCHIVED",
                field_name="is_archived",
                old_value="false",
                new_value="true",
            )
            await self.db.flush()
            refreshed = await self._load_issue_full(issue.id, issue.organization_id)
            out = self._serialize_issue(
                refreshed,  # type: ignore[arg-type]
                hide_emails=False,
                project_defs=await self._get_project_defs(issue.project_id),
            )
            await self.db.commit()
            await ReportsCache.invalidate_project_reports(issue.organization_id, issue.project_id)
            return out
        return self._serialize_issue(
            issue,
            hide_emails=False,
            project_defs=await self._get_project_defs(issue.project_id),
        )

    async def restore_issue(self, org_ctx: OrganizationContext, issue_id: uuid.UUID) -> IssueRead:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.ARCHIVE_ISSUE)
        if pctx.project.is_archived:
            raise AppError("Restore the project before restoring issues", code="project_archived")
        if issue.is_archived:
            issue.is_archived = False
            issue.archived_at = None
            issue.updated_by_id = org_ctx.user.id
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="ISSUE_RESTORED",
                field_name="is_archived",
                old_value="true",
                new_value="false",
            )
            await self.db.flush()
            refreshed = await self._load_issue_full(issue.id, issue.organization_id)
            out = self._serialize_issue(
                refreshed,  # type: ignore[arg-type]
                hide_emails=False,
                project_defs=await self._get_project_defs(issue.project_id),
            )
            await self.db.commit()
            await ReportsCache.invalidate_project_reports(issue.organization_id, issue.project_id)
            return out
        return self._serialize_issue(
            issue,
            hide_emails=False,
            project_defs=await self._get_project_defs(issue.project_id),
        )

    async def get_issue_custom_fields(
        self, org_ctx: OrganizationContext, issue_id: uuid.UUID
    ) -> list[IssueCustomFieldValueRead]:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        project_defs = await self._get_project_defs(issue.project_id)
        vals_by_fid = {v.field_id: v for v in issue.custom_field_values}
        return [
            IssueCustomFieldValueRead(
                field_id=d.id,
                field_key=d.field_key,
                field_name=d.name,
                field_type=d.field_type,
                is_required=d.is_required,
                value=extract_field_value(d, vals_by_fid.get(d.id)),
            )
            for d in project_defs
        ]

    async def set_issue_custom_fields(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        values_by_key: dict[str, Any],
    ) -> list[IssueCustomFieldValueRead]:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.EDIT_ISSUE)
        if pctx.project.is_archived or issue.is_archived:
            raise AppError("Archived project or issue cannot be modified", code="record_archived")

        result = await self.custom_field_service.apply_values_in_transaction(
            issue=issue,
            values_by_key=values_by_key,
            actor_id=org_ctx.user.id,
            enforce_all_required=False,
            record_history=True,
        )
        issue.updated_by_id = org_ctx.user.id
        await self.db.commit()
        return result

    # --- Issue Relationships ---
    @staticmethod
    def _canonicalize_link(
        source_id: uuid.UUID, target_id: uuid.UUID, link_type: str
    ) -> tuple[uuid.UUID, uuid.UUID, str]:
        if link_type == "IS_BLOCKED_BY":
            return target_id, source_id, "BLOCKS"
        if link_type == "IS_DUPLICATED_BY":
            return target_id, source_id, "DUPLICATES"
        if link_type == "RELATES_TO":
            if str(target_id) < str(source_id):
                return target_id, source_id, "RELATES_TO"
            return source_id, target_id, "RELATES_TO"
        return source_id, target_id, link_type

    async def list_links(
        self, org_ctx: OrganizationContext, issue_id: uuid.UUID
    ) -> list[IssueLinkRead]:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.VIEW_PROJECT)

        links = list(
            (
                await self.db.execute(
                    select(IssueLink)
                    .options(selectinload(IssueLink.source_issue), selectinload(IssueLink.target_issue))
                    .where(
                        IssueLink.organization_id == org_ctx.organization.id,
                        or_(
                            IssueLink.source_issue_id == issue.id,
                            IssueLink.target_issue_id == issue.id,
                        ),
                    )
                    .order_by(IssueLink.created_at.asc())
                )
            )
            .scalars()
            .all()
        )

        # Ensure caller can actually see the linked project issue too (Guest isolation)
        accessible_projects: dict[uuid.UUID, bool] = {issue.project_id: True}
        out: list[IssueLinkRead] = []
        for lk in links:
            if lk.source_issue_id == issue.id:
                other = lk.target_issue
                direction = "OUTBOUND"
                disp_type = lk.link_type
            else:
                other = lk.source_issue
                direction = "INBOUND"
                if lk.link_type == "BLOCKS":
                    disp_type = "IS_BLOCKED_BY"
                elif lk.link_type == "DUPLICATES":
                    disp_type = "IS_DUPLICATED_BY"
                else:
                    disp_type = lk.link_type

            if other is None or other.deleted_at is not None:
                continue
            if other.project_id not in accessible_projects:
                try:
                    await load_project_context(
                        org_ctx, other.project_id, self.db, ProjectPermission.VIEW_PROJECT
                    )
                    accessible_projects[other.project_id] = True
                except (ForbiddenError, NotFoundError):
                    accessible_projects[other.project_id] = False
            if not accessible_projects[other.project_id]:
                continue

            out.append(
                IssueLinkRead(
                    id=lk.id,
                    link_type=disp_type,
                    direction=direction,  # type: ignore[arg-type]
                    related_issue=self._to_ref(other),
                    created_at=lk.created_at,
                )
            )
        return out

    async def add_link(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        payload: IssueLinkCreateRequest,
    ) -> IssueLinkRead:
        if payload.target_issue_id == issue_id:
            raise AppError("Cannot link an issue to itself", code="self_link_forbidden")

        source_issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if source_issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        src_pctx = await load_project_context(
            org_ctx, source_issue.project_id, self.db, ProjectPermission.EDIT_ISSUE
        )
        if src_pctx.project.is_archived or source_issue.is_archived:
            raise AppError("Archived issue cannot be linked", code="record_archived")

        target_issue = await self._load_issue_full(payload.target_issue_id, org_ctx.organization.id)
        if target_issue is None:
            raise NotFoundError("Target issue not found", code="target_issue_not_found")
        # Require caller also has project visibility on target issue (no cross-project blind linking)
        await load_project_context(
            org_ctx, target_issue.project_id, self.db, ProjectPermission.VIEW_PROJECT
        )

        canon_src, canon_tgt, canon_type = self._canonicalize_link(
            source_issue.id, target_issue.id, payload.link_type
        )
        dup = (
            await self.db.execute(
                select(IssueLink).where(
                    IssueLink.source_issue_id == canon_src,
                    IssueLink.target_issue_id == canon_tgt,
                    IssueLink.link_type == canon_type,
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("This issue relationship already exists", code="issue_link_exists")

        link = IssueLink(
            organization_id=org_ctx.organization.id,
            source_issue_id=canon_src,
            target_issue_id=canon_tgt,
            link_type=canon_type,
            created_by_id=org_ctx.user.id,
        )
        self.db.add(link)
        await self.db.flush()

        await record_issue_history(
            self.db,
            organization_id=source_issue.organization_id,
            project_id=source_issue.project_id,
            issue_id=source_issue.id,
            actor_id=org_ctx.user.id,
            event_type="LINK_ADDED",
            field_name="issue_link",
            new_value=f"{payload.link_type} {target_issue.issue_key}",
            metadata={"target_issue_id": str(target_issue.id), "link_type": payload.link_type},
        )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(source_issue.organization_id, source_issue.project_id)
        if target_issue.project_id != source_issue.project_id:
            await ReportsCache.invalidate_project_reports(target_issue.organization_id, target_issue.project_id)

        return IssueLinkRead(
            id=link.id,
            link_type=payload.link_type,
            direction="OUTBOUND" if canon_src == source_issue.id else "INBOUND",
            related_issue=self._to_ref(target_issue),
            created_at=link.created_at,
        )

    async def remove_link(
        self, org_ctx: OrganizationContext, issue_id: uuid.UUID, link_id: uuid.UUID
    ) -> None:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.EDIT_ISSUE)
        if pctx.project.is_archived or issue.is_archived:
            raise AppError("Archived issue cannot be modified", code="record_archived")

        link = (
            await self.db.execute(
                select(IssueLink)
                .options(selectinload(IssueLink.source_issue), selectinload(IssueLink.target_issue))
                .where(
                    IssueLink.id == link_id,
                    IssueLink.organization_id == org_ctx.organization.id,
                    or_(
                        IssueLink.source_issue_id == issue.id,
                        IssueLink.target_issue_id == issue.id,
                    ),
                )
            )
        ).scalar_one_or_none()
        if link is None:
            raise NotFoundError("Issue link not found", code="issue_link_not_found")

        other = link.target_issue if link.source_issue_id == issue.id else link.source_issue
        desc_text = f"{link.link_type} {other.issue_key if other else link.target_issue_id}"
        await self.db.delete(link)
        await record_issue_history(
            self.db,
            organization_id=issue.organization_id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=org_ctx.user.id,
            event_type="LINK_REMOVED",
            field_name="issue_link",
            old_value=desc_text,
        )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(issue.organization_id, issue.project_id)

    # --- Issue History ---
    async def list_history(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedHistoryRead:
        issue = await self._load_issue_full(issue_id, org_ctx.organization.id)
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        can_view_internal = project_role_has_permission(
            pctx.effective_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        )

        filters = [
            IssueHistory.issue_id == issue.id,
            IssueHistory.organization_id == org_ctx.organization.id,
        ]
        if not can_view_internal:
            filters.append(IssueHistory.visibility == "EXTERNAL")

        total = int(
            (await self.db.execute(select(func.count(IssueHistory.id)).where(*filters))).scalar_one()
        )
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        rows = (
            await self.db.execute(
                select(IssueHistory)
                .options(selectinload(IssueHistory.actor))
                .where(*filters)
                .order_by(IssueHistory.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()

        return PaginatedHistoryRead(
            items=[
                IssueHistoryRead(
                    id=r.id,
                    issue_id=r.issue_id,
                    actor_id=r.actor_id,
                    actor_name=r.actor.full_name if r.actor else "System",
                    event_type=r.event_type,
                    field_name=r.field_name,
                    old_value=r.old_value,
                    new_value=r.new_value,
                    visibility=r.visibility,
                    metadata_json=r.metadata_json,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    # --- Search, Multi-Filter, Sorting & Pagination ---
    async def search_project_issues(
        self,
        pctx: ProjectContext,
        *,
        q: Optional[str] = None,
        issue_type: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        assignee_id: Optional[uuid.UUID] = None,
        reporter_id: Optional[uuid.UUID] = None,
        label_id: Optional[uuid.UUID] = None,
        component_id: Optional[uuid.UUID] = None,
        parent_id: Optional[uuid.UUID] = None,
        due_from: Optional[date] = None,
        due_to: Optional[date] = None,
        created_from: Optional[datetime] = None,
        created_to: Optional[datetime] = None,
        updated_from: Optional[datetime] = None,
        updated_to: Optional[datetime] = None,
        include_archived: bool = False,
        sort_by: str = "updated_at",
        sort_dir: str = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedIssuesRead:
        filters = [
            Issue.organization_id == pctx.org_ctx.organization.id,
            Issue.project_id == pctx.project.id,
            Issue.deleted_at.is_(None),
        ]
        if not include_archived:
            filters.append(Issue.is_archived.is_(False))
        if issue_type:
            filters.append(Issue.issue_type == issue_type)
        if status:
            filters.append(Issue.status == status)
        if priority:
            filters.append(Issue.priority == priority)
        if assignee_id:
            filters.append(Issue.assignee_id == assignee_id)
        if reporter_id:
            filters.append(Issue.reporter_id == reporter_id)
        if parent_id:
            filters.append(Issue.parent_id == parent_id)
        if due_from:
            filters.append(Issue.due_date >= due_from)
        if due_to:
            filters.append(Issue.due_date <= due_to)
        if created_from:
            filters.append(Issue.created_at >= created_from)
        if created_to:
            filters.append(Issue.created_at <= created_to)
        if updated_from:
            filters.append(Issue.updated_at >= updated_from)
        if updated_to:
            filters.append(Issue.updated_at <= updated_to)
        if label_id:
            filters.append(
                Issue.id.in_(select(IssueLabel.issue_id).where(IssueLabel.label_id == label_id))
            )
        if component_id:
            filters.append(
                Issue.id.in_(select(IssueComponent.issue_id).where(IssueComponent.component_id == component_id))
            )

        if q and q.strip():
            clean_q = q.strip()
            pat = f"%{clean_q}%"
            dialect = self.db.bind.dialect.name if self.db.bind else ""
            if dialect == "postgresql":
                fts_vec = func.to_tsvector(
                    "english",
                    func.coalesce(Issue.issue_key, "")
                    .op("||")(" ")
                    .op("||")(func.coalesce(Issue.summary, ""))
                    .op("||")(" ")
                    .op("||")(func.coalesce(Issue.description, "")),
                )
                filters.append(
                    or_(
                        fts_vec.op("@@")(func.websearch_to_tsquery("english", clean_q)),
                        Issue.issue_key.ilike(pat),
                        Issue.summary.ilike(pat),
                    )
                )
            else:
                filters.append(
                    or_(
                        Issue.issue_key.ilike(pat),
                        Issue.summary.ilike(pat),
                        Issue.description.ilike(pat),
                    )
                )

        sort_map = {
            "created_at": Issue.created_at,
            "updated_at": Issue.updated_at,
            "priority": PRIORITY_ORDER_CASE,
            "due_date": Issue.due_date,
            "issue_key": Issue.issue_number,
        }
        sort_expr = sort_map.get(sort_by, Issue.updated_at)
        ordered = asc(sort_expr) if sort_dir == "asc" else desc(sort_expr)

        total = int((await self.db.execute(select(func.count(Issue.id)).where(*filters))).scalar_one())
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

        stmt = (
            select(Issue)
            .options(
                selectinload(Issue.project),
                selectinload(Issue.workflow_status),
                selectinload(Issue.reporter),
                selectinload(Issue.assignee),
                selectinload(Issue.parent),
                selectinload(Issue.children),
                selectinload(Issue.label_links).selectinload(IssueLabel.label),
                selectinload(Issue.component_links).selectinload(IssueComponent.component),
                selectinload(Issue.custom_field_values).selectinload(IssueCustomFieldValue.field),
            )
            .where(*filters)
            .order_by(ordered, Issue.issue_number.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        project_defs = await self._get_project_defs(pctx.project.id)
        hide_emails = pctx.effective_role == "GUEST"
        return PaginatedIssuesRead(
            items=[self._serialize_issue(r, hide_emails=hide_emails, project_defs=project_defs) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def list_my_issues(
        self, access_token: str, *, scope: str = "assigned"
    ) -> list[MyAssignedIssueRead]:
        rows = (
            await self.db.execute(
                text(
                    "SELECT issue_id, organization_id, project_id, project_key, project_name, "
                    "issue_number, issue_key, issue_type, status, priority, summary, "
                    "reporter_id, assignee_id, due_date, updated_at, created_at "
                    "FROM public.tf_list_my_issues(:access_token, :scope)"
                ),
                {"access_token": access_token, "scope": scope},
            )
        ).mappings().all()
        return [
            MyAssignedIssueRead(
                id=r["issue_id"],
                organization_id=r["organization_id"],
                project_id=r["project_id"],
                project_key=r["project_key"],
                project_name=r["project_name"],
                issue_number=r["issue_number"],
                issue_key=r["issue_key"],
                issue_type=r["issue_type"],
                status=r["status"],
                priority=r["priority"],
                summary=r["summary"],
                reporter_id=r["reporter_id"],
                assignee_id=r["assignee_id"],
                due_date=r["due_date"],
                updated_at=r["updated_at"],
                created_at=r["created_at"],
            )
            for r in rows
        ]
