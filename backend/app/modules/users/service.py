from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError, NotFoundError
from app.core.permissions import get_org_permissions_for_role
from app.database.redis import get_redis
from app.database.session import set_rls_bypass
from app.modules.auth.models import User
from app.modules.auth.repository import AuthRepository
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.users.schemas import UpdateProfileRequest, UserOrgMembershipRead


class UserService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.auth_repo = AuthRepository(db)
        self.settings = get_settings()

    async def update_profile(
        self, user: User, payload: UpdateProfileRequest, request: Optional[Request] = None
    ) -> User:
        if payload.full_name is not None:
            user.full_name = payload.full_name.strip()
        if payload.job_title is not None:
            user.job_title = payload.job_title.strip() or None
        if payload.avatar_url is not None:
            user.avatar_url = payload.avatar_url.strip() or None

        await record_audit_event(
            self.db,
            action="USER_PROFILE_UPDATED",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            request=request,
        )
        await self.db.commit()
        await self.db.refresh(user)
        return user

    async def list_user_memberships(self, user_id: uuid.UUID) -> list[UserOrgMembershipRead]:
        await set_rls_bypass(self.db, True)
        try:
            stmt = (
                select(OrganizationMembership)
                .join(Organization, Organization.id == OrganizationMembership.organization_id)
                .options(selectinload(OrganizationMembership.organization))
                .where(
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == "ACTIVE",
                    Organization.deleted_at.is_(None),
                )
                .order_by(Organization.name.asc())
            )
            rows = list((await self.db.execute(stmt)).scalars().all())
            return [
                UserOrgMembershipRead(
                    id=row.id,
                    organization_id=row.organization_id,
                    organization_name=row.organization.name,
                    organization_slug=row.organization.slug,
                    organization_status=row.organization.status,
                    role=row.role,
                    status=row.status,
                    permissions=get_org_permissions_for_role(row.role),
                    joined_at=row.joined_at,
                )
                for row in rows
            ]
        finally:
            await set_rls_bypass(self.db, False)

    async def list_users(
        self,
        *,
        q: Optional[str] = None,
        is_active: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[User], int]:
        base = select(User)
        if q:
            pattern = f"%{q.strip()}%"
            base = base.where(
                or_(
                    User.email.ilike(pattern),
                    User.full_name.ilike(pattern),
                    User.job_title.ilike(pattern),
                )
            )
        if is_active is not None:
            base = base.where(User.is_active == is_active)

        total = int((await self.db.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
        stmt = (
            base.order_by(desc(User.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        return rows, total

    async def get_user_by_id(self, actor: User, target_user_id: uuid.UUID) -> User:
        if actor.id != target_user_id and not actor.is_superadmin:
            raise ForbiddenError("Cannot inspect another user's profile globally")
        user = await self.auth_repo.get_user_by_id(target_user_id)
        if user is None:
            raise NotFoundError("User not found", code="user_not_found")
        return user

    async def update_user_status(
        self,
        actor: User,
        target_user_id: uuid.UUID,
        is_active: bool,
        request: Optional[Request] = None,
    ) -> User:
        if actor.id == target_user_id and not is_active:
            raise AppError("Cannot deactivate your own account", code="self_deactivation_denied")

        user = await self.auth_repo.get_user_by_id(target_user_id)
        if user is None:
            raise NotFoundError("User not found", code="user_not_found")

        user.is_active = is_active
        if not is_active:
            sessions = await self.auth_repo.list_user_sessions(user.id)
            await self.auth_repo.revoke_all_user_sessions(user.id)
            redis = await get_redis()
            for sess in sessions:
                await redis.setex(
                    f"taskflow:revoked_sid:{sess.id}",
                    self.settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
                    "1",
                )

        await record_audit_event(
            self.db,
            action="USER_ACTIVATED" if is_active else "USER_DEACTIVATED",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=actor.id,
            request=request,
            metadata={"is_active": is_active},
        )
        await self.db.commit()
        await self.db.refresh(user)
        return user
