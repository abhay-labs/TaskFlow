from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.session import get_db
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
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
from app.modules.sprints.service import SprintService

router = APIRouter(tags=["Scrum Sprints & Backlog"])


@router.get("/organizations/{org_id}/boards/{board_id}/backlog", response_model=SprintBacklogOverviewRead)
async def get_board_backlog(
    board_id: uuid.UUID,
    q: Optional[str] = Query(default=None, max_length=200),
    issue_type: Optional[str] = None,
    priority: Optional[str] = None,
    assignee_id: Optional[uuid.UUID] = None,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintBacklogOverviewRead:
    return await SprintService(db).get_backlog_overview(
        org_ctx,
        board_id,
        q=q,
        issue_type=issue_type,
        priority=priority,
        assignee_id=assignee_id,
    )


@router.post(
    "/organizations/{org_id}/boards/{board_id}/sprints",
    response_model=SprintRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_sprint(
    board_id: uuid.UUID,
    payload: SprintCreateRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintRead:
    return await SprintService(db).create_sprint(org_ctx, board_id, payload, request=request)


@router.post("/organizations/{org_id}/boards/{board_id}/sprints/allocate")
async def allocate_sprint_issues(
    board_id: uuid.UUID,
    payload: SprintAllocateIssuesRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await SprintService(db).allocate_issues(org_ctx, board_id, payload)


@router.patch("/organizations/{org_id}/sprints/{sprint_id}", response_model=SprintRead)
async def update_sprint(
    sprint_id: uuid.UUID,
    payload: SprintUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintRead:
    return await SprintService(db).update_sprint(org_ctx, sprint_id, payload)


@router.post("/organizations/{org_id}/sprints/{sprint_id}/start", response_model=SprintRead)
async def start_sprint(
    sprint_id: uuid.UUID,
    payload: SprintStartRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintRead:
    return await SprintService(db).start_sprint(org_ctx, sprint_id, payload, request=request)


@router.post("/organizations/{org_id}/sprints/{sprint_id}/complete", response_model=SprintCompleteResponse)
async def complete_sprint(
    sprint_id: uuid.UUID,
    payload: SprintCompleteRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintCompleteResponse:
    return await SprintService(db).complete_sprint(org_ctx, sprint_id, payload, request=request)


@router.post("/organizations/{org_id}/sprints/{sprint_id}/cancel", response_model=SprintRead)
async def cancel_sprint(
    sprint_id: uuid.UUID,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintRead:
    return await SprintService(db).cancel_sprint(org_ctx, sprint_id, request=request)


@router.get("/organizations/{org_id}/sprints/{sprint_id}/statistics", response_model=SprintStatisticsRead)
async def get_sprint_statistics(
    sprint_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintStatisticsRead:
    return await SprintService(db).get_sprint_statistics(org_ctx, sprint_id)
