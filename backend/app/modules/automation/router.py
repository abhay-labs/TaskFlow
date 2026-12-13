from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission
from app.database.session import get_db
from app.modules.automation.schemas import (
    AutomationRetryResponse,
    AutomationRuleCreateRequest,
    AutomationRuleRead,
    AutomationRuleToggleRequest,
    AutomationRuleUpdateRequest,
    PaginatedExecutionsRead,
)
from app.modules.automation.service import AutomationService
from app.modules.organizations.dependencies import OrganizationContext, require_org_access

router = APIRouter(tags=["Automation Engine"])


# --- Organization-Level Automation ---


@router.get("/organizations/{org_id}/automation/rules", response_model=list[AutomationRuleRead])
async def list_org_automation_rules(
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> list[AutomationRuleRead]:
    return await AutomationService(db).list_rules(org_ctx)


@router.post(
    "/organizations/{org_id}/automation/rules",
    response_model=AutomationRuleRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_org_automation_rule(
    payload: AutomationRuleCreateRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> AutomationRuleRead:
    return await AutomationService(db).create_rule(org_ctx, payload, request=request)


@router.patch(
    "/organizations/{org_id}/automation/rules/{rule_id}",
    response_model=AutomationRuleRead,
)
async def update_org_automation_rule(
    rule_id: uuid.UUID,
    payload: AutomationRuleUpdateRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> AutomationRuleRead:
    return await AutomationService(db).update_rule(org_ctx, rule_id, payload, request=request)


@router.post(
    "/organizations/{org_id}/automation/rules/{rule_id}/toggle",
    response_model=AutomationRuleRead,
)
async def toggle_org_automation_rule(
    rule_id: uuid.UUID,
    payload: AutomationRuleToggleRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> AutomationRuleRead:
    return await AutomationService(db).toggle_rule(org_ctx, rule_id, payload, request=request)


@router.delete("/organizations/{org_id}/automation/rules/{rule_id}")
async def delete_org_automation_rule(
    rule_id: uuid.UUID,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await AutomationService(db).delete_rule(org_ctx, rule_id, request=request)
    return {"message": "Automation rule deleted"}


@router.get(
    "/organizations/{org_id}/automation/executions",
    response_model=PaginatedExecutionsRead,
)
async def list_org_automation_executions(
    rule_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedExecutionsRead:
    return await AutomationService(db).list_executions(
        org_ctx,
        rule_id=rule_id,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/organizations/{org_id}/automation/executions/{execution_id}/retry",
    response_model=AutomationRetryResponse,
)
async def retry_org_automation_execution(
    execution_id: uuid.UUID,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_AUTOMATION)),
    db: AsyncSession = Depends(get_db),
) -> AutomationRetryResponse:
    return await AutomationService(db).retry_execution(org_ctx, execution_id, request=request)


# --- Project-Level Automation ---


@router.get(
    "/organizations/{org_id}/projects/{project_id}/automation/rules",
    response_model=list[AutomationRuleRead],
)
async def list_project_automation_rules(
    project_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[AutomationRuleRead]:
    return await AutomationService(db).list_rules(org_ctx, project_id=project_id)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/automation/rules",
    response_model=AutomationRuleRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_project_automation_rule(
    project_id: uuid.UUID,
    payload: AutomationRuleCreateRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AutomationRuleRead:
    return await AutomationService(db).create_rule(
        org_ctx, payload, project_id=project_id, request=request
    )


@router.patch(
    "/organizations/{org_id}/projects/{project_id}/automation/rules/{rule_id}",
    response_model=AutomationRuleRead,
)
async def update_project_automation_rule(
    project_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: AutomationRuleUpdateRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AutomationRuleRead:
    return await AutomationService(db).update_rule(
        org_ctx, rule_id, payload, project_id=project_id, request=request
    )


@router.post(
    "/organizations/{org_id}/projects/{project_id}/automation/rules/{rule_id}/toggle",
    response_model=AutomationRuleRead,
)
async def toggle_project_automation_rule(
    project_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: AutomationRuleToggleRequest,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AutomationRuleRead:
    return await AutomationService(db).toggle_rule(
        org_ctx, rule_id, payload, project_id=project_id, request=request
    )


@router.delete("/organizations/{org_id}/projects/{project_id}/automation/rules/{rule_id}")
async def delete_project_automation_rule(
    project_id: uuid.UUID,
    rule_id: uuid.UUID,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await AutomationService(db).delete_rule(
        org_ctx, rule_id, project_id=project_id, request=request
    )
    return {"message": "Automation rule deleted"}


@router.get(
    "/organizations/{org_id}/projects/{project_id}/automation/executions",
    response_model=PaginatedExecutionsRead,
)
async def list_project_automation_executions(
    project_id: uuid.UUID,
    rule_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> PaginatedExecutionsRead:
    return await AutomationService(db).list_executions(
        org_ctx,
        project_id=project_id,
        rule_id=rule_id,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/organizations/{org_id}/projects/{project_id}/automation/executions/{execution_id}/retry",
    response_model=AutomationRetryResponse,
)
async def retry_project_automation_execution(
    project_id: uuid.UUID,
    execution_id: uuid.UUID,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AutomationRetryResponse:
    return await AutomationService(db).retry_execution(
        org_ctx, execution_id, project_id=project_id, request=request
    )
