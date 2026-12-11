from datetime import datetime
from typing import Optional
import uuid
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.modules.auth.models import User
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    OrganizationSettings,
)


class OrganizationRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, org_id: uuid.UUID) -> Optional[Organization]:
        stmt = (
            select(Organization)
            .options(selectinload(Organization.settings))
            .where(Organization.id == org_id, Organization.deleted_at.is_(None))
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Optional[Organization]:
        stmt = select(Organization).where(
            Organization.slug == slug.strip().lower(), Organization.deleted_at.is_(None)
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_membership(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[OrganizationMembership]:
        stmt = (
            select(OrganizationMembership)
            .options(selectinload(OrganizationMembership.user))
            .where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.user_id == user_id,
            )
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_membership_by_id(
        self, org_id: uuid.UUID, membership_id: uuid.UUID
    ) -> Optional[OrganizationMembership]:
        stmt = (
            select(OrganizationMembership)
            .options(selectinload(OrganizationMembership.user))
            .where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.id == membership_id,
            )
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_members(
        self,
        org_id: uuid.UUID,
        *,
        q: Optional[str] = None,
        role: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[OrganizationMembership], int]:
        base = (
            select(OrganizationMembership)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == org_id)
        )
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(or_(User.email.ilike(pattern), User.full_name.ilike(pattern)))
        if role:
            base = base.where(OrganizationMembership.role == role)

        total = int((await self.db.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
        stmt = (
            base.options(selectinload(OrganizationMembership.user))
            .order_by(OrganizationMembership.joined_at.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        return rows, total

    async def get_settings(self, org_id: uuid.UUID) -> Optional[OrganizationSettings]:
        stmt = select(OrganizationSettings).where(OrganizationSettings.organization_id == org_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_invitations(self, org_id: uuid.UUID) -> list[OrganizationInvitation]:
        stmt = (
            select(OrganizationInvitation)
            .where(OrganizationInvitation.organization_id == org_id)
            .order_by(desc(OrganizationInvitation.created_at))
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_invitation_by_id(
        self, org_id: uuid.UUID, invite_id: uuid.UUID
    ) -> Optional[OrganizationInvitation]:
        stmt = select(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == org_id,
            OrganizationInvitation.id == invite_id,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_invitation_by_token_hash(
        self, token_hash: str
    ) -> Optional[OrganizationInvitation]:
        stmt = select(OrganizationInvitation).where(
            OrganizationInvitation.token_hash == token_hash
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()
