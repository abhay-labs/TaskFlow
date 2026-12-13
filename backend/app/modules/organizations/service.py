from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import (
    DEFAULT_ORG_ROLE_PERMISSIONS,
    DEFAULT_PROJECT_ROLE_PERMISSIONS,
    OrgRoleLevel,
    ORG_ROLE_LEVEL_MAP,
    get_org_permissions_for_role,
)
from app.core.security import generate_opaque_token, hash_token
from app.database.session import set_tenant_context, superadmin_session_scope
from app.modules.auth.models import User
from app.modules.auth.repository import AuthRepository
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    OrganizationSettings,
)
from app.modules.organizations.repository import OrganizationRepository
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
    OrganizationSettingsUpdateRequest,
    OrganizationUpdateRequest,
    RoleMatrixEntry,
)
from app.modules.projects.models import ProjectMembership
from app.modules.reports.cache import ReportsCache
from app.modules.teams.models import Team, TeamMember
from app.workers.tasks import dispatch_invitation_email


class OrganizationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = OrganizationRepository(db)
        self.auth_repo = AuthRepository(db)
        self.settings = get_settings()

    async def create_organization(
        self,
        actor: User,
        payload: OrganizationCreateRequest,
        request: Optional[Request] = None,
    ) -> OrganizationRead:
        if not actor.is_superadmin:
            raise ForbiddenError("Only Super Admins can create organizations")

        # Check global slug uniqueness via dedicated audited Super Admin DB role (taskflow_superadmin)
        tok = getattr(request.state, "access_token", None) if request else None
        async with superadmin_session_scope() as sa_db:
            slug_taken = (
                await sa_db.execute(
                    text("SELECT public.tf_sa_org_slug_exists(:access_token, :slug)"),
                    {"access_token": tok, "slug": payload.slug.strip().lower()},
                )
            ).scalar_one()
        if slug_taken:
            raise ConflictError("Organization slug is already in use", code="slug_exists")

        owner_id = payload.owner_user_id or actor.id
        owner_user = await self.auth_repo.get_user_by_id(owner_id)
        if owner_user is None or not owner_user.is_active:
            raise NotFoundError("Specified initial owner user not found or inactive")

        org_id = uuid.uuid4()
        await set_tenant_context(self.db, org_id)

        org = Organization(
            id=org_id,
            name=payload.name.strip(),
            slug=payload.slug.strip().lower(),
            description=payload.description.strip() if payload.description else None,
            status="ACTIVE",
            created_by_id=actor.id,
        )
        self.db.add(org)
        await self.db.flush()

        org_settings = OrganizationSettings(organization_id=org.id)
        membership = OrganizationMembership(
            organization_id=org.id,
            user_id=owner_user.id,
            role="ORG_OWNER",
            status="ACTIVE",
        )
        self.db.add(org_settings)
        self.db.add(membership)
        await self.db.flush()

        await record_audit_event(
            self.db,
            action="ORGANIZATION_CREATED",
            resource_type="organization",
            resource_id=str(org.id),
            organization_id=org.id,
            actor_id=actor.id,
            request=request,
            metadata={"slug": org.slug, "owner_user_id": str(owner_user.id)},
        )
        await self.db.flush()
        out = OrganizationRead.model_validate(org)
        out.my_role = "ORG_OWNER" if owner_user.id == actor.id else "SUPER_ADMIN"
        await self.db.commit()
        return out

    async def list_organizations_for_user(
        self, user: User, *, access_token: str
    ) -> list[OrganizationRead]:
        mem_rows = (
            await self.db.execute(
                text(
                    "SELECT organization_id, organization_name, organization_slug, "
                    "organization_status, org_description, created_by_id, org_created_at, "
                    "org_updated_at, role "
                    "FROM public.tf_list_my_memberships(:access_token)"
                ),
                {"access_token": access_token},
            )
        ).mappings().all()

        if user.is_superadmin:
            role_by_org = {r["organization_id"]: r["role"] for r in mem_rows}
            async with superadmin_session_scope() as sa_db:
                org_rows = (
                    await sa_db.execute(
                        text(
                            "SELECT id, name, slug, description, status, created_by_id, "
                            "created_at, updated_at FROM public.tf_sa_list_all_organizations(:access_token)"
                        ),
                        {"access_token": access_token},
                    )
                ).mappings().all()
                await sa_db.commit()
            return [
                OrganizationRead(
                    id=r["id"],
                    name=r["name"],
                    slug=r["slug"],
                    description=r["description"],
                    status=r["status"],
                    created_by_id=r["created_by_id"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                    my_role=role_by_org.get(r["id"], "SUPER_ADMIN"),
                )
                for r in org_rows
            ]

        return [
            OrganizationRead(
                id=r["organization_id"],
                name=r["organization_name"],
                slug=r["organization_slug"],
                description=r["org_description"],
                status=r["organization_status"],
                created_by_id=r["created_by_id"],
                created_at=r["org_created_at"],
                updated_at=r["org_updated_at"],
                my_role=r["role"],
            )
            for r in mem_rows
        ]

    async def update_organization(
        self,
        ctx: OrganizationContext,
        payload: OrganizationUpdateRequest,
        request: Optional[Request] = None,
    ) -> OrganizationRead:
        org = ctx.organization
        if payload.name is not None:
            org.name = payload.name.strip()
        if payload.description is not None:
            org.description = payload.description.strip() or None

        await record_audit_event(
            self.db,
            action="ORGANIZATION_UPDATED",
            resource_type="organization",
            resource_id=str(org.id),
            organization_id=org.id,
            actor_id=ctx.user.id,
            request=request,
        )
        await self.db.flush()
        out = OrganizationRead.model_validate(org)
        out.my_role = ctx.effective_role
        await self.db.commit()
        return out

    async def update_organization_status(
        self,
        ctx: OrganizationContext,
        new_status: str,
        request: Optional[Request] = None,
    ) -> OrganizationRead:
        org = ctx.organization
        org.status = new_status
        await record_audit_event(
            self.db,
            action="ORGANIZATION_ACTIVATED" if new_status == "ACTIVE" else "ORGANIZATION_SUSPENDED",
            resource_type="organization",
            resource_id=str(org.id),
            organization_id=org.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"status": new_status},
        )
        await self.db.flush()
        out = OrganizationRead.model_validate(org)
        out.my_role = ctx.effective_role
        await self.db.commit()
        return out

    async def get_settings(self, ctx: OrganizationContext) -> OrganizationSettings:
        settings_row = await self.repo.get_settings(ctx.organization.id)
        if settings_row is None:
            settings_row = OrganizationSettings(organization_id=ctx.organization.id)
            self.db.add(settings_row)
            await self.db.flush()
            await self.db.commit()
        return settings_row

    async def update_settings(
        self,
        ctx: OrganizationContext,
        payload: OrganizationSettingsUpdateRequest,
        request: Optional[Request] = None,
    ) -> OrganizationSettings:
        settings_row = await self.get_settings(ctx)
        if payload.allow_guest_invites is not None:
            settings_row.allow_guest_invites = payload.allow_guest_invites
        if payload.require_mfa_oidc is not None:
            settings_row.require_mfa_oidc = payload.require_mfa_oidc
        if payload.default_member_role is not None:
            settings_row.default_member_role = payload.default_member_role
        if payload.settings_json is not None:
            settings_row.settings_json = payload.settings_json

        await record_audit_event(
            self.db,
            action="ORGANIZATION_SETTINGS_UPDATED",
            resource_type="organization_settings",
            resource_id=str(ctx.organization.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
        )
        await self.db.flush()
        await self.db.commit()
        return settings_row

    async def list_members(
        self,
        ctx: OrganizationContext,
        *,
        q: Optional[str] = None,
        role: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[OrganizationMemberRead], int]:
        rows, total = await self.repo.list_members(
            ctx.organization.id, q=q, role=role, page=page, page_size=page_size
        )
        items = [self._to_member_read(row) for row in rows]
        return items, total

    async def add_member(
        self,
        ctx: OrganizationContext,
        payload: OrganizationMemberAddRequest,
        request: Optional[Request] = None,
    ) -> OrganizationMemberRead:
        target_user = await self.auth_repo.get_user_by_id(payload.user_id)
        if target_user is None or not target_user.is_active:
            raise NotFoundError("Target user not found or inactive", code="user_not_found")

        self._assert_role_assignment_allowed(ctx, payload.role)

        existing = await self.repo.get_membership(ctx.organization.id, payload.user_id)
        if existing is not None:
            raise ConflictError("User is already a member of this organization", code="member_exists")

        member = OrganizationMembership(
            organization_id=ctx.organization.id,
            user_id=payload.user_id,
            role=payload.role,
            status="ACTIVE",
        )
        self.db.add(member)
        await self.db.flush()

        await record_audit_event(
            self.db,
            action="ORG_MEMBER_ADDED",
            resource_type="organization_membership",
            resource_id=str(member.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"target_user_id": str(payload.user_id), "role": payload.role},
        )
        loaded = await self.repo.get_membership_by_id(ctx.organization.id, member.id)
        assert loaded is not None
        out = self._to_member_read(loaded)
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id, permissions_changed=True)
        return out

    async def update_member(
        self,
        ctx: OrganizationContext,
        membership_id: uuid.UUID,
        payload: OrganizationMemberUpdateRequest,
        request: Optional[Request] = None,
    ) -> OrganizationMemberRead:
        member = await self.repo.get_membership_by_id(ctx.organization.id, membership_id)
        if member is None:
            raise NotFoundError("Organization membership not found", code="membership_not_found")

        if member.role == "ORG_OWNER":
            raise ForbiddenError(
                "Organization owner role cannot be modified here; use transfer-ownership",
                code="owner_immutable",
            )

        if payload.role is not None:
            self._assert_role_assignment_allowed(ctx, payload.role)
            if member.user_id == ctx.user.id and not ctx.user.is_superadmin:
                actor_level = ORG_ROLE_LEVEL_MAP.get(
                    ctx.membership.role if ctx.membership else "", OrgRoleLevel.GUEST
                )
                target_level = ORG_ROLE_LEVEL_MAP[payload.role]
                if target_level > actor_level:
                    raise ForbiddenError("Cannot escalate your own role", code="role_escalation_denied")
            old_role = member.role
            member.role = payload.role
            await record_audit_event(
                self.db,
                action="ORG_MEMBER_ROLE_CHANGED",
                resource_type="organization_membership",
                resource_id=str(member.id),
                organization_id=ctx.organization.id,
                actor_id=ctx.user.id,
                request=request,
                metadata={"old_role": old_role, "new_role": payload.role},
            )

        if payload.status is not None:
            if member.user_id == ctx.user.id and payload.status == "SUSPENDED":
                raise AppError("Cannot suspend your own membership")
            member.status = payload.status
            await record_audit_event(
                self.db,
                action="ORG_MEMBER_STATUS_CHANGED",
                resource_type="organization_membership",
                resource_id=str(member.id),
                organization_id=ctx.organization.id,
                actor_id=ctx.user.id,
                request=request,
                metadata={"status": payload.status},
            )

        await self.db.flush()
        loaded = await self.repo.get_membership_by_id(ctx.organization.id, member.id)
        assert loaded is not None
        out = self._to_member_read(loaded)
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id, permissions_changed=True)
        return out

    async def remove_member(
        self,
        ctx: OrganizationContext,
        membership_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        member = await self.repo.get_membership_by_id(ctx.organization.id, membership_id)
        if member is None:
            raise NotFoundError("Organization membership not found", code="membership_not_found")
        if member.role == "ORG_OWNER":
            raise ForbiddenError("Cannot remove organization owner; transfer ownership first")
        if member.role == "ORG_ADMIN" and ctx.membership and ctx.membership.role != "ORG_OWNER" and not ctx.user.is_superadmin:
            raise ForbiddenError("Only organization owners can remove organization admins")

        target_user_id = member.user_id
        await self.db.execute(
            delete(TeamMember).where(
                TeamMember.organization_id == ctx.organization.id,
                TeamMember.user_id == target_user_id,
            )
        )
        await self.db.execute(
            delete(ProjectMembership).where(
                ProjectMembership.organization_id == ctx.organization.id,
                ProjectMembership.user_id == target_user_id,
            )
        )
        await self.db.delete(member)

        await record_audit_event(
            self.db,
            action="ORG_MEMBER_REMOVED",
            resource_type="organization_membership",
            resource_id=str(membership_id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"removed_user_id": str(target_user_id)},
        )
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id, permissions_changed=True)

    async def transfer_ownership(
        self,
        ctx: OrganizationContext,
        new_owner_user_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        if not ctx.user.is_superadmin and (ctx.membership is None or ctx.membership.role != "ORG_OWNER"):
            raise ForbiddenError("Only the organization owner or Super Admin can transfer ownership")

        target_membership = await self.repo.get_membership(ctx.organization.id, new_owner_user_id)
        if target_membership is None or target_membership.status != "ACTIVE":
            raise NotFoundError("Target user must be an active member of the organization")
        if target_membership.role == "GUEST":
            raise AppError("External guests cannot become organization owners", code="guest_cannot_own_org")
        if target_membership.role == "ORG_OWNER":
            raise AppError("Target user is already an organization owner")

        current_owners = list(
            (
                await self.db.execute(
                    select(OrganizationMembership).where(
                        OrganizationMembership.organization_id == ctx.organization.id,
                        OrganizationMembership.role == "ORG_OWNER",
                    )
                )
            )
            .scalars()
            .all()
        )
        for owner in current_owners:
            owner.role = "ORG_ADMIN"

        target_membership.role = "ORG_OWNER"

        await record_audit_event(
            self.db,
            action="ORG_OWNERSHIP_TRANSFERRED",
            resource_type="organization",
            resource_id=str(ctx.organization.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"new_owner_user_id": str(new_owner_user_id)},
        )
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(ctx.organization.id, permissions_changed=True)

    async def create_invitation(
        self,
        ctx: OrganizationContext,
        payload: OrganizationInviteCreateRequest,
        request: Optional[Request] = None,
    ) -> OrganizationInviteRead:
        self._assert_role_assignment_allowed(ctx, payload.role)

        if payload.role == "GUEST":
            settings_row = await self.get_settings(ctx)
            if not settings_row.allow_guest_invites:
                raise ForbiddenError("Guest invitations are disabled in organization settings")

        team: Optional[Team] = None
        if payload.team_id is not None:
            if payload.role == "GUEST":
                raise AppError("Guests cannot be added to internal organization teams")
            team = (
                await self.db.execute(
                    select(Team).where(
                        Team.id == payload.team_id,
                        Team.organization_id == ctx.organization.id,
                        Team.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if team is None:
                raise NotFoundError("Team not found in this organization", code="team_not_found")

        raw_token = generate_opaque_token()
        inv = OrganizationInvitation(
            organization_id=ctx.organization.id,
            email=payload.email.strip().lower(),
            role=payload.role,
            team_id=payload.team_id,
            token_hash=hash_token(raw_token),
            invited_by_id=ctx.user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours),
        )
        self.db.add(inv)
        await self.db.flush()

        await record_audit_event(
            self.db,
            action="ORG_INVITATION_CREATED",
            resource_type="organization_invitation",
            resource_id=str(inv.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"email": inv.email, "role": inv.role},
        )
        await self.db.flush()
        out = OrganizationInviteRead.model_validate(inv)
        if self.settings.APP_ENV in ("development", "test"):
            out.invitation_token = raw_token
        await self.db.commit()
        dispatch_invitation_email(
            invitation_id=str(inv.id),
            invitation_kind="team" if team is not None else "organization",
            recipient_email=inv.email,
            target_name=ctx.organization.name,
            inviter_name=ctx.user.full_name,
            assigned_role=inv.role,
            raw_token=raw_token,
            expires_at=inv.expires_at,
            team_name=team.name if team is not None else None,
        )
        return out

    async def list_invitations(self, ctx: OrganizationContext) -> list[OrganizationInviteRead]:
        rows = await self.repo.list_invitations(ctx.organization.id)
        return [OrganizationInviteRead.model_validate(r) for r in rows]

    async def revoke_invitation(
        self,
        ctx: OrganizationContext,
        invitation_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        inv = await self.repo.get_invitation_by_id(ctx.organization.id, invitation_id)
        if inv is None:
            raise NotFoundError("Invitation not found", code="invitation_not_found")
        if inv.accepted_at is not None:
            raise AppError("Invitation has already been accepted")
        inv.revoked_at = datetime.now(timezone.utc)
        await record_audit_event(
            self.db,
            action="ORG_INVITATION_REVOKED",
            resource_type="organization_invitation",
            resource_id=str(inv.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
        )
        await self.db.commit()

    async def accept_invitation(
        self,
        actor: User,
        raw_token: str,
        request: Optional[Request] = None,
    ) -> AcceptOrgInviteResponse:
        inv_meta = (
            await self.db.execute(
                text(
                    "SELECT invitation_id, organization_id, email, role, team_id, expires_at, "
                    "accepted_at, revoked_at, org_name, org_status "
                    "FROM public.tf_lookup_org_invite_by_token_hash(:token_hash)"
                ),
                {"token_hash": hash_token(raw_token)},
            )
        ).mappings().first()
        if inv_meta is None:
            raise NotFoundError("Invitation not found", code="invitation_not_found")

        if inv_meta["revoked_at"] is not None:
            raise AppError("Invitation has been revoked", code="invitation_revoked")
        if inv_meta["accepted_at"] is not None:
            raise AppError("Invitation has already been accepted", code="invitation_already_used")

        now = datetime.now(timezone.utc)
        raw_exp = inv_meta["expires_at"]
        expires_at = raw_exp if raw_exp.tzinfo else raw_exp.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            raise AppError("Invitation has expired", code="invitation_expired")

        if actor.email.strip().lower() != inv_meta["email"].strip().lower():
            raise ForbiddenError(
                "This invitation was issued for a different email address",
                code="invitation_email_mismatch",
            )

        if inv_meta["org_status"] != "ACTIVE":
            raise ForbiddenError("Organization is unavailable or suspended")

        # Bind strictly to invited organization via SET LOCAL before mutating tenant rows
        org_id = inv_meta["organization_id"]
        await set_tenant_context(self.db, org_id)

        inv = await self.repo.get_invitation_by_id(org_id, inv_meta["invitation_id"])
        if inv is None:
            raise NotFoundError("Invitation not found", code="invitation_not_found")

        existing = await self.repo.get_membership(org_id, actor.id)
        if existing is None:
            self.db.add(
                OrganizationMembership(
                    organization_id=org_id,
                    user_id=actor.id,
                    role=inv.role,
                    status="ACTIVE",
                )
            )
        else:
            if existing.status == "SUSPENDED":
                existing.status = "ACTIVE"
            if ORG_ROLE_LEVEL_MAP[inv.role] > ORG_ROLE_LEVEL_MAP.get(existing.role, OrgRoleLevel.GUEST):
                existing.role = inv.role

        if inv.team_id is not None and inv.role != "GUEST":
            existing_tm = (
                await self.db.execute(
                    select(TeamMember).where(
                        TeamMember.team_id == inv.team_id,
                        TeamMember.user_id == actor.id,
                    )
                )
            ).scalar_one_or_none()
            if existing_tm is None:
                self.db.add(
                    TeamMember(
                        organization_id=org_id,
                        team_id=inv.team_id,
                        user_id=actor.id,
                        role="MEMBER",
                    )
                )

        inv.accepted_at = now
        await record_audit_event(
            self.db,
            action="ORG_INVITATION_ACCEPTED",
            resource_type="organization_invitation",
            resource_id=str(inv.id),
            organization_id=org_id,
            actor_id=actor.id,
            request=request,
            metadata={"role": inv.role},
        )
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(org_id, permissions_changed=True)
        return AcceptOrgInviteResponse(
            message="Organization invitation accepted",
            organization_id=org_id,
            organization_name=inv_meta["org_name"],
            role=inv.role,
        )

    def get_permissions_summary(self, ctx: OrganizationContext) -> OrganizationPermissionsResponse:
        if ctx.membership is not None:
            my_role = ctx.membership.role
            my_perms = get_org_permissions_for_role(my_role)
        elif ctx.user.is_superadmin:
            my_role = "SUPER_ADMIN"
            my_perms = sorted(p.value for p in DEFAULT_ORG_ROLE_PERMISSIONS["ORG_OWNER"])
        else:
            my_role = None
            my_perms = []

        org_roles = [
            RoleMatrixEntry(role=role, permissions=sorted(p.value for p in perms))
            for role, perms in DEFAULT_ORG_ROLE_PERMISSIONS.items()
        ]
        project_roles = [
            RoleMatrixEntry(role=role, permissions=sorted(p.value for p in perms))
            for role, perms in DEFAULT_PROJECT_ROLE_PERMISSIONS.items()
        ]
        return OrganizationPermissionsResponse(
            organization_id=ctx.organization.id,
            my_role=my_role,
            my_permissions=my_perms,
            org_roles=org_roles,
            project_roles=project_roles,
        )

    @staticmethod
    def _assert_role_assignment_allowed(ctx: OrganizationContext, target_role: str) -> None:
        if ctx.user.is_superadmin:
            return
        actor_role = ctx.membership.role if ctx.membership else ""
        if actor_role == "ORG_OWNER":
            return
        if actor_role == "ORG_ADMIN" and target_role in ("MEMBER", "GUEST", "ORG_ADMIN"):
            return
        raise ForbiddenError(
            f"Role '{actor_role}' is not permitted to assign role '{target_role}'",
            code="role_escalation_denied",
        )

    @staticmethod
    def _to_member_read(row: OrganizationMembership) -> OrganizationMemberRead:
        return OrganizationMemberRead(
            id=row.id,
            organization_id=row.organization_id,
            user_id=row.user_id,
            email=row.user.email,
            full_name=row.user.full_name,
            job_title=row.user.job_title,
            is_active=row.user.is_active,
            role=row.role,
            status=row.status,
            joined_at=row.joined_at,
        )
