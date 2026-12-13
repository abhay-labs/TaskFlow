from datetime import datetime, timezone
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import OrganizationMembership
from app.modules.reports.cache import ReportsCache
from app.modules.teams.models import Team, TeamMember
from app.modules.teams.schemas import (
    TeamCreateRequest,
    TeamDetailRead,
    TeamMemberAddRequest,
    TeamMemberRead,
    TeamRead,
    TeamUpdateRequest,
)


class TeamService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_teams(
        self, ctx: OrganizationContext, *, include_archived: bool = False
    ) -> list[TeamRead]:
        stmt = (
            select(Team)
            .options(selectinload(Team.members))
            .where(
                Team.organization_id == ctx.organization.id,
                Team.deleted_at.is_(None),
            )
            .order_by(Team.name.asc())
        )
        if not include_archived:
            stmt = stmt.where(Team.is_archived.is_(False))
        rows = list((await self.db.execute(stmt)).scalars().all())
        return [
            TeamRead(
                id=t.id,
                organization_id=t.organization_id,
                name=t.name,
                department=t.department,
                description=t.description,
                lead_id=t.lead_id,
                is_archived=t.is_archived,
                member_count=len(t.members),
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
            for t in rows
        ]

    async def create_team(
        self,
        ctx: OrganizationContext,
        payload: TeamCreateRequest,
        request: Optional[Request] = None,
    ) -> TeamDetailRead:
        existing = (
            await self.db.execute(
                select(Team).where(
                    Team.organization_id == ctx.organization.id,
                    Team.name == payload.name.strip(),
                    Team.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("A team with this name already exists in the organization")

        if payload.lead_id is not None:
            await self._ensure_eligible_org_member(ctx.organization.id, payload.lead_id)

        team = Team(
            organization_id=ctx.organization.id,
            name=payload.name.strip(),
            department=payload.department.strip() if payload.department else None,
            description=payload.description.strip() if payload.description else None,
            lead_id=payload.lead_id,
        )
        self.db.add(team)
        await self.db.flush()

        if payload.lead_id is not None:
            self.db.add(
                TeamMember(
                    organization_id=ctx.organization.id,
                    team_id=team.id,
                    user_id=payload.lead_id,
                    role="LEAD",
                )
            )

        await record_audit_event(
            self.db,
            action="TEAM_CREATED",
            resource_type="team",
            resource_id=str(team.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"name": team.name},
        )
        await self.db.flush()
        detail = await self.get_team_detail(ctx, team.id)
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id)
        return detail

    async def get_team_detail(self, ctx: OrganizationContext, team_id: uuid.UUID) -> TeamDetailRead:
        stmt = (
            select(Team)
            .options(selectinload(Team.members).selectinload(TeamMember.user))
            .where(
                Team.id == team_id,
                Team.organization_id == ctx.organization.id,
                Team.deleted_at.is_(None),
            )
        )
        team = (await self.db.execute(stmt)).scalar_one_or_none()
        if team is None:
            raise NotFoundError("Team not found", code="team_not_found")

        members = [
            TeamMemberRead(
                id=m.id,
                user_id=m.user_id,
                email=m.user.email,
                full_name=m.user.full_name,
                job_title=m.user.job_title,
                role=m.role,
                joined_at=m.joined_at,
            )
            for m in team.members
        ]
        return TeamDetailRead(
            id=team.id,
            organization_id=team.organization_id,
            name=team.name,
            department=team.department,
            description=team.description,
            lead_id=team.lead_id,
            is_archived=team.is_archived,
            member_count=len(members),
            created_at=team.created_at,
            updated_at=team.updated_at,
            members=members,
        )

    async def update_team(
        self,
        ctx: OrganizationContext,
        team_id: uuid.UUID,
        payload: TeamUpdateRequest,
        request: Optional[Request] = None,
    ) -> TeamDetailRead:
        team = (
            await self.db.execute(
                select(Team).where(
                    Team.id == team_id,
                    Team.organization_id == ctx.organization.id,
                    Team.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if team is None:
            raise NotFoundError("Team not found", code="team_not_found")

        if payload.name is not None:
            new_name = payload.name.strip()
            conflict = (
                await self.db.execute(
                    select(Team).where(
                        Team.organization_id == ctx.organization.id,
                        Team.name == new_name,
                        Team.id != team.id,
                        Team.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if conflict is not None:
                raise ConflictError("Another team already uses that name")
            team.name = new_name

        if payload.department is not None:
            team.department = payload.department.strip() or None
        if payload.description is not None:
            team.description = payload.description.strip() or None
        if payload.is_archived is not None:
            team.is_archived = payload.is_archived

        if payload.lead_id is not None:
            await self._ensure_eligible_org_member(ctx.organization.id, payload.lead_id)
            team.lead_id = payload.lead_id
            existing_tm = (
                await self.db.execute(
                    select(TeamMember).where(
                        TeamMember.team_id == team.id,
                        TeamMember.user_id == payload.lead_id,
                    )
                )
            ).scalar_one_or_none()
            if existing_tm is None:
                self.db.add(
                    TeamMember(
                        organization_id=ctx.organization.id,
                        team_id=team.id,
                        user_id=payload.lead_id,
                        role="LEAD",
                    )
                )
            else:
                existing_tm.role = "LEAD"

        await record_audit_event(
            self.db,
            action="TEAM_UPDATED",
            resource_type="team",
            resource_id=str(team.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
        )
        await self.db.flush()
        detail = await self.get_team_detail(ctx, team.id)
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id)
        return detail

    async def delete_team(
        self,
        ctx: OrganizationContext,
        team_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        team = (
            await self.db.execute(
                select(Team).where(
                    Team.id == team_id,
                    Team.organization_id == ctx.organization.id,
                    Team.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if team is None:
            raise NotFoundError("Team not found", code="team_not_found")

        team.is_archived = True
        team.deleted_at = datetime.now(timezone.utc)
        await record_audit_event(
            self.db,
            action="TEAM_ARCHIVED",
            resource_type="team",
            resource_id=str(team.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
        )
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id)

    async def add_member(
        self,
        ctx: OrganizationContext,
        team_id: uuid.UUID,
        payload: TeamMemberAddRequest,
        request: Optional[Request] = None,
    ) -> TeamDetailRead:
        team = (
            await self.db.execute(
                select(Team).where(
                    Team.id == team_id,
                    Team.organization_id == ctx.organization.id,
                    Team.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if team is None:
            raise NotFoundError("Team not found", code="team_not_found")

        await self._ensure_eligible_org_member(ctx.organization.id, payload.user_id)

        existing = (
            await self.db.execute(
                select(TeamMember).where(
                    TeamMember.team_id == team.id,
                    TeamMember.user_id == payload.user_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("User is already a member of this team")

        self.db.add(
            TeamMember(
                organization_id=ctx.organization.id,
                team_id=team.id,
                user_id=payload.user_id,
                role=payload.role,
            )
        )
        if payload.role == "LEAD":
            team.lead_id = payload.user_id

        await record_audit_event(
            self.db,
            action="TEAM_MEMBER_ADDED",
            resource_type="team",
            resource_id=str(team.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"target_user_id": str(payload.user_id), "role": payload.role},
        )
        await self.db.flush()
        detail = await self.get_team_detail(ctx, team.id)
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id)
        return detail

    async def remove_member(
        self,
        ctx: OrganizationContext,
        team_id: uuid.UUID,
        user_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        team = (
            await self.db.execute(
                select(Team).where(
                    Team.id == team_id,
                    Team.organization_id == ctx.organization.id,
                    Team.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if team is None:
            raise NotFoundError("Team not found", code="team_not_found")

        tm = (
            await self.db.execute(
                select(TeamMember).where(
                    TeamMember.team_id == team.id,
                    TeamMember.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if tm is None:
            raise NotFoundError("Team member not found")

        if team.lead_id == user_id:
            team.lead_id = None
        await self.db.delete(tm)

        await record_audit_event(
            self.db,
            action="TEAM_MEMBER_REMOVED",
            resource_type="team",
            resource_id=str(team.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"removed_user_id": str(user_id)},
        )
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id)

    async def _ensure_eligible_org_member(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> OrganizationMembership:
        membership = (
            await self.db.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == org_id,
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            raise AppError(
                "User must be an active member of this organization to join a team",
                code="user_not_in_organization",
            )
        if membership.role == "GUEST":
            raise AppError(
                "External guests cannot belong to internal organization teams",
                code="guest_team_forbidden",
            )
        return membership
