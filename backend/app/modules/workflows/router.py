import uuid
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import NotFoundError
from app.core.permissions import ProjectPermission
from app.database.session import get_db
from app.modules.issues.models import Issue
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.projects.dependencies import ProjectContext, load_project_context, require_project_access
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
from app.modules.workflows.service import WorkflowService

router = APIRouter(tags=["Workflows & Transitions"])


@router.get("/organizations/{org_id}/projects/{project_id}/workflows", response_model=list[WorkflowRead])
async def list_project_workflows(
    include_archived: bool = False,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowRead]:
    return await WorkflowService(db).list_workflows(pctx, include_archived=include_archived)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/workflows",
    response_model=WorkflowRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_project_workflow(
    payload: WorkflowCreateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowRead:
    return await WorkflowService(db).create_workflow(pctx, payload, request=request)


@router.get(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}",
    response_model=WorkflowRead,
)
async def get_project_workflow(
    workflow_id: uuid.UUID,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowRead:
    return await WorkflowService(db).get_workflow(pctx, workflow_id)


@router.patch(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}",
    response_model=WorkflowRead,
)
async def update_project_workflow(
    workflow_id: uuid.UUID,
    payload: WorkflowUpdateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowRead:
    return await WorkflowService(db).update_workflow(pctx, workflow_id, payload, request=request)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/archive",
    response_model=WorkflowRead,
)
async def archive_project_workflow(
    workflow_id: uuid.UUID,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowRead:
    return await WorkflowService(db).archive_workflow(pctx, workflow_id, request=request)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/statuses",
    response_model=WorkflowStatusRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_workflow_status(
    workflow_id: uuid.UUID,
    payload: WorkflowStatusCreateRequest,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowStatusRead:
    return await WorkflowService(db).add_status(pctx, workflow_id, payload)


@router.patch(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/statuses/{status_id}",
    response_model=WorkflowStatusRead,
)
async def update_workflow_status(
    workflow_id: uuid.UUID,
    status_id: uuid.UUID,
    payload: WorkflowStatusUpdateRequest,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowStatusRead:
    return await WorkflowService(db).update_status(pctx, workflow_id, status_id, payload)


@router.delete("/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/statuses/{status_id}")
async def delete_workflow_status(
    workflow_id: uuid.UUID,
    status_id: uuid.UUID,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await WorkflowService(db).delete_status(pctx, workflow_id, status_id)
    return {"message": "Workflow status deleted"}


@router.post(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/transitions",
    response_model=WorkflowTransitionRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_workflow_transition(
    workflow_id: uuid.UUID,
    payload: WorkflowTransitionCreateRequest,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowTransitionRead:
    return await WorkflowService(db).add_transition(pctx, workflow_id, payload)


@router.patch(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/transitions/{transition_id}",
    response_model=WorkflowTransitionRead,
)
async def update_workflow_transition(
    workflow_id: uuid.UUID,
    transition_id: uuid.UUID,
    payload: WorkflowTransitionUpdateRequest,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> WorkflowTransitionRead:
    return await WorkflowService(db).update_transition(pctx, workflow_id, transition_id, payload)


@router.delete(
    "/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/transitions/{transition_id}"
)
async def delete_workflow_transition(
    workflow_id: uuid.UUID,
    transition_id: uuid.UUID,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.MANAGE_WORKFLOWS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await WorkflowService(db).delete_transition(pctx, workflow_id, transition_id)
    return {"message": "Workflow transition deleted"}


@router.get(
    "/organizations/{org_id}/issues/{issue_id}/transitions",
    response_model=list[AvailableTransitionRead],
)
async def list_issue_available_transitions(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[AvailableTransitionRead]:
    issue = (
        await db.execute(
            select(Issue).where(
                Issue.id == issue_id,
                Issue.organization_id == org_ctx.organization.id,
                Issue.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if issue is None:
        raise NotFoundError("Issue not found", code="issue_not_found")
    pctx = await load_project_context(org_ctx, issue.project_id, db, ProjectPermission.VIEW_PROJECT)
    svc = WorkflowService(db)
    res = await svc.list_available_transitions(pctx, issue)
    await db.commit()
    return res
