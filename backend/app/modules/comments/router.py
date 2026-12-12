import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.session import get_db
from app.modules.comments.mentions import search_mention_candidates
from app.modules.comments.schemas import (
    CommentCreateRequest,
    CommentRead,
    CommentUpdateRequest,
    CommentVisibilityLiteral,
    MentionCandidateRead,
    PaginatedCommentsRead,
)
from app.modules.comments.service import CommentService
from app.modules.organizations.dependencies import OrganizationContext, require_org_access

router = APIRouter(tags=["Issue Comments & Mentions"])


@router.get(
    "/organizations/{org_id}/projects/{project_id}/mentions/candidates",
    response_model=list[MentionCandidateRead],
)
async def list_mention_candidates(
    project_id: uuid.UUID,
    q: str = Query(..., min_length=1, max_length=64),
    visibility: CommentVisibilityLiteral = Query(default="EXTERNAL"),
    limit: int = Query(default=10, ge=1, le=20),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[MentionCandidateRead]:
    return await search_mention_candidates(
        db,
        org_ctx,
        project_id,
        query=q,
        visibility=visibility,
        limit=limit,
    )


@router.get(
    "/organizations/{org_id}/issues/{issue_id}/comments",
    response_model=PaginatedCommentsRead,
)
async def list_issue_comments(
    issue_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> PaginatedCommentsRead:
    service = CommentService(db)
    return await service.list_comments(org_ctx, issue_id, page=page, page_size=page_size)


@router.get(
    "/organizations/{org_id}/comments/{comment_id}",
    response_model=CommentRead,
)
async def get_issue_comment(
    comment_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> CommentRead:
    service = CommentService(db)
    return await service.get_comment(org_ctx, comment_id)


@router.post(
    "/organizations/{org_id}/issues/{issue_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_issue_comment(
    issue_id: uuid.UUID,
    payload: CommentCreateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> CommentRead:
    service = CommentService(db)
    return await service.add_comment(org_ctx, issue_id, payload)


@router.patch(
    "/organizations/{org_id}/comments/{comment_id}",
    response_model=CommentRead,
)
async def update_issue_comment(
    comment_id: uuid.UUID,
    payload: CommentUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> CommentRead:
    service = CommentService(db)
    return await service.update_comment(org_ctx, comment_id, payload)


@router.delete("/organizations/{org_id}/comments/{comment_id}")
async def delete_issue_comment(
    comment_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = CommentService(db)
    await service.delete_comment(org_ctx, comment_id)
    return {"message": "Comment deleted"}
