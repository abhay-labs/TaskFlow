import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission
from app.database.session import get_db
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.teams.schemas import (
    TeamCreateRequest,
    TeamDetailRead,
    TeamMemberAddRequest,
    TeamRead,
    TeamUpdateRequest,
)
from app.modules.teams.service import TeamService

router = APIRouter(prefix="/organizations/{org_id}/teams", tags=["Teams"])


@router.get("", response_model=list[TeamRead])
async def list_teams(
    include_archived: bool = Query(default=False),
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_DIRECTORY)),
    db: AsyncSession = Depends(get_db),
) -> list[TeamRead]:
    service = TeamService(db)
    return await service.list_teams(ctx, include_archived=include_archived)


@router.post("", response_model=TeamDetailRead, status_code=status.HTTP_201_CREATED)
async def create_team(
    payload: TeamCreateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_TEAMS)),
    db: AsyncSession = Depends(get_db),
) -> TeamDetailRead:
    service = TeamService(db)
    return await service.create_team(ctx, payload, request=request)


@router.get("/{team_id}", response_model=TeamDetailRead)
async def get_team(
    team_id: uuid.UUID,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_DIRECTORY)),
    db: AsyncSession = Depends(get_db),
) -> TeamDetailRead:
    service = TeamService(db)
    return await service.get_team_detail(ctx, team_id)


@router.patch("/{team_id}", response_model=TeamDetailRead)
async def update_team(
    team_id: uuid.UUID,
    payload: TeamUpdateRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_TEAMS)),
    db: AsyncSession = Depends(get_db),
) -> TeamDetailRead:
    service = TeamService(db)
    return await service.update_team(ctx, team_id, payload, request=request)


@router.delete("/{team_id}")
async def delete_team(
    team_id: uuid.UUID,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_TEAMS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = TeamService(db)
    await service.delete_team(ctx, team_id, request=request)
    return {"message": "Team archived"}


@router.post("/{team_id}/members", response_model=TeamDetailRead, status_code=status.HTTP_201_CREATED)
async def add_team_member(
    team_id: uuid.UUID,
    payload: TeamMemberAddRequest,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_TEAMS)),
    db: AsyncSession = Depends(get_db),
) -> TeamDetailRead:
    service = TeamService(db)
    return await service.add_member(ctx, team_id, payload, request=request)


@router.delete("/{team_id}/members/{user_id}")
async def remove_team_member(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.MANAGE_TEAMS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = TeamService(db)
    await service.remove_member(ctx, team_id, user_id, request=request)
    return {"message": "Team member removed"}
