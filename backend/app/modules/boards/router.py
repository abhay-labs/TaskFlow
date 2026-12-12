from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import ProjectPermission
from app.database.session import get_db
from app.modules.boards.schemas import (
    BacklogReorderRequest,
    BacklogReorderResponse,
    BoardColumnInput,
    BoardColumnRead,
    BoardColumnsReorderRequest,
    BoardColumnUpdateRequest,
    BoardCreateRequest,
    BoardMemberAddRequest,
    BoardMemberRead,
    BoardMoveIssueRequest,
    BoardMoveIssueResponse,
    BoardRead,
    BoardUpdateRequest,
    BoardViewRead,
)
from app.modules.boards.service import BoardService
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.projects.dependencies import ProjectContext, require_project_access

router = APIRouter(tags=["Boards & Kanban"])


@router.get("/organizations/{org_id}/projects/{project_id}/boards", response_model=list[BoardRead])
async def list_project_boards(
    include_archived: bool = False,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> list[BoardRead]:
    return await BoardService(db).list_project_boards(pctx, include_archived=include_archived)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/boards",
    response_model=BoardRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_project_board(
    payload: BoardCreateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_BOARDS)),
    db: AsyncSession = Depends(get_db),
) -> BoardRead:
    return await BoardService(db).create_board(pctx, payload, request=request)


@router.get("/organizations/{org_id}/boards/{board_id}", response_model=BoardRead)
async def get_board_detail(
    board_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardRead:
    return await BoardService(db).get_board_detail(org_ctx, board_id)


@router.patch("/organizations/{org_id}/boards/{board_id}", response_model=BoardRead)
async def update_board(
    board_id: uuid.UUID,
    payload: BoardUpdateRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardRead:
    return await BoardService(db).update_board(org_ctx, board_id, payload, request=request)


@router.post("/organizations/{org_id}/boards/{board_id}/archive", response_model=BoardRead)
async def archive_board(
    board_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardRead:
    return await BoardService(db).set_archived(org_ctx, board_id, True)


@router.post("/organizations/{org_id}/boards/{board_id}/restore", response_model=BoardRead)
async def restore_board(
    board_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardRead:
    return await BoardService(db).set_archived(org_ctx, board_id, False)


@router.get("/organizations/{org_id}/boards/{board_id}/view", response_model=BoardViewRead)
async def get_board_view(
    board_id: uuid.UUID,
    q: Optional[str] = Query(default=None, max_length=200),
    assignee_id: Optional[uuid.UUID] = None,
    issue_type: Optional[str] = None,
    priority: Optional[str] = None,
    label_id: Optional[uuid.UUID] = None,
    sprint_id: Optional[uuid.UUID] = None,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardViewRead:
    return await BoardService(db).get_board_view(
        org_ctx,
        board_id,
        q=q,
        assignee_id=assignee_id,
        issue_type=issue_type,
        priority=priority,
        label_id=label_id,
        sprint_id=sprint_id,
    )


@router.post("/organizations/{org_id}/boards/{board_id}/move-issue", response_model=BoardMoveIssueResponse)
async def move_board_issue(
    board_id: uuid.UUID,
    payload: BoardMoveIssueRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardMoveIssueResponse:
    return await BoardService(db).move_issue(org_ctx, board_id, payload)


@router.post("/organizations/{org_id}/boards/{board_id}/backlog/reorder", response_model=BacklogReorderResponse)
async def reorder_backlog_issue(
    board_id: uuid.UUID,
    payload: BacklogReorderRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BacklogReorderResponse:
    return await BoardService(db).reorder_backlog(org_ctx, board_id, payload)


@router.post(
    "/organizations/{org_id}/boards/{board_id}/columns",
    response_model=BoardColumnRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_board_column(
    board_id: uuid.UUID,
    payload: BoardColumnInput,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardColumnRead:
    return await BoardService(db).create_column(
        org_ctx,
        board_id,
        name=payload.name,
        wip_limit=payload.wip_limit,
        status_ids=payload.status_ids,
        position=payload.position,
    )


@router.patch("/organizations/{org_id}/boards/{board_id}/columns/{column_id}", response_model=BoardColumnRead)
async def update_board_column(
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    payload: BoardColumnUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardColumnRead:
    return await BoardService(db).update_column(org_ctx, board_id, column_id, payload)


@router.put("/organizations/{org_id}/boards/{board_id}/columns/reorder", response_model=list[BoardColumnRead])
async def reorder_board_columns(
    board_id: uuid.UUID,
    payload: BoardColumnsReorderRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[BoardColumnRead]:
    return await BoardService(db).reorder_columns(org_ctx, board_id, payload)


@router.delete(
    "/organizations/{org_id}/boards/{board_id}/columns/{column_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_board_column(
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> None:
    await BoardService(db).delete_column(org_ctx, board_id, column_id)


@router.get("/organizations/{org_id}/boards/{board_id}/members", response_model=list[BoardMemberRead])
async def list_board_members(
    board_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[BoardMemberRead]:
    return await BoardService(db).list_members(org_ctx, board_id)


@router.post(
    "/organizations/{org_id}/boards/{board_id}/members",
    response_model=BoardMemberRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_board_member(
    board_id: uuid.UUID,
    payload: BoardMemberAddRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BoardMemberRead:
    return await BoardService(db).add_member(org_ctx, board_id, payload)


@router.delete(
    "/organizations/{org_id}/boards/{board_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_board_member(
    board_id: uuid.UUID,
    user_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> None:
    await BoardService(db).remove_member(org_ctx, board_id, user_id)
