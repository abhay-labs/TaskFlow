from dataclasses import dataclass
from typing import Callable, Optional
import uuid
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.permissions import ProjectPermission, get_project_permissions_for_role, project_role_has_permission
from app.database.session import get_db
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.projects.models import Project, ProjectMembership


@dataclass(frozen=True)
class ProjectContext:
    org_ctx: OrganizationContext
    project: Project
    project_membership: Optional[ProjectMembership]
    effective_role: str


async def load_project_context(
    org_ctx: OrganizationContext,
    project_id: uuid.UUID,
    db: AsyncSession,
    permission: Optional[ProjectPermission] = None,
) -> ProjectContext:
    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == org_ctx.organization.id,
                Project.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found", code="project_not_found")

    pm = (
        await db.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project.id,
                ProjectMembership.user_id == org_ctx.user.id,
            )
        )
    ).scalar_one_or_none()

    is_org_privileged = org_ctx.user.is_superadmin or (
        org_ctx.membership is not None
        and org_ctx.membership.role in ("ORG_OWNER", "ORG_ADMIN")
    )

    if pm is not None:
        if org_ctx.membership is not None and org_ctx.membership.role == "GUEST":
            effective_role = "GUEST"
        else:
            effective_role = pm.role
    elif is_org_privileged:
        effective_role = "PROJECT_ADMIN"
    elif (
        project.visibility == "ORGANIZATION"
        and org_ctx.membership is not None
        and org_ctx.membership.role != "GUEST"
    ):
        effective_role = "VIEWER"
    else:
        raise ForbiddenError(
            "You do not have access to this project",
            code="project_access_denied",
        )

    if permission is not None and not project_role_has_permission(effective_role, permission):
        if effective_role == "GUEST" and permission == ProjectPermission.VIEW_INTERNAL_COMMENTS:
            raise ForbiddenError(
                "External guests cannot access internal-only comments",
                code="guest_internal_comments_denied",
            )
        raise ForbiddenError(
            f"Missing required project permission: {permission.value}",
            code="insufficient_project_permission",
        )

    return ProjectContext(
        org_ctx=org_ctx,
        project=project,
        project_membership=pm,
        effective_role=effective_role,
    )


def require_project_access(permission: Optional[ProjectPermission] = None) -> Callable:
    async def dependency(
        project_id: uuid.UUID,
        org_ctx: OrganizationContext = Depends(require_org_access()),
        db: AsyncSession = Depends(get_db),
    ) -> ProjectContext:
        return await load_project_context(org_ctx, project_id, db, permission)

    return dependency


def get_effective_project_permissions(effective_role: str) -> list[str]:
    return get_project_permissions_for_role(effective_role)
