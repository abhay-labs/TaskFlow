from datetime import date, datetime
from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import ProjectPermission
from app.database.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.issues.custom_fields import CustomFieldService
from app.modules.issues.schemas import (
    CustomFieldDefinitionCreateRequest,
    CustomFieldDefinitionRead,
    CustomFieldDefinitionUpdateRequest,
    IssueAssigneeUpdateRequest,
    IssueCreateRequest,
    IssueCustomFieldValueRead,
    IssueCustomFieldValuesPutRequest,
    IssueLinkCreateRequest,
    IssueLinkRead,
    IssuePriorityLiteral,
    IssueRead,
    IssueSortByLiteral,
    IssueStatusLiteral,
    IssueStatusUpdateRequest,
    IssueTypeLiteral,
    IssueUpdateRequest,
    MyAssignedIssueRead,
    PaginatedHistoryRead,
    PaginatedIssuesRead,
    SortDirLiteral,
)
from app.modules.issues.service import IssueService
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.projects.dependencies import ProjectContext, require_project_access

router = APIRouter(tags=["Issues, Custom Fields & Search"])


@router.get("/users/me/issues", response_model=list[MyAssignedIssueRead])
async def list_my_issues(
    request: Request,
    scope: str = Query(default="assigned", pattern=r"^(assigned|reported|all)$"),
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MyAssignedIssueRead]:
    service = IssueService(db)
    return await service.list_my_issues(request.state.access_token, scope=scope)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/issues",
    response_model=IssueRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_issue(
    payload: IssueCreateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.CREATE_ISSUE)),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.create_issue(pctx, payload, request=request)


async def _handle_project_issue_search(
    pctx: ProjectContext,
    db: AsyncSession,
    *,
    q: Optional[str],
    issue_type: Optional[IssueTypeLiteral],
    issue_status: Optional[IssueStatusLiteral],
    priority: Optional[IssuePriorityLiteral],
    assignee_id: Optional[uuid.UUID],
    reporter_id: Optional[uuid.UUID],
    label_id: Optional[uuid.UUID],
    component_id: Optional[uuid.UUID],
    parent_id: Optional[uuid.UUID],
    due_from: Optional[date],
    due_to: Optional[date],
    created_from: Optional[datetime],
    created_to: Optional[datetime],
    updated_from: Optional[datetime],
    updated_to: Optional[datetime],
    include_archived: bool,
    sort_by: IssueSortByLiteral,
    sort_dir: SortDirLiteral,
    page: int,
    page_size: int,
) -> PaginatedIssuesRead:
    service = IssueService(db)
    return await service.search_project_issues(
        pctx,
        q=q,
        issue_type=issue_type,
        status=issue_status,
        priority=priority,
        assignee_id=assignee_id,
        reporter_id=reporter_id,
        label_id=label_id,
        component_id=component_id,
        parent_id=parent_id,
        due_from=due_from,
        due_to=due_to,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
        include_archived=include_archived,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/organizations/{org_id}/projects/{project_id}/issues", response_model=PaginatedIssuesRead)
async def list_project_issues(
    q: Optional[str] = Query(default=None, max_length=200),
    issue_type: Optional[IssueTypeLiteral] = None,
    issue_status: Optional[IssueStatusLiteral] = Query(default=None, alias="status"),
    priority: Optional[IssuePriorityLiteral] = None,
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
    sort_by: IssueSortByLiteral = "updated_at",
    sort_dir: SortDirLiteral = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedIssuesRead:
    return await _handle_project_issue_search(
        pctx,
        db,
        q=q,
        issue_type=issue_type,
        issue_status=issue_status,
        priority=priority,
        assignee_id=assignee_id,
        reporter_id=reporter_id,
        label_id=label_id,
        component_id=component_id,
        parent_id=parent_id,
        due_from=due_from,
        due_to=due_to,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
        include_archived=include_archived,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/organizations/{org_id}/projects/{project_id}/search", response_model=PaginatedIssuesRead)
async def search_project_issues(
    q: Optional[str] = Query(default=None, max_length=200),
    issue_type: Optional[IssueTypeLiteral] = None,
    issue_status: Optional[IssueStatusLiteral] = Query(default=None, alias="status"),
    priority: Optional[IssuePriorityLiteral] = None,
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
    sort_by: IssueSortByLiteral = "updated_at",
    sort_dir: SortDirLiteral = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedIssuesRead:
    return await _handle_project_issue_search(
        pctx,
        db,
        q=q,
        issue_type=issue_type,
        issue_status=issue_status,
        priority=priority,
        assignee_id=assignee_id,
        reporter_id=reporter_id,
        label_id=label_id,
        component_id=component_id,
        parent_id=parent_id,
        due_from=due_from,
        due_to=due_to,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
        include_archived=include_archived,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/organizations/{org_id}/issues/key/{issue_key}", response_model=IssueRead)
async def get_issue_by_key(
    issue_key: str,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.get_issue_by_key(org_ctx, issue_key)


@router.get("/organizations/{org_id}/issues/{issue_id}", response_model=IssueRead)
async def get_issue_by_id(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.get_issue_by_id(org_ctx, issue_id)


@router.patch("/organizations/{org_id}/issues/{issue_id}", response_model=IssueRead)
async def update_issue(
    issue_id: uuid.UUID,
    payload: IssueUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.update_issue(org_ctx, issue_id, payload)


@router.post("/organizations/{org_id}/issues/{issue_id}/archive", response_model=IssueRead)
async def archive_issue(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.archive_issue(org_ctx, issue_id)


@router.post("/organizations/{org_id}/issues/{issue_id}/restore", response_model=IssueRead)
async def restore_issue(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.restore_issue(org_ctx, issue_id)


@router.patch("/organizations/{org_id}/issues/{issue_id}/assignee", response_model=IssueRead)
async def update_issue_assignee(
    issue_id: uuid.UUID,
    payload: IssueAssigneeUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.change_assignee(org_ctx, issue_id, payload)


@router.patch("/organizations/{org_id}/issues/{issue_id}/status", response_model=IssueRead)
async def update_issue_status(
    issue_id: uuid.UUID,
    payload: IssueStatusUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueRead:
    service = IssueService(db)
    return await service.change_status(org_ctx, issue_id, payload)


# --- Custom Fields ---
@router.get(
    "/organizations/{org_id}/projects/{project_id}/custom-fields",
    response_model=list[CustomFieldDefinitionRead],
)
async def list_project_custom_fields(
    include_archived: bool = False,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> list[CustomFieldDefinitionRead]:
    return await CustomFieldService(db).list_definitions(pctx, include_archived=include_archived)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/custom-fields",
    response_model=CustomFieldDefinitionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_project_custom_field(
    payload: CustomFieldDefinitionCreateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_CUSTOM_FIELDS)),
    db: AsyncSession = Depends(get_db),
) -> CustomFieldDefinitionRead:
    return await CustomFieldService(db).create_definition(pctx, payload, request=request)


@router.patch(
    "/organizations/{org_id}/projects/{project_id}/custom-fields/{field_id}",
    response_model=CustomFieldDefinitionRead,
)
async def update_project_custom_field(
    field_id: uuid.UUID,
    payload: CustomFieldDefinitionUpdateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_CUSTOM_FIELDS)),
    db: AsyncSession = Depends(get_db),
) -> CustomFieldDefinitionRead:
    return await CustomFieldService(db).update_definition(pctx, field_id, payload, request=request)


@router.delete("/organizations/{org_id}/projects/{project_id}/custom-fields/{field_id}")
async def delete_project_custom_field(
    field_id: uuid.UUID,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_CUSTOM_FIELDS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await CustomFieldService(db).delete_definition(pctx, field_id, request=request)


@router.get(
    "/organizations/{org_id}/issues/{issue_id}/custom-fields",
    response_model=list[IssueCustomFieldValueRead],
)
async def get_issue_custom_fields(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[IssueCustomFieldValueRead]:
    return await IssueService(db).get_issue_custom_fields(org_ctx, issue_id)


@router.put(
    "/organizations/{org_id}/issues/{issue_id}/custom-fields",
    response_model=list[IssueCustomFieldValueRead],
)
async def put_issue_custom_fields(
    issue_id: uuid.UUID,
    payload: IssueCustomFieldValuesPutRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[IssueCustomFieldValueRead]:
    return await IssueService(db).set_issue_custom_fields(org_ctx, issue_id, payload.values)


# --- Issue Relationships ---
@router.get("/organizations/{org_id}/issues/{issue_id}/links", response_model=list[IssueLinkRead])
async def list_issue_links(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[IssueLinkRead]:
    return await IssueService(db).list_links(org_ctx, issue_id)


@router.post(
    "/organizations/{org_id}/issues/{issue_id}/links",
    response_model=IssueLinkRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_issue_link(
    issue_id: uuid.UUID,
    payload: IssueLinkCreateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> IssueLinkRead:
    return await IssueService(db).add_link(org_ctx, issue_id, payload)


@router.delete("/organizations/{org_id}/issues/{issue_id}/links/{link_id}")
async def remove_issue_link(
    issue_id: uuid.UUID,
    link_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await IssueService(db).remove_link(org_ctx, issue_id, link_id)
    return {"message": "Issue link removed"}


# --- Issue History ---
@router.get("/organizations/{org_id}/issues/{issue_id}/history", response_model=PaginatedHistoryRead)
async def list_issue_history(
    issue_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> PaginatedHistoryRead:
    return await IssueService(db).list_history(org_ctx, issue_id, page=page, page_size=page_size)
