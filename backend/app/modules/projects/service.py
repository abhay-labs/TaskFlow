from datetime import date, datetime, timedelta, timezone
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.config import get_settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.core.security import generate_opaque_token, hash_password, hash_token
from app.database.session import set_tenant_context
from app.modules.auth.models import User
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService
from app.modules.issues.models import Issue
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import (
    Organization,
    OrganizationMembership,
    OrganizationSettings,
)
from app.modules.projects.dependencies import ProjectContext, get_effective_project_permissions
from app.modules.projects.models import Component, Label, Project, ProjectInvitation, ProjectMembership
from app.modules.reports.cache import ReportsCache
from app.modules.workflows.service import WorkflowService
from app.workers.tasks import dispatch_invitation_email
from app.modules.projects.schemas import (
    AssignedProjectRead,
    ComponentCreateRequest,
    ComponentRead,
    ComponentUpdateRequest,
    LabelCreateRequest,
    LabelRead,
    LabelUpdateRequest,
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
    ProjectStatisticsRead,
    ProjectUpdateRequest,
)


class ProjectFoundationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.auth_repo = AuthRepository(db)
        self.settings = get_settings()

    async def _validate_internal_org_user(self, organization_id: uuid.UUID, user_id: uuid.UUID) -> User:
        row = (
            await self.db.execute(
                select(OrganizationMembership, User)
                .join(User, User.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == "ACTIVE",
                    User.is_active.is_(True),
                )
            )
        ).first()
        if row is None:
            raise AppError("Lead user must be an active member of this organization", code="invalid_project_lead")
        org_mem, user = row
        if org_mem.role == "GUEST":
            raise ForbiddenError("External guests cannot be assigned as lead", code="guest_cannot_be_lead")
        return user

    @staticmethod
    def _to_project_read(project: Project, eff_role: Optional[str]) -> ProjectRead:
        out = ProjectRead.model_validate(project)
        out.lead_name = project.lead.full_name if getattr(project, "lead", None) is not None else None
        out.my_project_role = eff_role
        out.my_permissions = get_effective_project_permissions(eff_role) if eff_role else []
        return out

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

        lead_id = payload.lead_id
        if lead_id is not None:
            await self._validate_internal_org_user(ctx.organization.id, lead_id)
        else:
            lead_id = ctx.user.id

        project = Project(
            organization_id=ctx.organization.id,
            key=normalized_key,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            lead_id=lead_id,
            category=payload.category,
            visibility=payload.visibility,
            status="ACTIVE",
            start_date=payload.start_date,
            target_date=payload.target_date,
            created_by_id=ctx.user.id,
            next_issue_number=0,
        )
        self.db.add(project)
        await self.db.flush()

        await WorkflowService(self.db).ensure_project_default_workflow(project, ctx.user.id)

        self.db.add(
            ProjectMembership(
                organization_id=ctx.organization.id,
                project_id=project.id,
                user_id=ctx.user.id,
                role="PROJECT_ADMIN",
            )
        )
        if lead_id and lead_id != ctx.user.id:
            self.db.add(
                ProjectMembership(
                    organization_id=ctx.organization.id,
                    project_id=project.id,
                    user_id=lead_id,
                    role="PROJECT_LEAD",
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
            metadata={"key": project.key, "name": project.name, "visibility": project.visibility},
        )
        await self.db.flush()
        loaded = (
            await self.db.execute(
                select(Project).options(selectinload(Project.lead)).where(Project.id == project.id)
            )
        ).scalar_one()
        out = self._to_project_read(loaded, "PROJECT_ADMIN")
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(ctx.organization.id, project.id)
        return out

    async def list_org_projects(
        self,
        ctx: OrganizationContext,
        *,
        status_filter: str = "ACTIVE",
        query_text: Optional[str] = None,
    ) -> list[ProjectRead]:
        is_org_privileged = ctx.user.is_superadmin or (
            ctx.membership is not None and ctx.membership.role in ("ORG_OWNER", "ORG_ADMIN")
        )
        is_guest = ctx.membership is not None and ctx.membership.role == "GUEST"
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

        stmt = (
            select(Project)
            .options(selectinload(Project.lead))
            .where(
                Project.organization_id == ctx.organization.id,
                Project.deleted_at.is_(None),
            )
        )
        if status_filter == "ACTIVE":
            stmt = stmt.where(Project.is_archived.is_(False))
        elif status_filter == "ARCHIVED":
            stmt = stmt.where(Project.is_archived.is_(True))

        if query_text and query_text.strip():
            pat = f"%{query_text.strip()}%"
            stmt = stmt.where(or_(Project.name.ilike(pat), Project.key.ilike(pat)))

        if not is_org_privileged:
            if is_guest:
                if not role_by_project:
                    return []
                stmt = stmt.where(Project.id.in_(list(role_by_project.keys())))
            else:
                if role_by_project:
                    stmt = stmt.where(
                        or_(
                            Project.id.in_(list(role_by_project.keys())),
                            Project.visibility == "ORGANIZATION",
                        )
                    )
                else:
                    stmt = stmt.where(Project.visibility == "ORGANIZATION")

        stmt = stmt.order_by(Project.key.asc())
        projects = list((await self.db.execute(stmt)).scalars().all())
        results = []
        for p in projects:
            if is_guest:
                eff_role = "GUEST"
            elif p.id in role_by_project:
                eff_role = role_by_project[p.id]
            elif is_org_privileged:
                eff_role = "PROJECT_ADMIN"
            else:
                eff_role = "VIEWER"
            results.append(self._to_project_read(p, eff_role))
        return results

    async def get_project_detail(self, pctx: ProjectContext) -> ProjectRead:
        loaded = (
            await self.db.execute(
                select(Project).options(selectinload(Project.lead)).where(Project.id == pctx.project.id)
            )
        ).scalar_one()
        return self._to_project_read(loaded, pctx.effective_role)

    async def update_project(
        self,
        pctx: ProjectContext,
        payload: ProjectUpdateRequest,
        request: Optional[Request] = None,
    ) -> ProjectRead:
        proj = pctx.project
        if proj.is_archived:
            raise AppError("Archived project cannot be edited until restored", code="project_archived")

        changes: dict[str, object] = {}
        if payload.key is not None:
            if not project_role_has_permission(pctx.effective_role, ProjectPermission.ADMINISTER_PROJECT):
                raise ForbiddenError(
                    "Only Project Admins can alter the project key",
                    code="insufficient_project_permission",
                )
            new_key = payload.key.strip().upper()
            if new_key != proj.key:
                if proj.next_issue_number > 0:
                    raise ConflictError(
                        "Project key cannot change after issues have been created",
                        code="project_key_locked",
                    )
                dup = (
                    await self.db.execute(
                        select(Project).where(
                            Project.organization_id == proj.organization_id,
                            Project.key == new_key,
                            Project.id != proj.id,
                            Project.deleted_at.is_(None),
                        )
                    )
                ).scalar_one_or_none()
                if dup is not None:
                    raise ConflictError("Project key already exists in this organization", code="project_key_exists")
                changes["key"] = f"{proj.key}->{new_key}"
                proj.key = new_key

        if payload.name is not None:
            proj.name = payload.name.strip()
            changes["name"] = proj.name
        if "description" in payload.model_fields_set:
            proj.description = payload.description.strip() if payload.description else None
            changes["description_updated"] = True
        if payload.category is not None:
            proj.category = payload.category
            changes["category"] = proj.category
        if payload.visibility is not None:
            proj.visibility = payload.visibility
            changes["visibility"] = proj.visibility
        if "start_date" in payload.model_fields_set:
            proj.start_date = payload.start_date
        if "target_date" in payload.model_fields_set:
            proj.target_date = payload.target_date
        if proj.start_date and proj.target_date and proj.target_date < proj.start_date:
            raise AppError("target_date cannot precede start_date", code="invalid_project_dates")
        if "lead_id" in payload.model_fields_set:
            if payload.lead_id is not None:
                await self._validate_internal_org_user(proj.organization_id, payload.lead_id)
            proj.lead_id = payload.lead_id
            changes["lead_id"] = str(payload.lead_id) if payload.lead_id else None

        await record_audit_event(
            self.db,
            action="PROJECT_UPDATED",
            resource_type="project",
            resource_id=str(proj.id),
            organization_id=proj.organization_id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata=changes,
        )
        await self.db.flush()
        out = await self.get_project_detail(pctx)
        await self.db.commit()
        await ReportsCache.invalidate_project_reports(proj.organization_id, proj.id)
        return out

    async def archive_project(self, pctx: ProjectContext, request: Optional[Request] = None) -> ProjectRead:
        proj = pctx.project
        if not proj.is_archived:
            proj.is_archived = True
            proj.status = "ARCHIVED"
            proj.archived_at = datetime.now(timezone.utc)
            await record_audit_event(
                self.db,
                action="PROJECT_ARCHIVED",
                resource_type="project",
                resource_id=str(proj.id),
                organization_id=proj.organization_id,
                actor_id=pctx.org_ctx.user.id,
                request=request,
                metadata={"key": proj.key},
            )
            await self.db.flush()
            out = await self.get_project_detail(pctx)
            await self.db.commit()
            await ReportsCache.invalidate_project_reports(proj.organization_id, proj.id)
            return out
        return await self.get_project_detail(pctx)

    async def restore_project(self, pctx: ProjectContext, request: Optional[Request] = None) -> ProjectRead:
        proj = pctx.project
        if proj.is_archived:
            proj.is_archived = False
            proj.status = "ACTIVE"
            proj.archived_at = None
            await record_audit_event(
                self.db,
                action="PROJECT_RESTORED",
                resource_type="project",
                resource_id=str(proj.id),
                organization_id=proj.organization_id,
                actor_id=pctx.org_ctx.user.id,
                request=request,
                metadata={"key": proj.key},
            )
            await self.db.flush()
            out = await self.get_project_detail(pctx)
            await self.db.commit()
            await ReportsCache.invalidate_project_reports(proj.organization_id, proj.id)
            return out
        return await self.get_project_detail(pctx)

    async def get_statistics(self, pctx: ProjectContext) -> ProjectStatisticsRead:
        pid = pctx.project.id
        active_filter = (
            Issue.project_id == pid,
            Issue.deleted_at.is_(None),
            Issue.is_archived.is_(False),
        )
        status_rows = (
            await self.db.execute(
                select(Issue.status, func.count(Issue.id)).where(*active_filter).group_by(Issue.status)
            )
        ).all()
        status_map = {row[0]: int(row[1]) for row in status_rows}
        total_issues = sum(status_map.values())

        type_rows = (
            await self.db.execute(
                select(Issue.issue_type, func.count(Issue.id)).where(*active_filter).group_by(Issue.issue_type)
            )
        ).all()
        prio_rows = (
            await self.db.execute(
                select(Issue.priority, func.count(Issue.id)).where(*active_filter).group_by(Issue.priority)
            )
        ).all()
        archived_count = int(
            (
                await self.db.execute(
                    select(func.count(Issue.id)).where(
                        Issue.project_id == pid,
                        Issue.deleted_at.is_(None),
                        Issue.is_archived.is_(True),
                    )
                )
            ).scalar_one()
        )
        overdue_count = int(
            (
                await self.db.execute(
                    select(func.count(Issue.id)).where(
                        *active_filter,
                        Issue.due_date.is_not(None),
                        Issue.due_date < date.today(),
                        Issue.status.notin_(["RESOLVED", "CLOSED"]),
                    )
                )
            ).scalar_one()
        )
        member_count = int(
            (
                await self.db.execute(
                    select(func.count(ProjectMembership.id)).where(ProjectMembership.project_id == pid)
                )
            ).scalar_one()
        )

        return ProjectStatisticsRead(
            project_id=pid,
            total_issues=total_issues,
            open_issues=status_map.get("OPEN", 0),
            in_progress_issues=status_map.get("IN_PROGRESS", 0),
            resolved_issues=status_map.get("RESOLVED", 0),
            closed_issues=status_map.get("CLOSED", 0),
            archived_issues=archived_count,
            overdue_issues=overdue_count,
            member_count=member_count,
            by_type={row[0]: int(row[1]) for row in type_rows},
            by_priority={row[0]: int(row[1]) for row in prio_rows},
        )

    async def list_my_assigned_projects(self, access_token: str) -> list[AssignedProjectRead]:
        rows = (
            await self.db.execute(
                text(
                    "SELECT project_id, organization_id, key, name, description, is_archived, "
                    "created_at, updated_at, project_role, organization_name, organization_slug, org_role "
                    "FROM public.tf_list_my_projects(:access_token)"
                ),
                {"access_token": access_token},
            )
        ).mappings().all()
        out = []
        for row in rows:
            eff_role = "GUEST" if row["org_role"] == "GUEST" else row["project_role"]
            out.append(
                AssignedProjectRead(
                    id=row["project_id"],
                    organization_id=row["organization_id"],
                    key=row["key"],
                    name=row["name"],
                    description=row["description"],
                    is_archived=row["is_archived"],
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    my_project_role=eff_role,
                    my_permissions=get_effective_project_permissions(eff_role),
                    organization_name=row["organization_name"],
                    organization_slug=row["organization_slug"],
                    org_role=row["org_role"],
                )
            )
        return out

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
        if payload.role == "PROJECT_ADMIN" and not project_role_has_permission(
            pctx.effective_role, ProjectPermission.ADMINISTER_PROJECT
        ):
            raise ForbiddenError(
                "Only Project Admins or Org Admins can grant the PROJECT_ADMIN role",
                code="insufficient_project_permission",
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
        await ReportsCache.invalidate_project_reports(pctx.org_ctx.organization.id, pctx.project.id)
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
        if (pm.role == "PROJECT_ADMIN" or payload.role == "PROJECT_ADMIN") and not project_role_has_permission(
            pctx.effective_role, ProjectPermission.ADMINISTER_PROJECT
        ):
            raise ForbiddenError(
                "Only Project Admins or Org Admins can modify or grant PROJECT_ADMIN",
                code="insufficient_project_permission",
            )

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
        await ReportsCache.invalidate_project_reports(pctx.org_ctx.organization.id, pctx.project.id)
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
        if pm.role == "PROJECT_ADMIN" and not project_role_has_permission(
            pctx.effective_role, ProjectPermission.ADMINISTER_PROJECT
        ):
            raise ForbiddenError(
                "Only Project Admins or Org Admins can remove a PROJECT_ADMIN",
                code="insufficient_project_permission",
            )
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
        await ReportsCache.invalidate_project_reports(pctx.org_ctx.organization.id, pctx.project.id)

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
        dispatch_invitation_email(
            invitation_id=str(inv.id),
            invitation_kind="guest" if inv.role == "GUEST" else "project",
            recipient_email=inv.email,
            target_name=pctx.project.name,
            inviter_name=pctx.org_ctx.user.full_name,
            assigned_role=inv.role,
            raw_token=raw_token,
            expires_at=inv.expires_at,
        )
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
        meta = await self._load_invitation_meta(raw_token)
        existing_user = await self.auth_repo.get_user_by_email(meta["email"])
        now = datetime.now(timezone.utc)
        raw_exp = meta["expires_at"]
        exp = raw_exp if raw_exp.tzinfo else raw_exp.replace(tzinfo=timezone.utc)
        return ProjectInvitePreviewResponse(
            project_id=meta["project_id"],
            project_name=meta["project_name"],
            project_key=meta["project_key"],
            organization_id=meta["organization_id"],
            organization_name=meta["org_name"],
            invited_email=meta["email"],
            role=meta["role"],
            account_exists=existing_user is not None,
            expired=exp <= now,
            already_accepted=meta["accepted_at"] is not None,
            revoked=meta["revoked_at"] is not None,
        )

    async def accept_invitation_existing_user(
        self,
        actor: User,
        raw_token: str,
        request: Optional[Request] = None,
    ) -> ProjectInviteAcceptResponse:
        meta = await self._validate_consumable_invitation_meta(raw_token)
        if actor.email.strip().lower() != meta["email"].strip().lower():
            raise ForbiddenError(
                "Invitation email does not match the authenticated account",
                code="invitation_email_mismatch",
            )

        await set_tenant_context(self.db, meta["organization_id"])
        inv = (
            await self.db.execute(
                select(ProjectInvitation).where(ProjectInvitation.id == meta["invitation_id"])
            )
        ).scalar_one()
        proj = (
            await self.db.execute(select(Project).where(Project.id == meta["project_id"]))
        ).scalar_one()
        resp = await self._link_user_to_invited_project(actor, inv, proj, request=request)
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(meta["organization_id"], permissions_changed=True)
        await ReportsCache.invalidate_project_reports(meta["organization_id"], proj.id)
        return resp

    async def accept_invitation_and_register(
        self,
        raw_token: str,
        payload: ProjectInviteAcceptRegisterRequest,
        request: Optional[Request] = None,
    ) -> tuple[User, str, str, ProjectInviteAcceptResponse]:
        meta = await self._validate_consumable_invitation_meta(raw_token)
        existing_user = await self.auth_repo.get_user_by_email(meta["email"])
        if existing_user is not None:
            raise ConflictError(
                "An account already exists for this email; please sign in to accept the invitation",
                code="email_exists",
            )

        user = await self.auth_repo.create_user(
            email=meta["email"],
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            job_title=payload.job_title,
        )
        auth_service = AuthService(self.db)
        access_token, refresh_token, session_row = await auth_service._issue_session_tokens(
            user, request
        )

        await set_tenant_context(self.db, meta["organization_id"])
        inv = (
            await self.db.execute(
                select(ProjectInvitation).where(ProjectInvitation.id == meta["invitation_id"])
            )
        ).scalar_one()
        proj = (
            await self.db.execute(select(Project).where(Project.id == meta["project_id"]))
        ).scalar_one()
        resp = await self._link_user_to_invited_project(user, inv, proj, request=request)
        await record_audit_event(
            self.db,
            action="GUEST_ACCOUNT_REGISTERED",
            resource_type="user",
            resource_id=str(user.id),
            organization_id=meta["organization_id"],
            actor_id=user.id,
            request=request,
            metadata={"session_id": str(session_row.id)},
        )
        await self.db.flush()
        await self.db.commit()
        await ReportsCache.invalidate_org_reports(meta["organization_id"], permissions_changed=True)
        await ReportsCache.invalidate_project_reports(meta["organization_id"], proj.id)
        return user, access_token, refresh_token, resp

    async def _load_invitation_meta(self, raw_token: str) -> dict:
        row = (
            await self.db.execute(
                text(
                    "SELECT invitation_id, organization_id, project_id, email, role, "
                    "expires_at, accepted_at, revoked_at, project_name, project_key, org_name, org_status "
                    "FROM public.tf_lookup_project_invite_by_token_hash(:token_hash)"
                ),
                {"token_hash": hash_token(raw_token)},
            )
        ).mappings().first()
        if row is None:
            raise NotFoundError("Project invitation not found", code="invitation_not_found")
        return dict(row)

    async def _validate_consumable_invitation_meta(self, raw_token: str) -> dict:
        meta = await self._load_invitation_meta(raw_token)
        if meta["revoked_at"] is not None:
            raise AppError("Invitation has been revoked", code="invitation_revoked")
        if meta["accepted_at"] is not None:
            raise AppError("Invitation has already been accepted", code="invitation_already_used")
        now = datetime.now(timezone.utc)
        raw_exp = meta["expires_at"]
        exp = raw_exp if raw_exp.tzinfo else raw_exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise AppError("Invitation has expired", code="invitation_expired")
        if meta["org_status"] != "ACTIVE":
            raise ForbiddenError("Invited project or organization is unavailable")
        return meta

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

    # --- Labels CRUD (Stage 3) ---
    async def list_labels(self, pctx: ProjectContext) -> list[LabelRead]:
        rows = (
            await self.db.execute(
                select(Label)
                .where(Label.project_id == pctx.project.id)
                .order_by(Label.name.asc())
            )
        ).scalars().all()
        return [LabelRead.model_validate(r) for r in rows]

    async def create_label(
        self,
        pctx: ProjectContext,
        payload: LabelCreateRequest,
        request: Optional[Request] = None,
    ) -> LabelRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        clean_name = payload.name.strip()
        dup = (
            await self.db.execute(
                select(Label).where(
                    Label.project_id == pctx.project.id,
                    func.lower(Label.name) == clean_name.lower(),
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("Label name already exists in this project", code="label_exists")

        label = Label(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            name=clean_name,
            color=payload.color.lower(),
        )
        self.db.add(label)
        await self.db.flush()
        await record_audit_event(
            self.db,
            action="PROJECT_LABEL_CREATED",
            resource_type="label",
            resource_id=str(label.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": label.name},
        )
        out = LabelRead.model_validate(label)
        await self.db.commit()
        return out

    async def update_label(
        self,
        pctx: ProjectContext,
        label_id: uuid.UUID,
        payload: LabelUpdateRequest,
        request: Optional[Request] = None,
    ) -> LabelRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        label = (
            await self.db.execute(
                select(Label).where(Label.id == label_id, Label.project_id == pctx.project.id)
            )
        ).scalar_one_or_none()
        if label is None:
            raise NotFoundError("Label not found", code="label_not_found")
        if payload.name is not None:
            clean_name = payload.name.strip()
            dup = (
                await self.db.execute(
                    select(Label).where(
                        Label.project_id == pctx.project.id,
                        func.lower(Label.name) == clean_name.lower(),
                        Label.id != label.id,
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictError("Label name already exists in this project", code="label_exists")
            label.name = clean_name
        if payload.color is not None:
            label.color = payload.color.lower()
        await record_audit_event(
            self.db,
            action="PROJECT_LABEL_UPDATED",
            resource_type="label",
            resource_id=str(label.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": label.name},
        )
        out = LabelRead.model_validate(label)
        await self.db.commit()
        return out

    async def delete_label(
        self,
        pctx: ProjectContext,
        label_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        label = (
            await self.db.execute(
                select(Label).where(Label.id == label_id, Label.project_id == pctx.project.id)
            )
        ).scalar_one_or_none()
        if label is None:
            raise NotFoundError("Label not found", code="label_not_found")
        name = label.name
        await self.db.delete(label)
        await record_audit_event(
            self.db,
            action="PROJECT_LABEL_DELETED",
            resource_type="label",
            resource_id=str(label_id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": name},
        )
        await self.db.commit()

    # --- Components CRUD (Stage 3) ---
    async def list_components(
        self, pctx: ProjectContext, include_archived: bool = False
    ) -> list[ComponentRead]:
        stmt = (
            select(Component)
            .options(selectinload(Component.lead))
            .where(Component.project_id == pctx.project.id)
        )
        if not include_archived:
            stmt = stmt.where(Component.is_archived.is_(False))
        rows = (await self.db.execute(stmt.order_by(Component.name.asc()))).scalars().all()
        out = []
        for r in rows:
            item = ComponentRead.model_validate(r)
            item.lead_name = r.lead.full_name if r.lead else None
            out.append(item)
        return out

    async def create_component(
        self,
        pctx: ProjectContext,
        payload: ComponentCreateRequest,
        request: Optional[Request] = None,
    ) -> ComponentRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        clean_name = payload.name.strip()
        dup = (
            await self.db.execute(
                select(Component).where(
                    Component.project_id == pctx.project.id,
                    func.lower(Component.name) == clean_name.lower(),
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("Component name already exists in this project", code="component_exists")
        if payload.lead_id is not None:
            await self._validate_internal_org_user(pctx.org_ctx.organization.id, payload.lead_id)

        comp = Component(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            name=clean_name,
            description=payload.description.strip() if payload.description else None,
            lead_id=payload.lead_id,
        )
        self.db.add(comp)
        await self.db.flush()
        await record_audit_event(
            self.db,
            action="PROJECT_COMPONENT_CREATED",
            resource_type="component",
            resource_id=str(comp.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": comp.name},
        )
        loaded = (
            await self.db.execute(
                select(Component).options(selectinload(Component.lead)).where(Component.id == comp.id)
            )
        ).scalar_one()
        out = ComponentRead.model_validate(loaded)
        out.lead_name = loaded.lead.full_name if loaded.lead else None
        await self.db.commit()
        return out

    async def update_component(
        self,
        pctx: ProjectContext,
        component_id: uuid.UUID,
        payload: ComponentUpdateRequest,
        request: Optional[Request] = None,
    ) -> ComponentRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        comp = (
            await self.db.execute(
                select(Component)
                .options(selectinload(Component.lead))
                .where(Component.id == component_id, Component.project_id == pctx.project.id)
            )
        ).scalar_one_or_none()
        if comp is None:
            raise NotFoundError("Component not found", code="component_not_found")
        if payload.name is not None:
            clean_name = payload.name.strip()
            dup = (
                await self.db.execute(
                    select(Component).where(
                        Component.project_id == pctx.project.id,
                        func.lower(Component.name) == clean_name.lower(),
                        Component.id != comp.id,
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictError("Component name already exists in this project", code="component_exists")
            comp.name = clean_name
        if "description" in payload.model_fields_set:
            comp.description = payload.description.strip() if payload.description else None
        if "lead_id" in payload.model_fields_set:
            if payload.lead_id is not None:
                await self._validate_internal_org_user(pctx.org_ctx.organization.id, payload.lead_id)
            comp.lead_id = payload.lead_id
        if payload.is_archived is not None:
            comp.is_archived = payload.is_archived

        await record_audit_event(
            self.db,
            action="PROJECT_COMPONENT_UPDATED",
            resource_type="component",
            resource_id=str(comp.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": comp.name},
        )
        await self.db.flush()
        loaded = (
            await self.db.execute(
                select(Component)
                .execution_options(populate_existing=True)
                .options(selectinload(Component.lead))
                .where(Component.id == comp.id)
            )
        ).scalar_one()
        out = ComponentRead.model_validate(loaded)
        out.lead_name = loaded.lead.full_name if loaded.lead else None
        await self.db.commit()
        return out

    async def delete_component(
        self,
        pctx: ProjectContext,
        component_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> None:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        comp = (
            await self.db.execute(
                select(Component).where(
                    Component.id == component_id, Component.project_id == pctx.project.id
                )
            )
        ).scalar_one_or_none()
        if comp is None:
            raise NotFoundError("Component not found", code="component_not_found")
        name = comp.name
        await self.db.delete(comp)
        await record_audit_event(
            self.db,
            action="PROJECT_COMPONENT_DELETED",
            resource_type="component",
            resource_id=str(component_id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "name": name},
        )
        await self.db.commit()
