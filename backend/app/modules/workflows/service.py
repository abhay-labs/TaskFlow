from typing import Any, Optional
import uuid
from fastapi import Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import PROJECT_ROLE_LEVEL_MAP
from app.modules.boards.models import Board, BoardColumn
from app.modules.issues.custom_fields import extract_field_value
from app.modules.issues.models import (
    CustomFieldDefinition,
    Issue,
    IssueCustomFieldValue,
    IssueLink,
)
from app.modules.notifications.audit import record_audit_event
from app.modules.projects.dependencies import ProjectContext, load_project_context
from app.modules.projects.models import Project
from app.modules.workflows.models import Workflow, WorkflowStatus, WorkflowTransition
from app.modules.workflows.schemas import (
    AvailableTransitionRead,
    WorkflowCreateRequest,
    WorkflowRead,
    WorkflowStatusCreateRequest,
    WorkflowStatusRead,
    WorkflowStatusUpdateRequest,
    WorkflowTransitionCreateRequest,
    WorkflowTransitionRead,
    WorkflowTransitionUpdateRequest,
    WorkflowUpdateRequest,
)


class WorkflowService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _to_transition_read(tr: WorkflowTransition) -> WorkflowTransitionRead:
        return WorkflowTransitionRead(
            id=tr.id,
            organization_id=tr.organization_id,
            workflow_id=tr.workflow_id,
            name=tr.name,
            from_status_id=tr.from_status_id,
            to_status_id=tr.to_status_id,
            allowed_roles=list(tr.allowed_roles_json or []),
            required_fields=list(tr.required_fields_json or []),
            conditions=dict(tr.conditions_json or {}),
            validation_message=tr.validation_message,
            position=tr.position,
            created_at=tr.created_at,
            updated_at=tr.updated_at,
        )

    @classmethod
    def _to_workflow_read(cls, wf: Workflow) -> WorkflowRead:
        return WorkflowRead(
            id=wf.id,
            organization_id=wf.organization_id,
            project_id=wf.project_id,
            name=wf.name,
            description=wf.description,
            is_default=wf.is_default,
            is_archived=wf.is_archived,
            statuses=[
                WorkflowStatusRead.model_validate(s)
                for s in sorted(wf.statuses or [], key=lambda x: x.position)
            ],
            transitions=[
                cls._to_transition_read(t)
                for t in sorted(wf.transitions or [], key=lambda x: x.position)
            ],
            created_at=wf.created_at,
            updated_at=wf.updated_at,
        )

    async def _load_workflow(self, workflow_id: uuid.UUID, project_id: uuid.UUID) -> Workflow:
        wf = (
            await self.db.execute(
                select(Workflow)
                .execution_options(populate_existing=True)
                .options(selectinload(Workflow.statuses), selectinload(Workflow.transitions))
                .where(Workflow.id == workflow_id, Workflow.project_id == project_id)
            )
        ).scalar_one_or_none()
        if wf is None:
            raise NotFoundError("Workflow not found", code="workflow_not_found")
        return wf

    async def ensure_project_default_workflow(
        self, project: Project, actor_id: Optional[uuid.UUID] = None
    ) -> Workflow:
        """Create a default workflow (and default Kanban board if missing) for projects without one."""
        if project.default_workflow_id is not None:
            existing = (
                await self.db.execute(
                    select(Workflow)
                    .options(selectinload(Workflow.statuses), selectinload(Workflow.transitions))
                    .where(
                        Workflow.id == project.default_workflow_id,
                        Workflow.project_id == project.id,
                        Workflow.is_archived.is_(False),
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing

        existing_default = (
            await self.db.execute(
                select(Workflow)
                .options(selectinload(Workflow.statuses), selectinload(Workflow.transitions))
                .where(
                    Workflow.project_id == project.id,
                    Workflow.is_default.is_(True),
                    Workflow.is_archived.is_(False),
                )
            )
        ).scalar_one_or_none()
        if existing_default is not None:
            project.default_workflow_id = existing_default.id
            await self.db.flush()
            return existing_default

        wf = Workflow(
            organization_id=project.organization_id,
            project_id=project.id,
            name=f"{project.key} Default Workflow",
            description="Standard workflow supporting OPEN, IN_PROGRESS, RESOLVED, and CLOSED",
            is_default=True,
            is_archived=False,
            created_by_id=actor_id,
        )
        self.db.add(wf)
        await self.db.flush()

        defs = [
            ("Open", "OPEN", "TO_DO", "#64748b", 0, True),
            ("In Progress", "IN_PROGRESS", "IN_PROGRESS", "#0284c7", 1, False),
            ("Resolved", "RESOLVED", "DONE", "#10b981", 2, False),
            ("Closed", "CLOSED", "DONE", "#4f46e5", 3, False),
        ]
        st_by_key: dict[str, WorkflowStatus] = {}
        for name, skey, cat, color, pos, is_init in defs:
            st = WorkflowStatus(
                organization_id=project.organization_id,
                workflow_id=wf.id,
                name=name,
                status_key=skey,
                category=cat,
                color=color,
                position=pos,
                is_initial=is_init,
            )
            self.db.add(st)
            st_by_key[skey] = st
        await self.db.flush()

        roles = ["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"]
        for pos, (tname, skey) in enumerate(
            [("Reopen", "OPEN"), ("Start Progress", "IN_PROGRESS"), ("Resolve", "RESOLVED"), ("Close", "CLOSED")]
        ):
            self.db.add(
                WorkflowTransition(
                    organization_id=project.organization_id,
                    workflow_id=wf.id,
                    name=tname,
                    from_status_id=None,
                    to_status_id=st_by_key[skey].id,
                    allowed_roles_json=roles,
                    required_fields_json=[],
                    conditions_json={},
                    position=pos,
                )
            )
        project.default_workflow_id = wf.id

        # Create a default Kanban board if project has no boards yet
        board_cnt = int(
            (
                await self.db.execute(
                    select(func.count(Board.id)).where(
                        Board.project_id == project.id, Board.is_archived.is_(False)
                    )
                )
            ).scalar_one()
        )
        if board_cnt == 0:
            board = Board(
                organization_id=project.organization_id,
                project_id=project.id,
                name=f"{project.name} Kanban Board",
                description="Default Kanban board",
                board_type="KANBAN",
                workflow_id=wf.id,
                visibility="PROJECT",
                filter_config_json={},
                is_default=True,
                created_by_id=actor_id,
            )
            self.db.add(board)
            await self.db.flush()
            for pos, (cname, skeys) in enumerate(
                [("To Do", ["OPEN"]), ("In Progress", ["IN_PROGRESS"]), ("Done", ["RESOLVED", "CLOSED"])]
            ):
                self.db.add(
                    BoardColumn(
                        organization_id=project.organization_id,
                        board_id=board.id,
                        name=cname,
                        position=pos,
                        wip_limit=None,
                        status_ids_json=[str(st_by_key[k].id) for k in skeys],
                    )
                )

        await self.db.flush()
        return await self._load_workflow(wf.id, project.id)

    async def list_workflows(self, pctx: ProjectContext, include_archived: bool = False) -> list[WorkflowRead]:
        await self.ensure_project_default_workflow(pctx.project, pctx.org_ctx.user.id)
        stmt = (
            select(Workflow)
            .options(selectinload(Workflow.statuses), selectinload(Workflow.transitions))
            .where(Workflow.project_id == pctx.project.id)
        )
        if not include_archived:
            stmt = stmt.where(Workflow.is_archived.is_(False))
        rows = (await self.db.execute(stmt.order_by(Workflow.is_default.desc(), Workflow.created_at.asc()))).scalars().all()
        await self.db.commit()
        return [self._to_workflow_read(r) for r in rows]

    async def get_workflow(self, pctx: ProjectContext, workflow_id: uuid.UUID) -> WorkflowRead:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        return self._to_workflow_read(wf)

    async def create_workflow(
        self, pctx: ProjectContext, payload: WorkflowCreateRequest, request: Optional[Request] = None
    ) -> WorkflowRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")

        if payload.is_default:
            old_defaults = (
                await self.db.execute(
                    select(Workflow).where(
                        Workflow.project_id == pctx.project.id,
                        Workflow.is_default.is_(True),
                        Workflow.is_archived.is_(False),
                    )
                )
            ).scalars().all()
            for od in old_defaults:
                od.is_default = False
            await self.db.flush()

        wf = Workflow(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            is_default=payload.is_default,
            created_by_id=pctx.org_ctx.user.id,
        )
        self.db.add(wf)
        await self.db.flush()

        statuses_input = payload.statuses or [
            WorkflowStatusCreateRequest(name="To Do", status_key="TO_DO", category="TO_DO", position=0, is_initial=True),
            WorkflowStatusCreateRequest(name="In Progress", status_key="IN_PROGRESS", category="IN_PROGRESS", position=1),
            WorkflowStatusCreateRequest(name="Done", status_key="DONE", category="DONE", position=2),
        ]
        seen_keys: set[str] = set()
        for idx, s in enumerate(statuses_input):
            if s.status_key in seen_keys:
                raise ConflictError(f"Duplicate status key '{s.status_key}'", code="duplicate_status_key")
            seen_keys.add(s.status_key)
            self.db.add(
                WorkflowStatus(
                    organization_id=pctx.org_ctx.organization.id,
                    workflow_id=wf.id,
                    name=s.name.strip(),
                    status_key=s.status_key,
                    category=s.category,
                    color=s.color,
                    position=s.position if s.position else idx,
                    is_initial=(s.is_initial or idx == 0) if idx == 0 and not any(x.is_initial for x in statuses_input) else s.is_initial,
                )
            )
        if payload.is_default:
            pctx.project.default_workflow_id = wf.id

        await record_audit_event(
            self.db,
            action="WORKFLOW_CREATED",
            resource_type="workflow",
            resource_id=str(wf.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": wf.name, "is_default": wf.is_default},
        )
        await self.db.flush()
        out = self._to_workflow_read(await self._load_workflow(wf.id, pctx.project.id))
        await self.db.commit()
        return out

    async def update_workflow(
        self,
        pctx: ProjectContext,
        workflow_id: uuid.UUID,
        payload: WorkflowUpdateRequest,
        request: Optional[Request] = None,
    ) -> WorkflowRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        if wf.is_archived:
            raise AppError("Archived workflow cannot be updated", code="workflow_archived")

        if payload.name is not None:
            wf.name = payload.name.strip()
        if "description" in payload.model_fields_set:
            wf.description = payload.description.strip() if payload.description else None
        if payload.is_default is True and not wf.is_default:
            old_defaults = (
                await self.db.execute(
                    select(Workflow).where(
                        Workflow.project_id == pctx.project.id,
                        Workflow.is_default.is_(True),
                        Workflow.is_archived.is_(False),
                        Workflow.id != wf.id,
                    )
                )
            ).scalars().all()
            for od in old_defaults:
                od.is_default = False
            await self.db.flush()
            wf.is_default = True
            pctx.project.default_workflow_id = wf.id

        await record_audit_event(
            self.db,
            action="WORKFLOW_UPDATED",
            resource_type="workflow",
            resource_id=str(wf.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"name": wf.name, "is_default": wf.is_default},
        )
        await self.db.flush()
        out = self._to_workflow_read(await self._load_workflow(wf.id, pctx.project.id))
        await self.db.commit()
        return out

    async def archive_workflow(
        self, pctx: ProjectContext, workflow_id: uuid.UUID, request: Optional[Request] = None
    ) -> WorkflowRead:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        if wf.is_default:
            raise ConflictError("Cannot archive the project's default workflow", code="cannot_archive_default_workflow")
        active_board = (
            await self.db.execute(
                select(Board.id).where(
                    Board.project_id == pctx.project.id,
                    Board.workflow_id == wf.id,
                    Board.is_archived.is_(False),
                )
            )
        ).first()
        if active_board is not None:
            raise ConflictError(
                "Cannot archive a workflow actively attached to a non-archived board",
                code="workflow_in_use",
            )
        wf.is_archived = True
        await record_audit_event(
            self.db,
            action="WORKFLOW_ARCHIVED",
            resource_type="workflow",
            resource_id=str(wf.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id)},
        )
        await self.db.flush()
        out = self._to_workflow_read(await self._load_workflow(wf.id, pctx.project.id))
        await self.db.commit()
        return out

    # --- Statuses ---
    async def add_status(
        self, pctx: ProjectContext, workflow_id: uuid.UUID, payload: WorkflowStatusCreateRequest
    ) -> WorkflowStatusRead:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        if wf.is_archived:
            raise AppError("Archived workflow cannot be edited", code="workflow_archived")
        dup = next((s for s in wf.statuses if s.status_key == payload.status_key), None)
        if dup is not None:
            raise ConflictError(f"Status key '{payload.status_key}' already exists", code="duplicate_status_key")
        if payload.is_initial:
            for s in wf.statuses:
                s.is_initial = False
        st = WorkflowStatus(
            organization_id=pctx.org_ctx.organization.id,
            workflow_id=wf.id,
            name=payload.name.strip(),
            status_key=payload.status_key,
            category=payload.category,
            color=payload.color,
            position=payload.position,
            is_initial=payload.is_initial,
        )
        self.db.add(st)
        await self.db.flush()
        out = WorkflowStatusRead.model_validate(st)
        await self.db.commit()
        return out

    async def update_status(
        self,
        pctx: ProjectContext,
        workflow_id: uuid.UUID,
        status_id: uuid.UUID,
        payload: WorkflowStatusUpdateRequest,
    ) -> WorkflowStatusRead:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        st = next((s for s in wf.statuses if s.id == status_id), None)
        if st is None:
            raise NotFoundError("Workflow status not found", code="workflow_status_not_found")
        if payload.name is not None:
            st.name = payload.name.strip()
        if payload.category is not None:
            st.category = payload.category
        if payload.color is not None:
            st.color = payload.color
        if payload.position is not None:
            st.position = payload.position
        if payload.is_initial is True:
            for other in wf.statuses:
                other.is_initial = other.id == st.id
        await self.db.flush()
        out = WorkflowStatusRead.model_validate(st)
        await self.db.commit()
        return out

    async def delete_status(self, pctx: ProjectContext, workflow_id: uuid.UUID, status_id: uuid.UUID) -> None:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        st = next((s for s in wf.statuses if s.id == status_id), None)
        if st is None:
            raise NotFoundError("Workflow status not found", code="workflow_status_not_found")
        if len(wf.statuses) <= 1:
            raise ConflictError("Workflow must keep at least one status", code="workflow_status_required")
        issue_cnt = int(
            (
                await self.db.execute(
                    select(func.count(Issue.id)).where(
                        Issue.project_id == pctx.project.id,
                        Issue.status_id == status_id,
                        Issue.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        if issue_cnt > 0:
            raise ConflictError(
                "Cannot delete workflow status still used by existing issues",
                code="workflow_status_in_use",
            )
        await self.db.delete(st)
        await self.db.commit()

    # --- Transitions ---
    @staticmethod
    def _validate_roles(roles: list[str]) -> list[str]:
        valid = set(PROJECT_ROLE_LEVEL_MAP.keys())
        cleaned = [r.strip().upper() for r in roles if r and r.strip()]
        invalid = [r for r in cleaned if r not in valid]
        if invalid:
            raise AppError(f"Unknown role(s): {', '.join(invalid)}", code="invalid_transition_roles")
        return list(dict.fromkeys(cleaned))

    async def add_transition(
        self, pctx: ProjectContext, workflow_id: uuid.UUID, payload: WorkflowTransitionCreateRequest
    ) -> WorkflowTransitionRead:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        if wf.is_archived:
            raise AppError("Archived workflow cannot be edited", code="workflow_archived")
        st_ids = {s.id for s in wf.statuses}
        if payload.from_status_id is not None and payload.from_status_id not in st_ids:
            raise NotFoundError("Source status not found in this workflow", code="workflow_status_not_found")
        if payload.to_status_id not in st_ids:
            raise NotFoundError("Target status not found in this workflow", code="workflow_status_not_found")

        tr = WorkflowTransition(
            organization_id=pctx.org_ctx.organization.id,
            workflow_id=wf.id,
            name=payload.name.strip(),
            from_status_id=payload.from_status_id,
            to_status_id=payload.to_status_id,
            allowed_roles_json=self._validate_roles(payload.allowed_roles),
            required_fields_json=list(dict.fromkeys(payload.required_fields)),
            conditions_json=payload.conditions,
            validation_message=payload.validation_message.strip() if payload.validation_message else None,
            position=payload.position,
        )
        self.db.add(tr)
        await self.db.flush()
        out = self._to_transition_read(tr)
        await self.db.commit()
        return out

    async def update_transition(
        self,
        pctx: ProjectContext,
        workflow_id: uuid.UUID,
        transition_id: uuid.UUID,
        payload: WorkflowTransitionUpdateRequest,
    ) -> WorkflowTransitionRead:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        tr = next((t for t in wf.transitions if t.id == transition_id), None)
        if tr is None:
            raise NotFoundError("Workflow transition not found", code="workflow_transition_not_found")
        st_ids = {s.id for s in wf.statuses}
        if payload.name is not None:
            tr.name = payload.name.strip()
        if "from_status_id" in payload.model_fields_set:
            if payload.from_status_id is not None and payload.from_status_id not in st_ids:
                raise NotFoundError("Source status not in workflow", code="workflow_status_not_found")
            tr.from_status_id = payload.from_status_id
        if payload.to_status_id is not None:
            if payload.to_status_id not in st_ids:
                raise NotFoundError("Target status not in workflow", code="workflow_status_not_found")
            tr.to_status_id = payload.to_status_id
        if payload.allowed_roles is not None:
            tr.allowed_roles_json = self._validate_roles(payload.allowed_roles)
        if payload.required_fields is not None:
            tr.required_fields_json = list(dict.fromkeys(payload.required_fields))
        if payload.conditions is not None:
            tr.conditions_json = payload.conditions
        if "validation_message" in payload.model_fields_set:
            tr.validation_message = payload.validation_message.strip() if payload.validation_message else None
        if payload.position is not None:
            tr.position = payload.position
        await self.db.flush()
        out = self._to_transition_read(tr)
        await self.db.commit()
        return out

    async def delete_transition(
        self, pctx: ProjectContext, workflow_id: uuid.UUID, transition_id: uuid.UUID
    ) -> None:
        wf = await self._load_workflow(workflow_id, pctx.project.id)
        tr = next((t for t in wf.transitions if t.id == transition_id), None)
        if tr is None:
            raise NotFoundError("Workflow transition not found", code="workflow_transition_not_found")
        await self.db.delete(tr)
        await self.db.commit()

    # --- Transition Guard Evaluation ---
    async def _evaluate_transition_guards(
        self,
        *,
        transition: WorkflowTransition,
        issue: Issue,
        effective_role: str,
        actor_id: uuid.UUID,
    ) -> Optional[str]:
        """Return None if permitted, else human-readable failure reason."""
        allowed_roles = list(transition.allowed_roles_json or [])
        if allowed_roles and effective_role not in allowed_roles:
            return (
                transition.validation_message
                or f"Role '{effective_role}' is not allowed to perform transition '{transition.name}'"
            )

        conditions = dict(transition.conditions_json or {})
        if conditions.get("only_assignee") and issue.assignee_id != actor_id:
            return transition.validation_message or "Only the current assignee can perform this transition"

        if conditions.get("require_unblocked"):
            blocker_rows = (
                await self.db.execute(
                    select(Issue, WorkflowStatus)
                    .join(IssueLink, IssueLink.source_issue_id == Issue.id)
                    .outerjoin(WorkflowStatus, WorkflowStatus.id == Issue.status_id)
                    .where(
                        IssueLink.target_issue_id == issue.id,
                        IssueLink.link_type == "BLOCKS",
                        Issue.deleted_at.is_(None),
                        Issue.is_archived.is_(False),
                    )
                )
            ).all()
            unresolved = [
                b_issue.issue_key
                for b_issue, b_status in blocker_rows
                if (b_status.category if b_status else ("DONE" if b_issue.status in ("RESOLVED", "CLOSED") else "OPEN"))
                != "DONE"
            ]
            if unresolved:
                return (
                    transition.validation_message
                    or f"Issue is blocked by unresolved blocker(s): {', '.join(unresolved)}"
                )

        if conditions.get("disallow_subtasks_open"):
            sub_rows = (
                await self.db.execute(
                    select(Issue, WorkflowStatus)
                    .outerjoin(WorkflowStatus, WorkflowStatus.id == Issue.status_id)
                    .where(
                        Issue.parent_id == issue.id,
                        Issue.deleted_at.is_(None),
                        Issue.is_archived.is_(False),
                    )
                )
            ).all()
            open_subs = [
                s_iss.issue_key
                for s_iss, s_st in sub_rows
                if (s_st.category if s_st else ("DONE" if s_iss.status in ("RESOLVED", "CLOSED") else "OPEN"))
                != "DONE"
            ]
            if open_subs:
                return (
                    transition.validation_message
                    or f"All subtasks/children must be DONE first: {', '.join(open_subs)}"
                )

        # Required field validators
        req_fields = list(transition.required_fields_json or [])
        if req_fields:
            cf_defs: dict[str, CustomFieldDefinition] = {}
            cf_vals: dict[uuid.UUID, IssueCustomFieldValue] = {}
            if any(rf.startswith("custom:") for rf in req_fields):
                defs = (
                    await self.db.execute(
                        select(CustomFieldDefinition).where(
                            CustomFieldDefinition.project_id == issue.project_id,
                            CustomFieldDefinition.is_archived.is_(False),
                        )
                    )
                ).scalars().all()
                cf_defs = {d.field_key: d for d in defs}
                vals = (
                    await self.db.execute(
                        select(IssueCustomFieldValue).where(IssueCustomFieldValue.issue_id == issue.id)
                    )
                ).scalars().all()
                cf_vals = {v.field_id: v for v in vals}

            for rf in req_fields:
                if rf.startswith("custom:"):
                    fkey = rf.split(":", 1)[1]
                    defn = cf_defs.get(fkey)
                    val = extract_field_value(defn, cf_vals.get(defn.id)) if defn else None
                    if val is None or val == "" or (isinstance(val, list) and len(val) == 0):
                        return transition.validation_message or f"Required custom field '{fkey}' must be filled before transition"
                else:
                    attr_val = getattr(issue, rf, None)
                    if attr_val is None or (isinstance(attr_val, str) and not attr_val.strip()):
                        return transition.validation_message or f"Required field '{rf}' must be set before '{transition.name}'"
        return None

    async def validate_and_resolve_transition(
        self,
        *,
        project: Project,
        issue: Issue,
        effective_role: str,
        actor_id: uuid.UUID,
        target_status_key: Optional[str] = None,
        target_status_id: Optional[uuid.UUID] = None,
        workflow_id: Optional[uuid.UUID] = None,
    ) -> tuple[WorkflowStatus, WorkflowStatus]:
        """Validate workflow status transition against rules, roles, conditions, and required fields."""
        wf_id = workflow_id
        if wf_id is None and issue.status_id is not None:
            curr_st = (
                await self.db.execute(select(WorkflowStatus).where(WorkflowStatus.id == issue.status_id))
            ).scalar_one_or_none()
            if curr_st is not None:
                wf_id = curr_st.workflow_id

        if wf_id is not None:
            wf = await self._load_workflow(wf_id, project.id)
        else:
            wf = await self.ensure_project_default_workflow(project, actor_id)

        by_id = {s.id: s for s in wf.statuses}
        by_key = {s.status_key: s for s in wf.statuses}

        from_status = by_id.get(issue.status_id) if issue.status_id else None
        if from_status is None:
            from_status = by_key.get(issue.status) or sorted(wf.statuses, key=lambda x: x.position)[0]

        to_status: Optional[WorkflowStatus] = None
        if target_status_id is not None:
            to_status = by_id.get(target_status_id)
        elif target_status_key is not None:
            to_status = by_key.get(target_status_key.strip().upper())

        if to_status is None:
            raise AppError(
                "Target status is not defined in the active workflow",
                code="workflow_invalid_status",
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        if from_status.id == to_status.id:
            return from_status, to_status

        specific = [
            t for t in wf.transitions if t.from_status_id == from_status.id and t.to_status_id == to_status.id
        ]
        wildcard = [t for t in wf.transitions if t.from_status_id is None and t.to_status_id == to_status.id]
        candidates = specific or wildcard
        if not candidates:
            raise AppError(
                f"Transition from '{from_status.status_key}' to '{to_status.status_key}' is not allowed by workflow '{wf.name}'",
                code="workflow_transition_denied",
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        last_reason: Optional[str] = None
        for tr in candidates:
            err = await self._evaluate_transition_guards(
                transition=tr,
                issue=issue,
                effective_role=effective_role,
                actor_id=actor_id,
            )
            if err is None:
                return from_status, to_status
            last_reason = err

        # Role error returns 403 when caused by allowed_roles mismatch
        if any(effective_role not in (t.allowed_roles_json or []) and (t.allowed_roles_json or []) for t in candidates):
            raise ForbiddenError(last_reason or "Role is not permitted for this transition", code="workflow_transition_role_denied")

        raise AppError(
            last_reason or "Workflow transition validation failed",
            code="workflow_validation_failed",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    async def list_available_transitions(
        self, pctx: ProjectContext, issue: Issue
    ) -> list[AvailableTransitionRead]:
        wf = (
            await self._load_workflow(
                (
                    await self.db.execute(
                        select(WorkflowStatus.workflow_id).where(WorkflowStatus.id == issue.status_id)
                    )
                ).scalar_one_or_none()
                or (await self.ensure_project_default_workflow(pctx.project, pctx.org_ctx.user.id)).id,
                pctx.project.id,
            )
        )
        by_id = {s.id: s for s in wf.statuses}
        by_key = {s.status_key: s for s in wf.statuses}
        curr = by_id.get(issue.status_id) if issue.status_id else by_key.get(issue.status)
        curr_id = curr.id if curr else None

        relevant = [
            t
            for t in sorted(wf.transitions, key=lambda x: x.position)
            if (t.from_status_id is None or t.from_status_id == curr_id) and t.to_status_id != curr_id
        ]
        out: list[AvailableTransitionRead] = []
        seen_to: set[uuid.UUID] = set()
        for t in relevant:
            if t.to_status_id in seen_to:
                continue
            target_st = by_id.get(t.to_status_id)
            if target_st is None:
                continue
            reason = await self._evaluate_transition_guards(
                transition=t,
                issue=issue,
                effective_role=pctx.effective_role,
                actor_id=pctx.org_ctx.user.id,
            )
            seen_to.add(t.to_status_id)
            out.append(
                AvailableTransitionRead(
                    transition_id=t.id,
                    name=t.name,
                    to_status=WorkflowStatusRead.model_validate(target_st),
                    allowed=(reason is None),
                    reason=reason,
                )
            )
        return out
