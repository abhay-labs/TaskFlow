from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.config import get_settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.security import generate_opaque_token, hash_password, hash_token
from app.database.session import set_rls_bypass, set_tenant_context
from app.modules.auth.models import User
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import (
    Organization,
    OrganizationMembership,
    OrganizationSettings,
)
from app.modules.projects.dependencies import ProjectContext, get_effective_project_permissions
from app.modules.projects.models import Project, ProjectInvitation, ProjectMembership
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


class ProjectFoundationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.auth_repo = AuthRepository(db)
        self.settings = get_settings()

    async def create_project(
        self,
        ctx: OrganizationContext,
        payload: ProjectCreateRequest,
        request: Optional[Request] = None,
    ) -> ProjectRead:
        normalized_key = payload.key.strip().upper()
        existing = (
            await self.db.execute(
                select(Project).where(
                    Project.organization_id == ctx.organization.id,
                    Project.key == normalized_key,
                    Project.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("Project key already exists in this organization", code="project_key_exists")

        project = Project(
            organization_id=ctx.organization.id,
            key=normalized_key,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
        )
        self.db.add(project)
        await self.db.flush()

        self.db.add(
            ProjectMembership(
                organization_id=ctx.organization.id,
                project_id=project.id,
                user_id=ctx.user.id,
                role="PROJECT_ADMIN",
            )
        )
        await record_audit_event(
            self.db,
            action="PROJECT_CREATED",
            resource_type="project",
            resource_id=str(project.id),
            organization_id=ctx.organization.id,
            actor_id=ctx.user.id,
            request=request,
            metadata={"key": project.key, "name": project.name},
        )
        await self.db.flush()
        out = ProjectRead.model_validate(project)
        out.my_project_role = "PROJECT_ADMIN"
        out.my_permissions = get_effective_project_permissions("PROJECT_ADMIN")
        await self.db.commit()
        return out

    async def list_org_projects(self, ctx: OrganizationContext) -> list[ProjectRead]:
        is_org_privileged = ctx.user.is_superadmin or (
            ctx.membership is not None and ctx.membership.role in ("ORG_OWNER", "ORG_ADMIN")
        )
        memberships = list(
            (
                await self.db.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.organization_id == ctx.organization.id,
                        ProjectMembership.user_id == ctx.user.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        role_by_project = {m.project_id: m.role for m in memberships}

        stmt = select(Project).where(
            Project.organization_id == ctx.organization.id,
            Project.deleted_at.is_(None),
        )
        if not is_org_privileged:
            if not role_by_project:
                return []
            stmt = stmt.where(Project.id.in_(list(role_by_project.keys())))

        stmt = stmt.order_by(Project.key.asc())
        projects = list((await self.db.execute(stmt)).scalars().all())
        results = []
        for p in projects:
            eff_role = (
                "GUEST"
                if (ctx.membership and ctx.membership.role == "GUEST")
                else role_by_project.get(p.id, "PROJECT_ADMIN" if is_org_privileged else "VIEWER")
            )
            item = ProjectRead.model_validate(p)
            item.my_project_role = eff_role
            item.my_permissions = get_effective_project_permissions(eff_role)
            results.append(item)
        return results

    async def list_my_assigned_projects(self, user: User) -> list[AssignedProjectRead]:
        await set_rls_bypass(self.db, True)
        try:
            stmt = (
                select(Project, ProjectMembership.role, Organization, OrganizationMembership.role)
                .join(ProjectMembership, ProjectMembership.project_id == Project.id)
                .join(Organization, Organization.id == Project.organization_id)
                .join(
                    OrganizationMembership,
                    (OrganizationMembership.organization_id == Organization.id)
                    & (OrganizationMembership.user_id == user.id),
                )
                .where(
                    ProjectMembership.user_id == user.id,
                    Project.deleted_at.is_(None),
                    Organization.deleted_at.is_(None),
                    Organization.status == "ACTIVE",
                    OrganizationMembership.status == "ACTIVE",
                )
                .order_by(Organization.name.asc(), Project.key.asc())
            )
            rows = (await self.db.execute(stmt)).all()
            out = []
            for proj, proj_role, org, org_role in rows:
                eff_role = "GUEST" if org_role == "GUEST" else proj_role
                out.append(
                    AssignedProjectRead(
                        id=proj.id,
                        organization_id=proj.organization_id,
                        key=proj.key,
                        name=proj.name,
                        description=proj.description,
                        is_archived=proj.is_archived,
                        created_at=proj.created_at,
                        updated_at=proj.updated_at,
                        my_project_role=eff_role,
                        my_permissions=get_effective_project_permissions(eff_role),
                        organization_name=org.name,
                        organization_slug=org.slug,
                        org_role=org_role,
                    )
                )
            return out
        finally:
            await set_rls_bypass(self.db, False)

    async def list_members(self, pctx: ProjectContext) -> list[ProjectMemberRead]:
        stmt = (
            select(ProjectMembership)
            .options(selectinload(ProjectMembership.user))
            .where(ProjectMembership.project_id == pctx.project.id)
            .order_by(ProjectMembership.joined_at.asc())
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        return [
            ProjectMemberRead(
                id=r.id,
                project_id=r.project_id,
                user_id=r.user_id,
                email=r.user.email,
                full_name=r.user.full_name,
                role=r.role,
                joined_at=r.joined_at,
            )
            for r in rows
        ]

    async def add_member(
        self,
        pctx: ProjectContext,
        payload: ProjectMemberAddRequest,
        request: Optional[Request] = None,
    ) -> ProjectMemberRead:
        org_mem = (
            await self.db.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == pctx.org_ctx.organization.id,
                    OrganizationMembership.user_id == payload.user_id,
                    OrganizationMembership.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if org_mem is None:
            raise AppError(
                "User must be an active organization member (or invited via guest invitation)",
                code="user_not_in_organization",
            )
        if org_mem.role == "GUEST" and payload.role != "GUEST":
            raise ForbiddenError(
                "External guests can only hold the GUEST project role",
                code="guest_role_cap",
            )

        existing = (
            await self.db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == pctx.project.id,
                    ProjectMembership.user_id == payload.user_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("User is already assigned to this project")

        pm = ProjectMembership(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            user_id=payload.user_id,
            role=payload.role,
        )
        self.db.add(pm)
        await self.db.flush()

        await record_audit_event(
            self.db,
            action="PROJECT_MEMBER_ADDED",
            resource_type="project_membership",
            resource_id=str(pm.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "user_id": str(payload.user_id), "role": payload.role},
        )
        loaded = (
            await self.db.execute(
                select(ProjectMembership)
                .options(selectinload(ProjectMembership.user))
                .where(ProjectMembership.id == pm.id)
            )
        ).scalar_one()
        out = ProjectMemberRead(
            id=loaded.id,
            project_id=loaded.project_id,
            user_id=loaded.user_id,
            email=loaded.user.email,
            full_name=loaded.user.full_name,
            role=loaded.role,
            joined_at=loaded.joined_at,
        )
        await self.db.commit()
        return out

    async def update_member_role(
        self,
        pctx: ProjectContext,
        membership_id: uuid.UUID,
        payload: ProjectMemberUpdateRequest,
        request: Optional[Request] = None,
    ) -> ProjectMemberRead:
        pm = (
            await self.db.execute(
                select(ProjectMembership)
                .options(selectinload(ProjectMembership.user))
                .where(
                    ProjectMembership.id == membership_id,
                    ProjectMembership.project_id == pctx.project.id,
                )
            )
        ).scalar_one_or_none()
        if pm is None:
            raise NotFoundError("Project membership not found")

        org_mem = (
            await self.db.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == pctx.org_ctx.organization.id,
                    OrganizationMembership.user_id == pm.user_id,
                )
            )
        ).scalar_one_or_none()
        if org_mem and org_mem.role == "GUEST" and payload.role != "GUEST":
            raise ForbiddenError("External guests can only hold the GUEST project role", code="guest_role_cap")

        pm.role = payload.role
        await record_audit_event(
            self.db,
            action="PROJECT_MEMBER_ROLE_CHANGED",
            resource_type="project_membership",
            resource_id=str(pm.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"role": payload.role},
        )
        await self.db.commit()
        return ProjectMemberRead(
            id=pm.id,
            project_id=pm.project_id,
            user_id=pm.user_id,
            email=pm.user.email,
            full_name=pm.user.full_name,
            role=pm.role,
            joined_at=pm.joined_at,
        )

    async def remove_member(
        self,
        pctx: ProjectContext,
        membership_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        pm = (
            await self.db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.id == membership_id,
                    ProjectMembership.project_id == pctx.project.id,
                )
            )
        ).scalar_one_or_none()
        if pm is None:
            raise NotFoundError("Project membership not found")
        target_uid = pm.user_id
        await self.db.delete(pm)
        await record_audit_event(
            self.db,
            action="PROJECT_MEMBER_REMOVED",
            resource_type="project_membership",
            resource_id=str(membership_id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "removed_user_id": str(target_uid)},
        )
        await self.db.commit()

    async def create_invitation(
        self,
        pctx: ProjectContext,
        payload: ProjectInviteCreateRequest,
        request: Optional[Request] = None,
    ) -> ProjectInviteRead:
        if payload.role == "GUEST":
            org_settings = (
                await self.db.execute(
                    select(OrganizationSettings).where(
                        OrganizationSettings.organization_id == pctx.org_ctx.organization.id
                    )
                )
            ).scalar_one_or_none()
            if org_settings is not None and not org_settings.allow_guest_invites:
                raise ForbiddenError("Guest invitations are disabled in organization settings")

        raw_token = generate_opaque_token()
        inv = ProjectInvitation(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            email=payload.email.strip().lower(),
            role=payload.role,
            token_hash=hash_token(raw_token),
            invited_by_id=pctx.org_ctx.user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours),
        )
        self.db.add(inv)
        await self.db.flush()

        await record_audit_event(
            self.db,
            action="PROJECT_INVITATION_CREATED",
            resource_type="project_invitation",
            resource_id=str(inv.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "email": inv.email, "role": inv.role},
        )
        await self.db.flush()
        out = ProjectInviteRead.model_validate(inv)
        if self.settings.APP_ENV in ("development", "test"):
            out.invitation_token = raw_token
        await self.db.commit()
        return out

    async def list_invitations(self, pctx: ProjectContext) -> list[ProjectInviteRead]:
        stmt = (
            select(ProjectInvitation)
            .where(ProjectInvitation.project_id == pctx.project.id)
            .order_by(desc(ProjectInvitation.created_at))
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        return [ProjectInviteRead.model_validate(r) for r in rows]

    async def revoke_invitation(
        self,
        pctx: ProjectContext,
        invitation_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        inv = (
            await self.db.execute(
                select(ProjectInvitation).where(
                    ProjectInvitation.id == invitation_id,
                    ProjectInvitation.project_id == pctx.project.id,
                )
            )
        ).scalar_one_or_none()
        if inv is None:
            raise NotFoundError("Project invitation not found")
        if inv.accepted_at is not None:
            raise AppError("Invitation has already been accepted")
        inv.revoked_at = datetime.now(timezone.utc)
        await record_audit_event(
            self.db,
            action="PROJECT_INVITATION_REVOKED",
            resource_type="project_invitation",
            resource_id=str(inv.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
        )
        await self.db.commit()

    async def preview_invitation(self, raw_token: str) -> ProjectInvitePreviewResponse:
        await set_rls_bypass(self.db, True)
        try:
            inv = await self._load_invitation_raw(raw_token)
            proj = (
                await self.db.execute(select(Project).where(Project.id == inv.project_id))
            ).scalar_one()
            org = (
                await self.db.execute(select(Organization).where(Organization.id == inv.organization_id))
            ).scalar_one()
            existing_user = await self.auth_repo.get_user_by_email(inv.email)
            now = datetime.now(timezone.utc)
            exp = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
            return ProjectInvitePreviewResponse(
                project_id=proj.id,
                project_name=proj.name,
                project_key=proj.key,
                organization_id=org.id,
                organization_name=org.name,
                invited_email=inv.email,
                role=inv.role,
                account_exists=existing_user is not None,
                expired=exp <= now,
                already_accepted=inv.accepted_at is not None,
                revoked=inv.revoked_at is not None,
            )
        finally:
            await set_rls_bypass(self.db, False)

    async def accept_invitation_existing_user(
        self,
        actor: User,
        raw_token: str,
        request: Optional[Request] = None,
    ) -> ProjectInviteAcceptResponse:
        await set_rls_bypass(self.db, True)
        try:
            inv, proj, org = await self._validate_consumable_invitation(raw_token)
            if actor.email.strip().lower() != inv.email.strip().lower():
                raise ForbiddenError(
                    "Invitation email does not match the authenticated account",
                    code="invitation_email_mismatch",
                )

            await set_tenant_context(self.db, org.id)
            resp = await self._link_user_to_invited_project(actor, inv, proj, request=request)
            await self.db.commit()
            return resp
        finally:
            await set_rls_bypass(self.db, False)

    async def accept_invitation_and_register(
        self,
        raw_token: str,
        payload: ProjectInviteAcceptRegisterRequest,
        request: Optional[Request] = None,
    ) -> tuple[User, str, str, ProjectInviteAcceptResponse]:
        await set_rls_bypass(self.db, True)
        try:
            inv, proj, org = await self._validate_consumable_invitation(raw_token)
            existing_user = await self.auth_repo.get_user_by_email(inv.email)
            if existing_user is not None:
                raise ConflictError(
                    "An account already exists for this email; please sign in to accept the invitation",
                    code="email_exists",
                )

            user = await self.auth_repo.create_user(
                email=inv.email,
                full_name=payload.full_name,
                password_hash=hash_password(payload.password),
                job_title=payload.job_title,
            )
            auth_service = AuthService(self.db)
            access_token, refresh_token, session_row = await auth_service._issue_session_tokens(
                user, request
            )

            await set_tenant_context(self.db, org.id)
            resp = await self._link_user_to_invited_project(user, inv, proj, request=request)
            await record_audit_event(
                self.db,
                action="GUEST_ACCOUNT_REGISTERED",
                resource_type="user",
                resource_id=str(user.id),
                organization_id=org.id,
                actor_id=user.id,
                request=request,
                metadata={"session_id": str(session_row.id)},
            )
            await self.db.commit()
            await self.db.refresh(user)
            return user, access_token, refresh_token, resp
        finally:
            await set_rls_bypass(self.db, False)

    async def _load_invitation_raw(self, raw_token: str) -> ProjectInvitation:
        inv = (
            await self.db.execute(
                select(ProjectInvitation).where(
                    ProjectInvitation.token_hash == hash_token(raw_token)
                )
            )
        ).scalar_one_or_none()
        if inv is None:
            raise NotFoundError("Project invitation not found", code="invitation_not_found")
        return inv

    async def _validate_consumable_invitation(
        self, raw_token: str
    ) -> tuple[ProjectInvitation, Project, Organization]:
        inv = await self._load_invitation_raw(raw_token)
        if inv.revoked_at is not None:
            raise AppError("Invitation has been revoked", code="invitation_revoked")
        if inv.accepted_at is not None:
            raise AppError("Invitation has already been accepted", code="invitation_already_used")
        now = datetime.now(timezone.utc)
        exp = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise AppError("Invitation has expired", code="invitation_expired")

        proj = (
            await self.db.execute(
                select(Project).where(Project.id == inv.project_id, Project.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        org = (
            await self.db.execute(
                select(Organization).where(
                    Organization.id == inv.organization_id, Organization.deleted_at.is_(None)
                )
            )
        ).scalar_one_or_none()
        if proj is None or org is None or org.status != "ACTIVE":
            raise ForbiddenError("Invited project or organization is unavailable")
        return inv, proj, org

    async def _link_user_to_invited_project(
        self,
        user: User,
        inv: ProjectInvitation,
        proj: Project,
        *,
        request: Optional[Request],
    ) -> ProjectInviteAcceptResponse:
        org_mem = (
            await self.db.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == inv.organization_id,
                    OrganizationMembership.user_id == user.id,
                )
            )
        ).scalar_one_or_none()

        target_org_role = "GUEST" if inv.role == "GUEST" else "MEMBER"
        if org_mem is None:
            self.db.add(
                OrganizationMembership(
                    organization_id=inv.organization_id,
                    user_id=user.id,
                    role=target_org_role,
                    status="ACTIVE",
                )
            )
        elif org_mem.status == "SUSPENDED":
            org_mem.status = "ACTIVE"

        effective_proj_role = "GUEST" if (org_mem and org_mem.role == "GUEST") else inv.role
        pm = (
            await self.db.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == proj.id,
                    ProjectMembership.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if pm is None:
            self.db.add(
                ProjectMembership(
                    organization_id=inv.organization_id,
                    project_id=proj.id,
                    user_id=user.id,
                    role=effective_proj_role,
                )
            )

        inv.accepted_at = datetime.now(timezone.utc)
        await record_audit_event(
            self.db,
            action="PROJECT_INVITATION_ACCEPTED",
            resource_type="project_invitation",
            resource_id=str(inv.id),
            organization_id=inv.organization_id,
            actor_id=user.id,
            request=request,
            metadata={"project_id": str(proj.id), "role": effective_proj_role},
        )
        return ProjectInviteAcceptResponse(
            message="Project invitation accepted",
            organization_id=inv.organization_id,
            project_id=proj.id,
            project_name=proj.name,
            role=effective_proj_role,
        )
