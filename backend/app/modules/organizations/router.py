import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission
from app.database.session import get_db
from app.modules.auth.dependencies import get_current_user, require_superadmin
from app.modules.auth.models import User
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.organizations.schemas import (
    AcceptOrgInviteResponse,
    OrganizationCreateRequest,
    OrganizationInviteCreateRequest,
    OrganizationInviteRead,
    OrganizationMemberAddRequest,
    OrganizationMemberRead,
    OrganizationMemberUpdateRequest,
    OrganizationPermissionsResponse,
    OrganizationRead,
    OrganizationSettingsRead,
    OrganizationSettingsUpdateRequest,
    OrganizationStatusUpdateRequest,
    OrganizationUpdateRequest,
    OwnershipTransferRequest,
    PaginatedOrgMembersResponse,
)
from app.modules.organizations.service import OrganizationService

router = APIRouter(tags=["Organizations"])


@router.post(
    "/organizations",
    response_model=OrganizationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_organization(
    payload: OrganizationCreateRequest,
    request: Request,
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> OrganizationRead:
    service = OrganizationService(db)
    return await service.create_organization(admin, payload, request=request)


@router.get("/organizations", response_model=list[OrganizationRead])
async def list_organizations(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[OrganizationRead]:
    service = OrganizationService(db)
    return await service.list_organizations_for_user(
        current_user, access_token=request.state.access_token
    )


@router.get("/organizations/{org_id}", response_model=OrganizationRead)
async def get_organization(
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG, allow_suspended=True)),
) -> OrganizationRead:
    out = OrganizationRead.model_validate(ctx.organization)
    out.my_role = ctx.effective_role
    return out


@router.patch("/organizations/{org_id}", response_model=OrganizationRead)
async def update_organization(
    payload: OrganizationUpdateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_ORG_SETTINGS)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationRead:
    service = OrganizationService(db)
    return await service.update_organization(ctx, payload, request=request)


@router.patch("/organizations/{org_id}/status", response_model=OrganizationRead)
async def update_organization_status(
    payload: OrganizationStatusUpdateRequest,
    request: Request,
    admin: User = Depends(require_superadmin),
    ctx: OrganizationContext = Depends(require_org_access(allow_suspended=True)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationRead:
    _ = admin
    service = OrganizationService(db)
    return await service.update_organization_status(ctx, payload.status, request=request)


@router.get("/organizations/{org_id}/settings", response_model=OrganizationSettingsRead)
async def get_organization_settings(
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_ORG_SETTINGS)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSettingsRead:
    service = OrganizationService(db)
    row = await service.get_settings(ctx)
    return OrganizationSettingsRead.model_validate(row)


@router.patch("/organizations/{org_id}/settings", response_model=OrganizationSettingsRead)
async def update_organization_settings(
    payload: OrganizationSettingsUpdateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_ORG_SETTINGS)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSettingsRead:
    service = OrganizationService(db)
    row = await service.update_settings(ctx, payload, request=request)
    return OrganizationSettingsRead.model_validate(row)


@router.get("/organizations/{org_id}/members", response_model=PaginatedOrgMembersResponse)
async def list_organization_members(
    q: Optional[str] = Query(default=None, max_length=120),
    role: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_DIRECTORY)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedOrgMembersResponse:
    service = OrganizationService(db)
    items, total = await service.list_members(ctx, q=q, role=role, page=page, page_size=page_size)
    return PaginatedOrgMembersResponse(items=items, total=total, page=page, page_size=page_size)


@router.post(
    "/organizations/{org_id}/members",
    response_model=OrganizationMemberRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_organization_member(
    payload: OrganizationMemberAddRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_MEMBERS)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationMemberRead:
    service = OrganizationService(db)
    return await service.add_member(ctx, payload, request=request)


@router.patch("/organizations/{org_id}/members/{membership_id}", response_model=OrganizationMemberRead)
async def update_organization_member(
    membership_id: uuid.UUID,
    payload: OrganizationMemberUpdateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_MEMBERS)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationMemberRead:
    service = OrganizationService(db)
    return await service.update_member(ctx, membership_id, payload, request=request)


@router.delete("/organizations/{org_id}/members/{membership_id}")
async def remove_organization_member(
    membership_id: uuid.UUID,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_MEMBERS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = OrganizationService(db)
    await service.remove_member(ctx, membership_id, request=request)
    return {"message": "Member removed"}


@router.post("/organizations/{org_id}/transfer-ownership")
async def transfer_ownership(
    payload: OwnershipTransferRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.TRANSFER_OWNERSHIP)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = OrganizationService(db)
    await service.transfer_ownership(ctx, payload.new_owner_user_id, request=request)
    return {"message": "Organization ownership transferred"}


@router.get("/organizations/{org_id}/invitations", response_model=list[OrganizationInviteRead])
async def list_organization_invitations(
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_MEMBERS)),
    db: AsyncSession = Depends(get_db),
) -> list[OrganizationInviteRead]:
    service = OrganizationService(db)
    return await service.list_invitations(ctx)


@router.post(
    "/organizations/{org_id}/invitations",
    response_model=OrganizationInviteRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_organization_invitation(
    payload: OrganizationInviteCreateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_MEMBERS)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationInviteRead:
    service = OrganizationService(db)
    return await service.create_invitation(ctx, payload, request=request)


@router.delete("/organizations/{org_id}/invitations/{invitation_id}")
async def revoke_organization_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_MEMBERS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = OrganizationService(db)
    await service.revoke_invitation(ctx, invitation_id, request=request)
    return {"message": "Invitation revoked"}


@router.post("/invitations/organizations/{token}/accept", response_model=AcceptOrgInviteResponse)
async def accept_organization_invitation(
    token: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AcceptOrgInviteResponse:
    service = OrganizationService(db)
    return await service.accept_invitation(current_user, token, request=request)


@router.get("/organizations/{org_id}/permissions", response_model=OrganizationPermissionsResponse)
async def get_organization_permissions(
    ctx: OrganizationContext = Depends(require_org_access(allow_suspended=True)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationPermissionsResponse:
    service = OrganizationService(db)
    return service.get_permissions_summary(ctx)
