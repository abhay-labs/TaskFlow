from datetime import date, timedelta
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.permissions import ProjectPermission
from app.database.base import utc_now
from app.modules.boards.models import Board
from app.modules.boards.service import BoardService
from app.modules.issues.history import record_issue_history
from app.modules.issues.models import (
    Issue,
    IssueComponent,
    IssueCustomFieldValue,
    IssueLabel,
)
from app.modules.issues.service import IssueService
from app.modules.notifications.audit import record_audit_event
from app.modules.projects.dependencies import load_project_context
from app.modules.reports.cache import ReportsCache
from app.modules.sprints.models import Sprint, SprintIssue
from app.modules.sprints.schemas import (
    SprintAllocateIssuesRequest,
    SprintBacklogOverviewRead,
    SprintCompleteRequest,
    SprintCompleteResponse,
    SprintCreateRequest,
    SprintRead,
    SprintStartRequest,
    SprintStatisticsRead,
    SprintUpdateRequest,
)
from app.websocket.publisher import publish_realtime_event


class SprintService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _issue_category(issue: Issue) -> str:
        if issue.workflow_status is not None:
            return issue.workflow_status.category
        if issue.status == "IN_PROGRESS":
            return "IN_PROGRESS"
        if issue.status in {"RESOLVED", "CLOSED", "DONE"}:
            return "DONE"
        return "TO_DO"

    async def _load_board(self, board_id: uuid.UUID, organization_id: uuid.UUID) -> Board:
        board = (
            await self.db.execute(
                select(Board)
                .options(selectinload(Board.columns), selectinload(Board.memberships))
                .where(Board.id == board_id, Board.organization_id == organization_id)
            )
        ).scalar_one_or_none()
        if board is None:
            raise NotFoundError("Board not found", code="board_not_found")
        return board

    async def _load_sprint(self, sprint_id: uuid.UUID, organization_id: uuid.UUID) -> Sprint:
        sprint = (
            await self.db.execute(
                select(Sprint)
                .execution_options(populate_existing=True)
                .where(Sprint.id == sprint_id, Sprint.organization_id == organization_id)
            )
        ).scalar_one_or_none()
        if sprint is None:
            raise NotFoundError("Sprint not found", code="sprint_not_found")
        return sprint

    async def _load_sprint_issues(
        self, sprint: Sprint, *, include_history_for_closed: bool = True
    ) -> list[Issue]:
        if sprint.status in {"COMPLETED", "CANCELLED"} and include_history_for_closed:
            snap_ids = select(SprintIssue.issue_id).where(
                SprintIssue.sprint_id == sprint.id,
                SprintIssue.removed_at.is_(None),
            )
            cond = or_(Issue.sprint_id == sprint.id, Issue.id.in_(snap_ids))
        else:
            cond = Issue.sprint_id == sprint.id

        return list(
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
                    .where(
                        Issue.organization_id == sprint.organization_id,
                        Issue.project_id == sprint.project_id,
                        Issue.deleted_at.is_(None),
                        Issue.is_archived.is_(False),
                        cond,
                    )
                    .order_by(Issue.rank_order.asc(), Issue.issue_number.asc())
                )
            ).scalars().all()
        )

    async def _build_sprint_read(
        self, sprint: Sprint, *, hide_emails: bool, include_issues: bool = True
    ) -> SprintRead:
        issue_service = IssueService(self.db)
        rows = await self._load_sprint_issues(sprint)
        project_defs = await issue_service._get_project_defs(sprint.project_id)

        snap_map: dict[uuid.UUID, SprintIssue] = {}
        if sprint.status in {"COMPLETED", "CANCELLED"}:
            snaps = (
                await self.db.execute(
                    select(SprintIssue).where(
                        SprintIssue.sprint_id == sprint.id,
                        SprintIssue.removed_at.is_(None),
                    )
                )
            ).scalars().all()
            snap_map = {s.issue_id: s for s in snaps}

        total_pts = 0.0
        done_pts = 0.0
        for row in rows:
            snap = snap_map.get(row.id)
            pts = float(
                (snap.story_points_snapshot if snap and snap.story_points_snapshot is not None else row.story_points)
                or 0.0
            )
            cat = snap.outcome_category if snap and snap.outcome_category else self._issue_category(row)
            total_pts += pts
            if cat == "DONE":
                done_pts += pts

        serialized = (
            [issue_service._serialize_issue(r, hide_emails=hide_emails, project_defs=project_defs) for r in rows]
            if include_issues
            else []
        )

        return SprintRead(
            id=sprint.id,
            organization_id=sprint.organization_id,
            project_id=sprint.project_id,
            board_id=sprint.board_id,
            name=sprint.name,
            goal=sprint.goal,
            status=sprint.status,
            start_date=sprint.start_date,
            end_date=sprint.end_date,
            started_at=sprint.started_at,
            completed_at=sprint.completed_at,
            cancelled_at=sprint.cancelled_at,
            issue_count=len(rows),
            total_story_points=total_pts,
            completed_story_points=done_pts,
            issues=serialized,
            created_at=sprint.created_at,
            updated_at=sprint.updated_at,
        )

    async def get_backlog_overview(
        self,
        org_ctx,
        board_id: uuid.UUID,
        *,
        q: Optional[str] = None,
        issue_type: Optional[str] = None,
        priority: Optional[str] = None,
        assignee_id: Optional[uuid.UUID] = None,
    ) -> SprintBacklogOverviewRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        await BoardService(self.db).assert_board_access(pctx, board)

        hide_emails = pctx.effective_role == "GUEST"
        sprints = list(
            (
                await self.db.execute(
                    select(Sprint)
                    .where(
                        Sprint.board_id == board.id,
                        Sprint.organization_id == org_ctx.organization.id,
                    )
                    .order_by(Sprint.created_at.asc())
                )
            ).scalars().all()
        )
        open_sprints = [s for s in sprints if s.status in {"ACTIVE", "PLANNED"}]
        closed_sprints = [s for s in sprints if s.status in {"COMPLETED", "CANCELLED"}][-10:]

        filters = [
            Issue.organization_id == org_ctx.organization.id,
            Issue.project_id == pctx.project.id,
            Issue.sprint_id.is_(None),
            Issue.deleted_at.is_(None),
            Issue.is_archived.is_(False),
        ]
        if issue_type:
            filters.append(Issue.issue_type == issue_type)
        if priority:
            filters.append(Issue.priority == priority)
        if assignee_id:
            filters.append(Issue.assignee_id == assignee_id)
        if q and q.strip():
            pat = f"%{q.strip()}%"
            filters.append(or_(Issue.issue_key.ilike(pat), Issue.summary.ilike(pat)))

        backlog_rows = list(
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

        return SprintBacklogOverviewRead(
            board_id=board.id,
            project_id=pctx.project.id,
            sprints=[await self._build_sprint_read(s, hide_emails=hide_emails, include_issues=True) for s in open_sprints],
            backlog_issues=[
                issue_service._serialize_issue(r, hide_emails=hide_emails, project_defs=project_defs)
                for r in backlog_rows
            ],
            completed_sprints=[
                await self._build_sprint_read(s, hide_emails=hide_emails, include_issues=False)
                for s in reversed(closed_sprints)
            ],
        )

    async def create_sprint(
        self,
        org_ctx,
        board_id: uuid.UUID,
        payload: SprintCreateRequest,
        request: Optional[Request] = None,
    ) -> SprintRead:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_SPRINTS)
        await BoardService(self.db).assert_board_access(pctx, board)

        if pctx.project.is_archived or board.is_archived:
            raise AppError("Archived project or board cannot create sprints", code="record_archived")
        if board.board_type != "SCRUM":
            raise AppError("Sprints can only be created on SCRUM boards", code="board_not_scrum")

        sprint = Sprint(
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            name=payload.name.strip(),
            goal=payload.goal.strip() if payload.goal else None,
            status="PLANNED",
            start_date=payload.start_date,
            end_date=payload.end_date,
            created_by_id=org_ctx.user.id,
        )
        self.db.add(sprint)
        await self.db.flush()

        await record_audit_event(
            self.db,
            action="SPRINT_CREATED",
            resource_type="sprint",
            resource_id=str(sprint.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"board_id": str(board.id), "name": sprint.name},
        )
        out = await self._build_sprint_read(sprint, hide_emails=False, include_issues=True)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "sprint_created", "sprint_id": str(sprint.id)},
        )
        return out

    async def update_sprint(
        self, org_ctx, sprint_id: uuid.UUID, payload: SprintUpdateRequest
    ) -> SprintRead:
        sprint = await self._load_sprint(sprint_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, sprint.project_id, self.db, ProjectPermission.MANAGE_SPRINTS)
        board = await self._load_board(sprint.board_id, org_ctx.organization.id)
        await BoardService(self.db).assert_board_access(pctx, board)

        if sprint.status in {"COMPLETED", "CANCELLED"}:
            raise ConflictError("Closed sprint cannot be modified", code="sprint_closed")

        if payload.name is not None:
            sprint.name = payload.name.strip()
        if "goal" in payload.model_fields_set:
            sprint.goal = payload.goal.strip() if payload.goal else None
        if "start_date" in payload.model_fields_set:
            sprint.start_date = payload.start_date
        if "end_date" in payload.model_fields_set:
            sprint.end_date = payload.end_date
        if sprint.start_date and sprint.end_date and sprint.end_date < sprint.start_date:
            raise AppError("end_date cannot precede start_date", code="invalid_sprint_dates")

        await self.db.flush()
        out = await self._build_sprint_read(sprint, hide_emails=False, include_issues=True)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)
        return out

    async def allocate_issues(
        self, org_ctx, board_id: uuid.UUID, payload: SprintAllocateIssuesRequest
    ) -> dict:
        board = await self._load_board(board_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, board.project_id, self.db, ProjectPermission.MANAGE_SPRINTS)
        await BoardService(self.db).assert_board_access(pctx, board)

        if board.board_type != "SCRUM":
            raise AppError("Sprint allocation is only available on SCRUM boards", code="board_not_scrum")

        target_sprint: Optional[Sprint] = None
        if payload.sprint_id is not None:
            target_sprint = await self._load_sprint(payload.sprint_id, org_ctx.organization.id)
            if target_sprint.board_id != board.id:
                raise AppError("Sprint does not belong to this board", code="sprint_board_mismatch")
            if target_sprint.status in {"COMPLETED", "CANCELLED"}:
                raise ConflictError("Cannot allocate issues into a closed sprint", code="sprint_closed")

        issues = list(
            (
                await self.db.execute(
                    select(Issue).where(
                        Issue.id.in_(payload.issue_ids),
                        Issue.project_id == pctx.project.id,
                        Issue.organization_id == org_ctx.organization.id,
                        Issue.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        by_id = {i.id: i for i in issues}
        if len(by_id) != len(set(payload.issue_ids)):
            raise NotFoundError("One or more issues not found in project", code="issue_not_found")

        updated_count = 0
        now = utc_now()
        for iid in payload.issue_ids:
            issue = by_id[iid]
            if issue.is_archived:
                raise AppError(f"Archived issue {issue.issue_key} cannot be allocated", code="record_archived")
            old_sprint_id = issue.sprint_id
            if old_sprint_id == (target_sprint.id if target_sprint else None):
                continue

            if old_sprint_id is not None:
                prev_snap = (
                    await self.db.execute(
                        select(SprintIssue).where(
                            SprintIssue.sprint_id == old_sprint_id,
                            SprintIssue.issue_id == issue.id,
                        )
                    )
                ).scalar_one_or_none()
                if prev_snap is not None and prev_snap.removed_at is None:
                    prev_snap.removed_at = now

            if target_sprint is not None:
                snap = (
                    await self.db.execute(
                        select(SprintIssue).where(
                            SprintIssue.sprint_id == target_sprint.id,
                            SprintIssue.issue_id == issue.id,
                        )
                    )
                ).scalar_one_or_none()
                if snap is None:
                    self.db.add(
                        SprintIssue(
                            organization_id=org_ctx.organization.id,
                            sprint_id=target_sprint.id,
                            issue_id=issue.id,
                            story_points_snapshot=issue.story_points,
                        )
                    )
                else:
                    snap.removed_at = None
                    snap.added_at = now
                    snap.story_points_snapshot = issue.story_points

            issue.sprint_id = target_sprint.id if target_sprint else None
            issue.version += 1
            issue.updated_by_id = org_ctx.user.id
            await record_issue_history(
                self.db,
                organization_id=issue.organization_id,
                project_id=issue.project_id,
                issue_id=issue.id,
                actor_id=org_ctx.user.id,
                event_type="SPRINT_CHANGED",
                field_name="sprint_id",
                old_value=str(old_sprint_id) if old_sprint_id else None,
                new_value=str(target_sprint.id) if target_sprint else None,
            )
            updated_count += 1

        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)
        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={
                "board_id": str(board.id),
                "action": "issues_allocated",
                "sprint_id": str(target_sprint.id) if target_sprint else None,
                "count": updated_count,
            },
        )
        return {"updated": updated_count, "sprint_id": str(target_sprint.id) if target_sprint else None}

    async def start_sprint(
        self,
        org_ctx,
        sprint_id: uuid.UUID,
        payload: SprintStartRequest,
        request: Optional[Request] = None,
    ) -> SprintRead:
        sprint = await self._load_sprint(sprint_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, sprint.project_id, self.db, ProjectPermission.MANAGE_SPRINTS)

        # Lock the board row FOR UPDATE to serialize concurrent start_sprint requests on this Scrum board (ADR-004)
        board = (
            await self.db.execute(
                select(Board)
                .options(selectinload(Board.memberships))
                .where(Board.id == sprint.board_id, Board.organization_id == org_ctx.organization.id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if board is None:
            raise NotFoundError("Board not found", code="board_not_found")
        await BoardService(self.db).assert_board_access(pctx, board)

        if sprint.status != "PLANNED":
            raise ConflictError("Only PLANNED sprints can be started", code="sprint_invalid_state")

        existing_active = (
            await self.db.execute(
                select(Sprint).where(
                    Sprint.board_id == board.id,
                    Sprint.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if existing_active is not None:
            raise ConflictError(
                f"Board already has an active sprint ('{existing_active.name}')",
                code="active_sprint_already_exists",
            )

        start_d = payload.start_date or sprint.start_date or date.today()
        end_d = payload.end_date or sprint.end_date or (start_d + timedelta(days=14))
        if end_d < start_d:
            raise AppError("end_date cannot precede start_date", code="invalid_sprint_dates")

        if payload.goal is not None:
            sprint.goal = payload.goal.strip() if payload.goal else None
        sprint.start_date = start_d
        sprint.end_date = end_d
        sprint.status = "ACTIVE"
        sprint.started_at = utc_now()

        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(
                "Only one active sprint is permitted per Scrum board",
                code="active_sprint_already_exists",
            ) from exc

        # Ensure snapshot rows exist for every issue currently inside the sprint
        current_issues = (
            await self.db.execute(
                select(Issue).where(
                    Issue.sprint_id == sprint.id,
                    Issue.deleted_at.is_(None),
                    Issue.is_archived.is_(False),
                )
            )
        ).scalars().all()
        existing_snaps = {
            s.issue_id: s
            for s in (
                await self.db.execute(select(SprintIssue).where(SprintIssue.sprint_id == sprint.id))
            ).scalars().all()
        }
        for iss in current_issues:
            if iss.id not in existing_snaps:
                self.db.add(
                    SprintIssue(
                        organization_id=org_ctx.organization.id,
                        sprint_id=sprint.id,
                        issue_id=iss.id,
                        story_points_snapshot=iss.story_points,
                    )
                )

        await record_audit_event(
            self.db,
            action="SPRINT_STARTED",
            resource_type="sprint",
            resource_id=str(sprint.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"board_id": str(board.id), "name": sprint.name},
        )
        out = await self._build_sprint_read(sprint, hide_emails=False, include_issues=True)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)

        await publish_realtime_event(
            event_type="SPRINT_STARTED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"sprint_id": str(sprint.id), "name": sprint.name, "board_id": str(board.id)},
        )
        return out

    async def get_sprint_statistics(self, org_ctx, sprint_id: uuid.UUID) -> SprintStatisticsRead:
        sprint = await self._load_sprint(sprint_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, sprint.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        board = await self._load_board(sprint.board_id, org_ctx.organization.id)
        await BoardService(self.db).assert_board_access(pctx, board)

        rows = await self._load_sprint_issues(sprint)
        snap_map: dict[uuid.UUID, SprintIssue] = {}
        if sprint.status in {"COMPLETED", "CANCELLED"}:
            snaps = (
                await self.db.execute(
                    select(SprintIssue).where(
                        SprintIssue.sprint_id == sprint.id,
                        SprintIssue.removed_at.is_(None),
                    )
                )
            ).scalars().all()
            snap_map = {s.issue_id: s for s in snaps}

        total_issues = len(rows)
        completed_issues = 0
        total_pts = 0.0
        completed_pts = 0.0
        for row in rows:
            snap = snap_map.get(row.id)
            cat = snap.outcome_category if snap and snap.outcome_category else self._issue_category(row)
            pts = float(
                (snap.story_points_snapshot if snap and snap.story_points_snapshot is not None else row.story_points)
                or 0.0
            )
            total_pts += pts
            if cat == "DONE":
                completed_issues += 1
                completed_pts += pts

        pct = round((completed_issues / total_issues) * 100.0, 2) if total_issues > 0 else 0.0
        return SprintStatisticsRead(
            sprint_id=sprint.id,
            total_issues=total_issues,
            completed_issues=completed_issues,
            incomplete_issues=total_issues - completed_issues,
            total_story_points=total_pts,
            completed_story_points=completed_pts,
            remaining_story_points=max(0.0, total_pts - completed_pts),
            completion_percent=pct,
        )

    async def complete_sprint(
        self,
        org_ctx,
        sprint_id: uuid.UUID,
        payload: SprintCompleteRequest,
        request: Optional[Request] = None,
    ) -> SprintCompleteResponse:
        sprint = await self._load_sprint(sprint_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, sprint.project_id, self.db, ProjectPermission.MANAGE_SPRINTS)
        board = await self._load_board(sprint.board_id, org_ctx.organization.id)
        await BoardService(self.db).assert_board_access(pctx, board)

        if sprint.status != "ACTIVE":
            raise ConflictError("Only an ACTIVE sprint can be completed", code="sprint_not_active")

        target_sprint: Optional[Sprint] = None
        if payload.incomplete_action == "MOVE_TO_SPRINT":
            assert payload.target_sprint_id is not None
            target_sprint = await self._load_sprint(payload.target_sprint_id, org_ctx.organization.id)
            if target_sprint.board_id != board.id or target_sprint.id == sprint.id:
                raise AppError("Target sprint must be a different sprint on the same board", code="invalid_target_sprint")
            if target_sprint.status != "PLANNED":
                raise ConflictError("Target rollover sprint must be PLANNED", code="sprint_invalid_state")

        issues = await self._load_sprint_issues(sprint, include_history_for_closed=False)
        existing_snaps = {
            s.issue_id: s
            for s in (
                await self.db.execute(select(SprintIssue).where(SprintIssue.sprint_id == sprint.id))
            ).scalars().all()
        }

        total_issues = len(issues)
        completed_issues = 0
        total_pts = 0.0
        completed_pts = 0.0
        moved_incomplete_count = 0

        for iss in issues:
            cat = self._issue_category(iss)
            pts = float(iss.story_points or 0.0)
            total_pts += pts

            snap = existing_snaps.get(iss.id)
            if snap is None:
                snap = SprintIssue(
                    organization_id=org_ctx.organization.id,
                    sprint_id=sprint.id,
                    issue_id=iss.id,
                )
                self.db.add(snap)
            snap.removed_at = None
            snap.outcome_status_key = iss.status
            snap.outcome_category = cat
            snap.story_points_snapshot = iss.story_points

            if cat == "DONE":
                completed_issues += 1
                completed_pts += pts
            else:
                moved_incomplete_count += 1
                new_sprint_id = target_sprint.id if target_sprint else None
                iss.sprint_id = new_sprint_id
                iss.version += 1
                iss.updated_by_id = org_ctx.user.id
                await record_issue_history(
                    self.db,
                    organization_id=iss.organization_id,
                    project_id=iss.project_id,
                    issue_id=iss.id,
                    actor_id=org_ctx.user.id,
                    event_type="SPRINT_CHANGED",
                    field_name="sprint_id",
                    old_value=str(sprint.id),
                    new_value=str(new_sprint_id) if new_sprint_id else None,
                    metadata={"reason": "sprint_completed_rollover"},
                )
                if target_sprint is not None:
                    self.db.add(
                        SprintIssue(
                            organization_id=org_ctx.organization.id,
                            sprint_id=target_sprint.id,
                            issue_id=iss.id,
                            story_points_snapshot=iss.story_points,
                        )
                    )

        sprint.status = "COMPLETED"
        sprint.completed_at = utc_now()

        await record_audit_event(
            self.db,
            action="SPRINT_COMPLETED",
            resource_type="sprint",
            resource_id=str(sprint.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={
                "completed_issues": completed_issues,
                "moved_incomplete_count": moved_incomplete_count,
                "moved_to_sprint_id": str(target_sprint.id) if target_sprint else None,
            },
        )
        await self.db.flush()

        sprint_read = await self._build_sprint_read(sprint, hide_emails=False, include_issues=False)
        stats = SprintStatisticsRead(
            sprint_id=sprint.id,
            total_issues=total_issues,
            completed_issues=completed_issues,
            incomplete_issues=total_issues - completed_issues,
            total_story_points=total_pts,
            completed_story_points=completed_pts,
            remaining_story_points=max(0.0, total_pts - completed_pts),
            completion_percent=round((completed_issues / total_issues) * 100.0, 2) if total_issues > 0 else 0.0,
        )
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)

        await publish_realtime_event(
            event_type="SPRINT_COMPLETED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={
                "sprint_id": str(sprint.id),
                "name": sprint.name,
                "moved_incomplete_count": moved_incomplete_count,
                "moved_to_sprint_id": str(target_sprint.id) if target_sprint else None,
            },
        )
        return SprintCompleteResponse(
            sprint=sprint_read,
            statistics=stats,
            moved_incomplete_count=moved_incomplete_count,
            moved_to_sprint_id=target_sprint.id if target_sprint else None,
        )

    async def cancel_sprint(
        self, org_ctx, sprint_id: uuid.UUID, request: Optional[Request] = None
    ) -> SprintRead:
        sprint = await self._load_sprint(sprint_id, org_ctx.organization.id)
        pctx = await load_project_context(org_ctx, sprint.project_id, self.db, ProjectPermission.MANAGE_SPRINTS)
        board = await self._load_board(sprint.board_id, org_ctx.organization.id)
        await BoardService(self.db).assert_board_access(pctx, board)

        if sprint.status in {"COMPLETED", "CANCELLED"}:
            raise ConflictError("Sprint is already closed", code="sprint_closed")

        now = utc_now()
        issues = await self._load_sprint_issues(sprint, include_history_for_closed=False)
        snaps = (
            await self.db.execute(select(SprintIssue).where(SprintIssue.sprint_id == sprint.id))
        ).scalars().all()
        for sn in snaps:
            if sn.removed_at is None:
                sn.removed_at = now

        for iss in issues:
            iss.sprint_id = None
            iss.version += 1
            iss.updated_by_id = org_ctx.user.id
            await record_issue_history(
                self.db,
                organization_id=iss.organization_id,
                project_id=iss.project_id,
                issue_id=iss.id,
                actor_id=org_ctx.user.id,
                event_type="SPRINT_CHANGED",
                field_name="sprint_id",
                old_value=str(sprint.id),
                new_value=None,
                metadata={"reason": "sprint_cancelled"},
            )

        sprint.status = "CANCELLED"
        sprint.cancelled_at = now
        await record_audit_event(
            self.db,
            action="SPRINT_CANCELLED",
            resource_type="sprint",
            resource_id=str(sprint.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
        )
        await self.db.flush()
        out = await self._build_sprint_read(sprint, hide_emails=False, include_issues=False)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(org_ctx.organization.id, pctx.project.id)

        await publish_realtime_event(
            event_type="BOARD_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=pctx.project.id,
            board_id=board.id,
            visibility="INTERNAL" if board.visibility != "PROJECT" else "EXTERNAL",
            payload={"board_id": str(board.id), "action": "sprint_cancelled", "sprint_id": str(sprint.id)},
        )
        return out
