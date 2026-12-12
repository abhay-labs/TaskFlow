import uuid
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.permissions import OrgPermission, ProjectPermission
from app.database.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.auth.router import _set_auth_cookies
from app.modules.auth.schemas import TokenResponse, UserRead
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.projects.dependencies import (
    ProjectContext,
    get_effective_project_permissions,
    require_project_access,
)
from app.modules.projects.schemas import (
    AssignedProjectRead,
    ProjectCreateRequest,
    ProjectInviteAcceptRegisterRequest,
    ProjectInviteAcceptResponse,
    ProjectInviteCreateRequest,
    ProjectInvitePreviewResponse,
    ProjectInviteRead,
    ProjectMemberAddRequest,
    ProjectMemberRead,
    ProjectMemberUpdateRequest,
    ProjectRead,
)
from app.modules.projects.service import ProjectFoundationService

router = APIRouter(tags=["Projects & Guests Foundation"])


@router.get("/users/me/projects", response_model=list[AssignedProjectRead])
async def list_my_assigned_projects(
    request: Request,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[AssignedProjectRead]:
    service = ProjectFoundationService(db)
    return await service.list_my_assigned_projects(request.state.access_token)


@router.post(
    "/organizations/{org_id}/projects",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_project(
    payload: ProjectCreateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.CREATE_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> ProjectRead:
    service = ProjectFoundationService(db)
    return await service.create_project(ctx, payload, request=request)


@router.get("/organizations/{org_id}/projects", response_model=list[ProjectRead])
async def list_organization_projects(
    ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectRead]:
    service = ProjectFoundationService(db)
    return await service.list_org_projects(ctx)


@router.get("/organizations/{org_id}/projects/{project_id}", response_model=ProjectRead)
async def get_project(
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_PROJECT)),
) -> ProjectRead:
    out = ProjectRead.model_validate(pctx.project)
    out.my_project_role = pctx.effective_role
    out.my_permissions = get_effective_project_permissions(pctx.effective_role)
    return out


@router.get("/organizations/{org_id}/projects/{project_id}/internal-comments-access")
async def check_internal_comments_access(
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_INTERNAL_COMMENTS)),
) -> dict:
    return {
        "project_id": str(pctx.project.id),
        "internal_comments_allowed": True,
        "role": pctx.effective_role,
    }


@router.get("/organizations/{org_id}/projects/{project_id}/attachments/access")
async def check_private_attachments_access(
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS)),
) -> dict:
    return {
        "project_id": str(pctx.project.id),
        "attachments_allowed": True,
        "role": pctx.effective_role,
    }


@router.get("/organizations/{org_id}/projects/{project_id}/members", response_model=list[ProjectMemberRead])
async def list_project_members(
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.VIEW_INTERNAL_COMMENTS)),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectMemberRead]:
    service = ProjectFoundationService(db)
    return await service.list_members(pctx)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/members",
    response_model=ProjectMemberRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_project_member(
    payload: ProjectMemberAddRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.ADMINISTER_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> ProjectMemberRead:
    service = ProjectFoundationService(db)
    return await service.add_member(pctx, payload, request=request)


@router.patch(
    "/organizations/{org_id}/projects/{project_id}/members/{membership_id}",
    response_model=ProjectMemberRead,
)
async def update_project_member(
    membership_id: uuid.UUID,
    payload: ProjectMemberUpdateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.ADMINISTER_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> ProjectMemberRead:
    service = ProjectFoundationService(db)
    return await service.update_member_role(pctx, membership_id, payload, request=request)


@router.delete("/organizations/{org_id}/projects/{project_id}/members/{membership_id}")
async def remove_project_member(
    membership_id: uuid.UUID,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.ADMINISTER_PROJECT)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = ProjectFoundationService(db)
    await service.remove_member(pctx, membership_id, request=request)
    return {"message": "Project member removed"}


@router.get(
    "/organizations/{org_id}/projects/{project_id}/invitations",
    response_model=list[ProjectInviteRead],
)
async def list_project_invitations(
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.INVITE_GUESTS)),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectInviteRead]:
    service = ProjectFoundationService(db)
    return await service.list_invitations(pctx)


@router.post(
    "/organizations/{org_id}/projects/{project_id}/invitations",
    response_model=ProjectInviteRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_project_invitation(
    payload: ProjectInviteCreateRequest,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.INVITE_GUESTS)),
    db: AsyncSession = Depends(get_db),
) -> ProjectInviteRead:
    service = ProjectFoundationService(db)
    return await service.create_invitation(pctx, payload, request=request)


@router.delete("/organizations/{org_id}/projects/{project_id}/invitations/{invitation_id}")
async def revoke_project_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    pctx: ProjectContext = Depends(require_project_access(ProjectPermission.INVITE_GUESTS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = ProjectFoundationService(db)
    await service.revoke_invitation(pctx, invitation_id, request=request)
    return {"message": "Project invitation revoked"}


@router.get("/invitations/projects/{token}/preview", response_model=ProjectInvitePreviewResponse)
async def preview_project_invitation(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> ProjectInvitePreviewResponse:
    service = ProjectFoundationService(db)
    return await service.preview_invitation(token)


@router.post("/invitations/projects/{token}/accept", response_model=ProjectInviteAcceptResponse)
async def accept_project_invitation(
    token: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectInviteAcceptResponse:
    service = ProjectFoundationService(db)
    return await service.accept_invitation_existing_user(current_user, token, request=request)


@router.post("/invitations/projects/{token}/accept-register", response_model=TokenResponse)
async def accept_and_register_project_invitation(
    token: str,
    payload: ProjectInviteAcceptRegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    settings = get_settings()
    service = ProjectFoundationService(db)
    user, access_token, refresh_token, _ = await service.accept_invitation_and_register(
        token, payload, request=request
    )
    _set_auth_cookies(response, refresh_token)
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserRead.model_validate(user),
    )
