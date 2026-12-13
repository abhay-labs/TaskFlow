from typing import Optional
import uuid
from fastapi import Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.modules.auth.models import User
from app.modules.boards.models import Board, BoardColumn, BoardMembership
from app.modules.boards.schemas import (
    BacklogReorderRequest,
    BacklogReorderResponse,
    BoardColumnIssuesRead,
    BoardColumnRead,
    BoardColumnsReorderRequest,
    BoardColumnUpdateRequest,
    BoardCreateRequest,
    BoardMemberAddRequest,
    BoardMemberRead,
    BoardMoveIssueRequest,
    BoardMoveIssueResponse,
    BoardRead,
    BoardSprintSummary,
    BoardUpdateRequest,
    BoardViewRead,
    BoardWarningRead,
)
from app.modules.issues.history import record_issue_history
from app.modules.issues.resolution import sync_issue_resolved_at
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
    Issue,
    IssueComponent,
    IssueCustomFieldValue,
    IssueLabel,
)
from app.modules.issues.service import IssueService
from app.modules.notifications.audit import record_audit_event
from app.modules.projects.dependencies import ProjectContext, load_project_context
from app.modules.reports.cache import ReportsCache
from app.modules.projects.models import Project, ProjectMembership
from app.modules.sprints.models import Sprint
from app.modules.workflows.models import WorkflowStatus
from app.modules.workflows.service import WorkflowService
from app.websocket.publisher import publish_realtime_event

MIN_RANK_GAP = 1e-4
DEFAULT_RANK_STEP = 1000.0


class BoardService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _to_column_read(col: BoardColumn) -> BoardColumnRead:
        parsed_ids: list[uuid.UUID] = []
        for raw_id in (col.status_ids_json or []):
            try:
                parsed_ids.append(uuid.UUID(str(raw_id)))
            except ValueError:
                continue
        return BoardColumnRead(
            id=col.id,
            organization_id=col.organization_id,
            board_id=col.board_id,
            name=col.name,
            position=col.position,
            wip_limit=col.wip_limit,
            status_ids=parsed_ids,
            created_at=col.created_at,
            updated_at=col.updated_at,
        )

    @classmethod
    def _to_board_read(cls, board: Board) -> BoardRead:
        return BoardRead(
            id=board.id,
            organization_id=board.organization_id,
            project_id=board.project_id,
            name=board.name,
            description=board.description,
            board_type=board.board_type,
            workflow_id=board.workflow_id,
            visibility=board.visibility,
            filter_config=dict(board.filter_config_json or {}),
            is_default=board.is_default,
            is_archived=board.is_archived,
            columns=[
                cls._to_column_read(c)
                for c in sorted(board.columns or [], key=lambda x: x.position)
            ],
            created_at=board.created_at,
            updated_at=board.updated_at,
        )

    async def _load_board(self, board_id: uuid.UUID, organization_id: uuid.UUID) -> Board:
        board = (
            await self.db.execute(
                select(Board)
                .execution_options(populate_existing=True)
                .options(selectinload(Board.columns), selectinload(Board.memberships))
                .where(Board.id == board_id, Board.organization_id == organization_id)
            )
        ).scalar_one_or_none()
        if board is None:
            raise NotFoundError("Board not found", code="board_not_found")
        return board

    async def assert_board_access(self, pctx: ProjectContext, board: Board) -> None:
        if board.project_id != pctx.project.id or board.organization_id != pctx.org_ctx.organization.id:
            raise NotFoundError("Board not found", code="board_not_found")

        if board.visibility == "INTERNAL_ONLY" and pctx.effective_role == "GUEST":
            raise ForbiddenError(
                "External guests cannot access internal-only boards",
                code="guest_board_denied",
            )

        if board.visibility == "PRIVATE":
            if project_role_has_permission(pctx.effective_role, ProjectPermission.MANAGE_BOARDS):
                return
            is_member = any(m.user_id == pctx.org_ctx.user.id for m in (board.memberships or []))
            if not is_member:
                raise ForbiddenError(
                    "You do not have membership on this private board",
                    code="board_access_denied",
                )

    async def list_project_boards(
        self, pctx: ProjectContext, *, include_archived: bool = False
    ) -> list[BoardRead]:
        await WorkflowService(self.db).ensure_project_default_workflow(
            pctx.project, pctx.org_ctx.user.id
        )
        filters = [
            Board.project_id == pctx.project.id,
            Board.organization_id == pctx.org_ctx.organization.id,
        ]
        if not include_archived:
            filters.append(Board.is_archived.is_(False))
        boards = list(
            (
                await self.db.execute(
                    select(Board)
                    .options(selectinload(Board.columns), selectinload(Board.memberships))
                    .where(*filters)
                    .order_by(Board.is_default.desc(), Board.created_at.asc())
                )
            ).scalars().all()
        )
        visible: list[BoardRead] = []
        can_manage = project_role_has_permission(pctx.effective_role, ProjectPermission.MANAGE_BOARDS)
        for b in boards:
            if b.visibility == "INTERNAL_ONLY" and pctx.effective_role == "GUEST":
                continue
            if b.visibility == "PRIVATE" and not can_manage:
                if not any(m.user_id == pctx.org_ctx.user.id for m in b.memberships):
                    continue
            visible.append(self._to_board_read(b))
        return visible

    async def create_board(
        self,
        pctx: ProjectContext,
        payload: BoardCreateRequest,
        request: Optional[Request] = None,
    ) -> BoardRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot create boards", code="project_archived")

        wf_service = WorkflowService(self.db)
        default_wf = await wf_service.ensure_project_default_workflow(
            pctx.project, pctx.org_ctx.user.id
        )
        wf_id = payload.workflow_id or default_wf.id
        wf = await wf_service._load_workflow(wf_id, pctx.project.id)
        if wf.is_archived:
            raise AppError("Cannot bind board to an archived workflow", code="workflow_archived")

        if payload.is_default:
            others = (
                await self.db.execute(
                    select(Board).where(
                        Board.project_id == pctx.project.id,
                        Board.is_default.is_(True),
                    )
                )
            ).scalars().all()
            for o in others:
                o.is_default = False

        board = Board(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            board_type=payload.board_type,
            workflow_id=wf.id,
            visibility=payload.visibility,
            filter_config_json=dict(payload.filter_config or {}),
            is_default=payload.is_default,
            created_by_id=pctx.org_ctx.user.id,
        )
        self.db.add(board)
        await self.db.flush()

        valid_status_ids = {s.id for s in wf.statuses}
        if payload.columns:
            for idx, col_in in enumerate(payload.columns):
                for sid in col_in.status_ids:
                    if sid not in valid_status_ids:
                        raise AppError(
                            f"Status {sid} does not belong to workflow '{wf.name}'",
                            code="invalid_column_status",
                        )
                self.db.add(
                    BoardColumn(
                        organization_id=pctx.org_ctx.organization.id,
                        board_id=board.id,
                        name=col_in.name.strip(),
                        position=col_in.position if col_in.position is not None else idx,
                        wip_limit=col_in.wip_limit,
                        status_ids_json=[str(sid) for sid in col_in.status_ids],
                    )
                )
        else:
            sorted_st = sorted(wf.statuses, key=lambda x: x.position)
            for idx, st in enumerate(sorted_st):
                self.db.add(
                    BoardColumn(
                        organization_id=pctx.org_ctx.organization.id,
                        board_id=board.id,
                        name=st.name,
                        position=idx,
                        status_ids_json=[str(st.id)],
                    )
                )

        if board.visibility == "PRIVATE":
            self.db.add(
                BoardMembership(
                    organization_id=pctx.org_ctx.organization.id,
                    board_id=board.id,
                    user_id=pctx.org_ctx.user.id,
                    role="ADMIN",
                )
            )

        await record_audit_event(
            self.db,
            action="BOARD_CREATED",
            resource_type="board",
            resource_id=str(board.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"name": board.name, "board_type": board.board_type, "visibility": board.visibility},
        )
        await self.db.flush()
        loaded = await self._load_board(board.id, pctx.org_ctx.organization.id)
        out = self._to_board_read(loaded)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(pctx.org_ctx.organization.id, pctx.project.id)
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "created"},
        )
        return out

    async def get_board_detail(self, org_ctx, board_id: uuid.UUID) -> BoardRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        await self.assert_board_access(pctx, board)
        return self._to_board_read(board)

    async def update_board(
        self,
        org_ctx,
        board_id: uuid.UUID,
        payload: BoardUpdateRequest,
        request: Optional[Request] = None,
    ) -> BoardRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        if board.is_archived or pctx.project.is_archived:
            raise AppError("Archived board or project cannot be modified", code="record_archived")

        if payload.name is not None:
            board.name = payload.name.strip()
        if "description" in payload.model_fields_set:
            board.description = payload.description.strip() if payload.description else None
        if payload.visibility is not None:
            board.visibility = payload.visibility
            if payload.visibility == "PRIVATE":
                existing_mem = any(m.user_id == org_ctx.user.id for m in board.memberships)
                if not existing_mem:
                    self.db.add(
                        BoardMembership(
                            organization_id=org_ctx.organization.id,
                            board_id=board.id,
                            user_id=org_ctx.user.id,
                            role="ADMIN",
                        )
                    )
        if payload.workflow_id is not None:
            wf = await WorkflowService(self.db)._load_workflow(payload.workflow_id, pctx.project.id)
            if wf.is_archived:
                raise AppError("Cannot assign an archived workflow", code="workflow_archived")
            board.workflow_id = wf.id
        if payload.filter_config is not None:
            board.filter_config_json = dict(payload.filter_config)
        if payload.is_default is not None and payload.is_default:
            others = (
                await self.db.execute(
                    select(Board).where(Board.project_id == pctx.project.id, Board.id != board.id)
                )
            ).scalars().all()
            for o in others:
                o.is_default = False
            board.is_default = True
        elif payload.is_default is False:
            board.is_default = False

        await record_audit_event(
            self.db,
            action="BOARD_UPDATED",
            resource_type="board",
            resource_id=str(board.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
        )
        await self.db.flush()
        loaded = await self._load_board(board.id, org_ctx.organization.id)
        out = self._to_board_read(loaded)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, board.project_id)
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "updated"},
        )
        return out

    async def set_archived(self, org_ctx, board_id: uuid.UUID, archive: bool) -> BoardRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        if archive and board.is_default:
            raise ConflictError("Default board cannot be archived", code="default_board_locked")
        board.is_archived = archive
        await self.db.flush()
        loaded = await self._load_board(board.id, org_ctx.organization.id)
        out = self._to_board_read(loaded)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, board.project_id)
        return out

    # --- Columns ---
    async def create_column(
        self, org_ctx, board_id: uuid.UUID, name: str, wip_limit: Optional[int], status_ids: list[uuid.UUID], position: Optional[int]
    ) -> BoardColumnRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        if board.is_archived:
            raise AppError("Archived board cannot be modified", code="record_archived")

        wf_id = board.workflow_id
        if wf_id:
            wf = await WorkflowService(self.db)._load_workflow(wf_id, board.project_id)
            valid_ids = {s.id for s in wf.statuses}
            for sid in status_ids:
                if sid not in valid_ids:
                    raise AppError("Status does not belong to board workflow", code="invalid_column_status")

        next_pos = position if position is not None else len(board.columns)
        col = BoardColumn(
            organization_id=org_ctx.organization.id,
            board_id=board.id,
            name=name.strip(),
            wip_limit=wip_limit,
            status_ids_json=[str(sid) for sid in status_ids],
            position=next_pos,
        )
        self.db.add(col)
        await self.db.flush()
        out = self._to_column_read(col)
        await self.db.commit()
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=board.project_id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "column_created"},
        )
        return out

    async def update_column(
        self, org_ctx, board_id: uuid.UUID, column_id: uuid.UUID, payload: BoardColumnUpdateRequest
    ) -> BoardColumnRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        col = next((c for c in board.columns if c.id == column_id), None)
        if col is None:
            raise NotFoundError("Board column not found", code="board_column_not_found")

        if payload.name is not None:
            col.name = payload.name.strip()
        if payload.clear_wip_limit:
            col.wip_limit = None
        elif payload.wip_limit is not None:
            col.wip_limit = payload.wip_limit
        if payload.position is not None:
            col.position = payload.position
        if payload.status_ids is not None:
            if board.workflow_id:
                wf = await WorkflowService(self.db)._load_workflow(board.workflow_id, board.project_id)
                valid_ids = {s.id for s in wf.statuses}
                for sid in payload.status_ids:
                    if sid not in valid_ids:
                        raise AppError("Status does not belong to board workflow", code="invalid_column_status")
            col.status_ids_json = [str(sid) for sid in payload.status_ids]

        await self.db.flush()
        out = self._to_column_read(col)
        await self.db.commit()
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=board.project_id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "column_updated"},
        )
        return out

    async def reorder_columns(
        self, org_ctx, board_id: uuid.UUID, payload: BoardColumnsReorderRequest
    ) -> list[BoardColumnRead]:
        board = await self._load_board(board_id, org_ctx.organization.id)
        await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        col_map = {c.id: c for c in board.columns}
        if set(payload.column_ids) != set(col_map.keys()) or len(payload.column_ids) != len(col_map):
            raise AppError("column_ids must match all columns on this board", code="invalid_column_reorder")
        for idx, cid in enumerate(payload.column_ids):
            col_map[cid].position = idx
        await self.db.flush()
        out = [self._to_column_read(col_map[cid]) for cid in payload.column_ids]
        await self.db.commit()
        return out

    async def delete_column(self, org_ctx, board_id: uuid.UUID, column_id: uuid.UUID) -> None:
        board = await self._load_board(board_id, org_ctx.organization.id)
        await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        if len(board.columns) <= 1:
            raise ConflictError("Board must keep at least one column", code="board_column_required")
        col = next((c for c in board.columns if c.id == column_id), None)
        if col is None:
            raise NotFoundError("Board column not found", code="board_column_not_found")
        await self.db.delete(col)
        await self.db.commit()

    # --- Board Members (PRIVATE boards) ---
    async def list_members(self, org_ctx, board_id: uuid.UUID) -> list[BoardMemberRead]:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        await self.assert_board_access(pctx, board)
        rows = (
            await self.db.execute(
                select(BoardMembership)
                .options(selectinload(BoardMembership.user))
                .where(BoardMembership.board_id == board.id)
                .order_by(BoardMembership.joined_at.asc())
            )
        ).scalars().all()
        hide_email = pctx.effective_role == "GUEST"
        return [
            BoardMemberRead(
                id=r.id,
                board_id=r.board_id,
                user_id=r.user_id,
                full_name=r.user.full_name,
                email=None if hide_email else r.user.email,
                role=r.role,
                joined_at=r.joined_at,
            )
            for r in rows
        ]

    async def add_member(
        self, org_ctx, board_id: uuid.UUID, payload: BoardMemberAddRequest
    ) -> BoardMemberRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        proj_mem = (
            await self.db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == pctx.project.id,
                    ProjectMembership.user_id == payload.user_id,
                )
            )
        ).scalar_one_or_none()
        if proj_mem is None:
            raise AppError("User must be a member of the project first", code="not_project_member")
        if board.visibility == "INTERNAL_ONLY" and proj_mem.role == "GUEST":
            raise ForbiddenError("External guests cannot be added to internal-only boards", code="guest_board_denied")

        existing = (
            await self.db.execute(
                select(BoardMembership).where(
                    BoardMembership.board_id == board.id,
                    BoardMembership.user_id == payload.user_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.role = payload.role
            mem = existing
        else:
            mem = BoardMembership(
                organization_id=org_ctx.organization.id,
                board_id=board.id,
                user_id=payload.user_id,
                role=payload.role,
            )
            self.db.add(mem)
        await self.db.flush()
        loaded = (
            await self.db.execute(
                select(BoardMembership)
                .options(selectinload(BoardMembership.user))
                .where(BoardMembership.id == mem.id)
            )
        ).scalar_one()
        out = BoardMemberRead(
            id=loaded.id,
            board_id=loaded.board_id,
            user_id=loaded.user_id,
            full_name=loaded.user.full_name,
            email=loaded.user.email,
            role=loaded.role,
            joined_at=loaded.joined_at,
        )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, board.project_id)
        return out

    async def remove_member(self, org_ctx, board_id: uuid.UUID, user_id: uuid.UUID) -> None:
        board = await self._load_board(board_id, org_ctx.organization.id)
        await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_BOARDS)
        mem = (
            await self.db.execute(
                select(BoardMembership).where(
                    BoardMembership.board_id == board.id,
                    BoardMembership.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if mem is None:
            raise NotFoundError("Board membership not found", code="board_member_not_found")
        await self.db.delete(mem)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, board.project_id)

    # --- Board View + Soft WIP Evaluation ---
    @staticmethod
    def _evaluate_column_warnings(
        columns: list[BoardColumn], column_issue_counts: dict[uuid.UUID, int]
    ) -> list[BoardWarningRead]:
        warnings: list[BoardWarningRead] = []
        for col in columns:
            count = column_issue_counts.get(col.id, 0)
            if col.wip_limit is not None and count > col.wip_limit:
                warnings.append(
                    BoardWarningRead(
                        code="WIP_LIMIT_EXCEEDED",
                        column_id=col.id,
                        column_name=col.name,
                        current_count=count,
                        wip_limit=col.wip_limit,
                        message=f"Column '{col.name}' has {count} issues (soft WIP limit: {col.wip_limit}).",
                    )
                )
        return warnings

    async def get_board_view(
        self,
        org_ctx,
        board_id: uuid.UUID,
        *,
        q: Optional[str] = None,
        assignee_id: Optional[uuid.UUID] = None,
        issue_type: Optional[str] = None,
        priority: Optional[str] = None,
        label_id: Optional[uuid.UUID] = None,
        sprint_id: Optional[uuid.UUID] = None,
    ) -> BoardViewRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        await self.assert_board_access(pctx, board)

        wf_service = WorkflowService(self.db)
        wf = (
            await wf_service._load_workflow(board.workflow_id, pctx.project.id)
            if board.workflow_id
            else await wf_service.ensure_project_default_workflow(pctx.project, org_ctx.user.id)
        )

        sprints = list(
            (
                await self.db.execute(
                    select(Sprint)
                    .where(
                        Sprint.board_id == board.id,
                        Sprint.organization_id == org_ctx.organization.id,
                        Sprint.status.in_(["ACTIVE", "PLANNED"]),
                    )
                    .order_by(Sprint.created_at.asc())
                )
            ).scalars().all()
        )
        active_sprint = next((s for s in sprints if s.status == "ACTIVE"), None)
        planned_sprints = [s for s in sprints if s.status == "PLANNED"]

        filters = [
            Issue.organization_id == org_ctx.organization.id,
            Issue.project_id == pctx.project.id,
            Issue.deleted_at.is_(None),
            Issue.is_archived.is_(False),
        ]
        if board.board_type == "SCRUM":
            eff_sprint_id = sprint_id if sprint_id is not None else (active_sprint.id if active_sprint else None)
            if eff_sprint_id is None:
                # No active sprint selected: return empty columns cleanly with active_sprint=None
                sorted_cols = sorted(board.columns, key=lambda c: c.position)
                return BoardViewRead(
                    board=self._to_board_read(board),
                    workflow=wf_service._to_workflow_read(wf),
                    columns=[
                        BoardColumnIssuesRead(
                            column=self._to_column_read(c),
                            issue_count=0,
                            wip_exceeded=False,
                            issues=[],
                        )
                        for c in sorted_cols
                    ],
                    warnings=[],
                    active_sprint=None,
                    planned_sprints=[
                        BoardSprintSummary(
                            id=s.id, name=s.name, goal=s.goal, status=s.status, start_date=s.start_date, end_date=s.end_date
                        )
                        for s in planned_sprints
                    ],
                )
            filters.append(Issue.sprint_id == eff_sprint_id)
        elif sprint_id is not None:
            filters.append(Issue.sprint_id == sprint_id)

        if assignee_id is not None:
            filters.append(Issue.assignee_id == assignee_id)
        if issue_type is not None:
            filters.append(Issue.issue_type == issue_type)
        if priority is not None:
            filters.append(Issue.priority == priority)
        if label_id is not None:
            filters.append(Issue.id.in_(select(IssueLabel.issue_id).where(IssueLabel.label_id == label_id)))
        if q and q.strip():
            pat = f"%{q.strip()}%"
            filters.append(or_(Issue.issue_key.ilike(pat), Issue.summary.ilike(pat)))

        rows = list(
            (
                await self.db.execute(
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
                    .order_by(Issue.rank_order.asc(), Issue.issue_number.asc())
                )
            ).scalars().all()
        )

        issue_service = IssueService(self.db)
        project_defs = await issue_service._get_project_defs(pctx.project.id)
        hide_emails = pctx.effective_role == "GUEST"

        sorted_cols = sorted(board.columns, key=lambda c: c.position)
        status_to_col: dict[uuid.UUID, uuid.UUID] = {}
        for col in sorted_cols:
            for sid_str in (col.status_ids_json or []):
                try:
                    status_to_col[uuid.UUID(str(sid_str))] = col.id
                except ValueError:
                    continue

        grouped: dict[uuid.UUID, list] = {c.id: [] for c in sorted_cols}
        for row in rows:
            cid = status_to_col.get(row.status_id) if row.status_id else None
            if cid is not None and cid in grouped:
                grouped[cid].append(
                    issue_service._serialize_issue(row, hide_emails=hide_emails, project_defs=project_defs)
                )

        col_counts = {c.id: len(grouped[c.id]) for c in sorted_cols}
        warnings = self._evaluate_column_warnings(sorted_cols, col_counts)

        return BoardViewRead(
            board=self._to_board_read(board),
            workflow=wf_service._to_workflow_read(wf),
            columns=[
                BoardColumnIssuesRead(
                    column=self._to_column_read(c),
                    issue_count=len(grouped[c.id]),
                    wip_exceeded=(c.wip_limit is not None and len(grouped[c.id]) > c.wip_limit),
                    issues=grouped[c.id],
                )
                for c in sorted_cols
            ],
            warnings=warnings,
            active_sprint=(
                BoardSprintSummary(
                    id=active_sprint.id,
                    name=active_sprint.name,
                    goal=active_sprint.goal,
                    status=active_sprint.status,
                    start_date=active_sprint.start_date,
                    end_date=active_sprint.end_date,
                )
                if active_sprint
                else None
            ),
            planned_sprints=[
                BoardSprintSummary(
                    id=s.id, name=s.name, goal=s.goal, status=s.status, start_date=s.start_date, end_date=s.end_date
                )
                for s in planned_sprints
            ],
        )

    async def _compute_fractional_rank(
        self,
        *,
        project_id: uuid.UUID,
        organization_id: uuid.UUID,
        issue: Issue,
        scope_status_ids: Optional[list[uuid.UUID]],
        scope_sprint_id: Optional[uuid.UUID],
        before_issue_id: Optional[uuid.UUID],
        after_issue_id: Optional[uuid.UUID],
        null_sprint_only: bool = False,
    ) -> float:
        filters = [
            Issue.project_id == project_id,
            Issue.organization_id == organization_id,
            Issue.deleted_at.is_(None),
            Issue.is_archived.is_(False),
            Issue.id != issue.id,
        ]
        if scope_status_ids is not None and len(scope_status_ids) > 0:
            filters.append(Issue.status_id.in_(scope_status_ids))
        if scope_sprint_id is not None:
            filters.append(Issue.sprint_id == scope_sprint_id)
        elif null_sprint_only:
            filters.append(Issue.sprint_id.is_(None))

        siblings = list(
            (
                await self.db.execute(
                    select(Issue)
                    .where(*filters)
                    .order_by(Issue.rank_order.asc(), Issue.issue_number.asc())
                    .with_for_update()
                )
            ).scalars().all()
        )
        if not siblings:
            return DEFAULT_RANK_STEP

        by_id = {s.id: idx for idx, s in enumerate(siblings)}

        if after_issue_id is not None and after_issue_id not in by_id:
            if after_issue_id != issue.id:
                raise AppError("Neighbor after_issue_id not in target list", code="invalid_rank_neighbor")
        if before_issue_id is not None and before_issue_id not in by_id:
            if before_issue_id != issue.id:
                raise AppError("Neighbor before_issue_id not in target list", code="invalid_rank_neighbor")

        prev_rank: Optional[float] = None
        next_rank: Optional[float] = None

        if after_issue_id in by_id and before_issue_id in by_id:
            p_idx = by_id[after_issue_id]
            n_idx = by_id[before_issue_id]
            if p_idx < n_idx:
                prev_rank = siblings[p_idx].rank_order
                next_rank = siblings[n_idx].rank_order
            else:
                prev_rank = siblings[n_idx].rank_order
                next_rank = siblings[p_idx].rank_order
        elif after_issue_id in by_id:
            p_idx = by_id[after_issue_id]
            prev_rank = siblings[p_idx].rank_order
            next_rank = siblings[p_idx + 1].rank_order if p_idx + 1 < len(siblings) else None
        elif before_issue_id in by_id:
            n_idx = by_id[before_issue_id]
            next_rank = siblings[n_idx].rank_order
            prev_rank = siblings[n_idx - 1].rank_order if n_idx - 1 >= 0 else None
        else:
            return siblings[-1].rank_order + DEFAULT_RANK_STEP

        if prev_rank is not None and next_rank is not None:
            if abs(next_rank - prev_rank) < MIN_RANK_GAP:
                for i, sib in enumerate(siblings):
                    sib.rank_order = float((i + 1) * DEFAULT_RANK_STEP)
                if after_issue_id in by_id:
                    idx = by_id[after_issue_id]
                    prev_rank = siblings[idx].rank_order
                    next_rank = siblings[idx + 1].rank_order if idx + 1 < len(siblings) else prev_rank + DEFAULT_RANK_STEP
                elif before_issue_id in by_id:
                    idx = by_id[before_issue_id]
                    next_rank = siblings[idx].rank_order
                    prev_rank = siblings[idx - 1].rank_order if idx - 1 >= 0 else 0.0
            return (prev_rank + next_rank) / 2.0

        if prev_rank is None and next_rank is not None:
            if next_rank <= MIN_RANK_GAP:
                for i, sib in enumerate(siblings):
                    sib.rank_order = float((i + 2) * DEFAULT_RANK_STEP)
                return DEFAULT_RANK_STEP
            return next_rank / 2.0

        assert prev_rank is not None
        return prev_rank + DEFAULT_RANK_STEP

    async def move_issue(
        self, org_ctx, board_id: uuid.UUID, payload: BoardMoveIssueRequest
    ) -> BoardMoveIssueResponse:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MOVE_ISSUE)
        await self.assert_board_access(pctx, board)

        if pctx.project.is_archived or board.is_archived:
            raise AppError("Archived project or board cannot move issues", code="record_archived")

        issue_service = IssueService(self.db)
        issue = await issue_service._load_issue_full(payload.issue_id, org_ctx.organization.id)
        if issue is None or issue.project_id != pctx.project.id:
            raise NotFoundError("Issue not found in this project", code="issue_not_found")
        if issue.is_archived:
            raise AppError("Archived issue cannot be moved", code="record_archived")

        if payload.expected_version is not None and issue.version != payload.expected_version:
            raise ConflictError(
                "Issue was modified concurrently; refresh and retry",
                code="issue_version_conflict",
            )

        target_col = next((c for c in board.columns if c.id == payload.target_column_id), None)
        if target_col is None:
            raise NotFoundError("Target board column not found", code="board_column_not_found")

        col_status_ids = [uuid.UUID(str(s)) for s in (target_col.status_ids_json or [])]
        if payload.target_status_id is not None:
            if col_status_ids and payload.target_status_id not in col_status_ids:
                raise AppError(
                    "Target status is not mapped to destination column",
                    code="invalid_column_status",
                )
            chosen_status_id = payload.target_status_id
        elif issue.status_id in col_status_ids:
            chosen_status_id = issue.status_id
        elif col_status_ids:
            chosen_status_id = col_status_ids[0]
        else:
            raise AppError("Target column has no mapped workflow statuses", code="column_unmapped")

        old_status = issue.status
        status_changed = issue.status_id != chosen_status_id
        if status_changed:
            _from_st, to_st = await WorkflowService(self.db).validate_and_resolve_transition(
                project=pctx.project,
                issue=issue,
                effective_role=pctx.effective_role,
                actor_id=org_ctx.user.id,
                target_status_id=chosen_status_id,
                workflow_id=board.workflow_id,
            )
            issue.status = to_st.status_key
            issue.status_id = to_st.id
            sync_issue_resolved_at(issue, target_category=to_st.category)
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="STATUS_CHANGED",
                field_name="status",
                old_value=old_status,
                new_value=to_st.status_key,
                metadata={"board_id": str(board.id), "column_id": str(target_col.id)},
            )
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
                    "old_status": old_status,
                    "new_status": to_st.status_key,
                    "visibility": "EXTERNAL",
                },
                idempotency_key=build_outbox_idempotency_key(
                    "ISSUE_STATUS_CHANGED",
                    "issue",
                    issue.id,
                    f"v{issue.version + 1}",
                    old_status,
                    to_st.status_key,
                ),
            )

        if "sprint_id" in payload.model_fields_set and payload.sprint_id != issue.sprint_id:
            if payload.sprint_id is not None:
                sprint = (
                    await self.db.execute(
                        select(Sprint).where(
                            Sprint.id == payload.sprint_id,
                            Sprint.board_id == board.id,
                            Sprint.organization_id == org_ctx.organization.id,
                        )
                    )
                ).scalar_one_or_none()
                if sprint is None or sprint.status in {"COMPLETED", "CANCELLED"}:
                    raise AppError("Invalid or closed sprint", code="invalid_sprint")
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="SPRINT_CHANGED",
                field_name="sprint_id",
                old_value=str(issue.sprint_id) if issue.sprint_id else None,
                new_value=str(payload.sprint_id) if payload.sprint_id else None,
            )
            issue.sprint_id = payload.sprint_id

        new_rank = await self._compute_fractional_rank(
            project_id=pctx.project.id,
            organization_id=org_ctx.organization.id,
            issue=issue,
            scope_status_ids=col_status_ids,
            scope_sprint_id=issue.sprint_id,
            before_issue_id=payload.before_issue_id,
            after_issue_id=payload.after_issue_id,
        )
        issue.rank_order = new_rank
        issue.version += 1
        issue.updated_by_id = org_ctx.user.id

        await record_issue_history(
            self.db,
            organization_id=issue.organization_id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=org_ctx.user.id,
            event_type="ISSUE_MOVED",
            field_name="board_column",
            new_value=target_col.name,
            metadata={
                "board_id": str(board.id),
                "column_id": str(target_col.id),
                "rank_order": new_rank,
            },
        )
        await self.db.flush()

        # Soft WIP count calculation after persisting move
        sorted_cols = sorted(board.columns, key=lambda c: c.position)
        col_counts: dict[uuid.UUID, int] = {}
        for col in sorted_cols:
            sids = [uuid.UUID(str(s)) for s in (col.status_ids_json or [])]
            if not sids:
                col_counts[col.id] = 0
                continue
            c_filters = [
                Issue.organization_id == org_ctx.organization.id,
                Issue.project_id == pctx.project.id,
                Issue.deleted_at.is_(None),
                Issue.is_archived.is_(False),
                Issue.status_id.in_(sids),
            ]
            if board.board_type == "SCRUM" and issue.sprint_id is not None:
                c_filters.append(Issue.sprint_id == issue.sprint_id)
            col_counts[col.id] = int(
                (await self.db.execute(select(func.count(Issue.id)).where(*c_filters))).scalar_one()
            )

        warnings = self._evaluate_column_warnings(sorted_cols, col_counts)

        refreshed = await issue_service._load_issue_full(issue.id, issue.organization_id)
        project_defs = await issue_service._get_project_defs(issue.project_id)
        serialized = issue_service._serialize_issue(
            refreshed,  # type: ignore[arg-type]
            hide_emails=(pctx.effective_role == "GUEST"),
            project_defs=project_defs,
        )
        if status_changed:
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
                    "old_status": old_status,
                    "new_status": issue.status,
                },
                idempotency_key=build_automation_idempotency_key(
                    "ISSUE_STATUS_CHANGED", "issue", issue.id, f"v{issue.version}", issue.status
                ),
            )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)
        if status_changed:
            dispatch_notification_outbox(org_ctx.organization.id)
            dispatch_automation_outbox(org_ctx.organization.id)

        vis = "INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL"
        await publish_realtime_event(
            event_type="ISSUE_MOVED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility=vis,
            payload={
                "issue_id": str(issue.id),
                "issue_key": issue.issue_key,
                "board_id": str(board.id),
                "target_column_id": str(target_col.id),
                "status": issue.status,
                "rank_order": issue.rank_order,
                "version": issue.version,
                "warnings": [w.model_dump(mode="json") for w in warnings],
            },
        )
        if status_changed:
            await publish_realtime_event(
                event_type="ISSUE_STATUS_CHANGED",
                organization_id=org_ctx.organization.id,
                project_id=pctx.project.id,
                board_id=board.id,
                visibility=vis,
                payload={
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "old_status": old_status,
                    "new_status": issue.status,
                    "version": issue.version,
                },
            )

        return BoardMoveIssueResponse(
            issue=serialized,
            target_column_id=target_col.id,
            warnings=warnings,
            column_counts={str(k): v for k, v in col_counts.items()},
        )

    async def reorder_backlog(
        self, org_ctx, board_id: uuid.UUID, payload: BacklogReorderRequest
    ) -> BacklogReorderResponse:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MOVE_ISSUE)
        await self.assert_board_access(pctx, board)

        issue = (
            await self.db.execute(
                select(Issue).where(
                    Issue.id == payload.issue_id,
                    Issue.project_id == pctx.project.id,
                    Issue.organization_id == org_ctx.organization.id,
                    Issue.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        if issue.is_archived:
            raise AppError("Archived issue cannot be reordered", code="record_archived")

        new_rank = await self._compute_fractional_rank(
            project_id=pctx.project.id,
            organization_id=org_ctx.organization.id,
            issue=issue,
            scope_status_ids=None,
            scope_sprint_id=payload.sprint_id,
            before_issue_id=payload.before_issue_id,
            after_issue_id=payload.after_issue_id,
            null_sprint_only=(payload.sprint_id is None),
        )
        issue.rank_order = new_rank
        issue.version += 1
        issue.updated_by_id = org_ctx.user.id
        await self.db.flush()
        out = BacklogReorderResponse(issue_id=issue.id, rank_order=issue.rank_order, version=issue.version)
        await self.db.commit()
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "backlog_reordered", "issue_id": str(issue.id)},
        )
        return out
