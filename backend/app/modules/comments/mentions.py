from collections import Counter
from typing import Iterable, Optional
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import AppError, ForbiddenError
from app.core.middleware import enforce_rate_limit
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.modules.auth.models import User
from app.modules.comments.schemas import CommentVisibilityLiteral, MentionCandidateRead
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.organizations.models import OrganizationMembership
from app.modules.projects.dependencies import load_project_context
from app.modules.projects.models import Project, ProjectMembership


def _resolve_target_project_role(
    org_role: str, project: Project, pm: Optional[ProjectMembership]
) -> Optional[str]:
    if org_role == "GUEST":
        return "GUEST" if pm is not None else None
    if pm is not None:
        return pm.role
    if org_role in ("ORG_OWNER", "ORG_ADMIN"):
        return "PROJECT_ADMIN"
    if project.visibility == "ORGANIZATION":
        return "VIEWER"
    return None


async def search_mention_candidates(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    project_id: uuid.UUID,
    *,
    query: str,
    visibility: CommentVisibilityLiteral = "EXTERNAL",
    limit: int = 10,
) -> list[MentionCandidateRead]:
    """Return active, eligible project members matching a @mention query without leaking emails to Guests."""
    pctx = await load_project_context(org_ctx, project_id, db, ProjectPermission.ADD_COMMENT)
    if visibility == "INTERNAL" and pctx.effective_role == "GUEST":
        raise ForbiddenError(
            "External guests cannot search internal comment mention candidates",
            code="guest_internal_comments_denied",
        )

    await enforce_rate_limit(
        f"mention_search:{org_ctx.user.id}:{org_ctx.organization.id}",
        limit=60,
        window_seconds=60,
    )

    q_clean = query.strip().lower()
    if not q_clean:
        return []

    rows = (
        await db.execute(
            select(User, OrganizationMembership, ProjectMembership)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .outerjoin(
                ProjectMembership,
                (ProjectMembership.project_id == pctx.project.id)
                & (ProjectMembership.user_id == User.id),
            )
            .where(
                OrganizationMembership.organization_id == org_ctx.organization.id,
                OrganizationMembership.status == "ACTIVE",
                User.is_active.is_(True),
            )
        )
    ).all()

    caller_is_guest = pctx.effective_role == "GUEST"
    eligible: list[tuple[User, str]] = []
    for user, om, pm in rows:
        target_role = _resolve_target_project_role(om.role, pctx.project, pm)
        if target_role is None:
            continue
        if visibility == "INTERNAL" and not project_role_has_permission(
            target_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        ):
            continue

        full_lower = user.full_name.lower()
        local_lower = user.email.split("@", 1)[0].lower()
        # Guests match solely against display names (preventing email enumeration)
        if q_clean in full_lower or (not caller_is_guest and q_clean in local_lower):
            eligible.append((user, target_role))

    name_counts = Counter(u.full_name.strip().lower() for u, _ in eligible)
    eligible.sort(key=lambda pair: (pair[0].full_name.lower(), str(pair[0].id)))

    results: list[MentionCandidateRead] = []
    for user, target_role in eligible[:limit]:
        role_label = target_role.replace("_", " ").title()
        has_name_collision = name_counts[user.full_name.strip().lower()] > 1
        if caller_is_guest:
            parts = [role_label]
            if user.job_title:
                parts.append(user.job_title)
            if has_name_collision:
                parts.append(f"#{str(user.id)[:6]}")
            disambiguator = " · ".join(parts)
            email_out = None
        else:
            parts = [role_label, user.email]
            if user.job_title and not has_name_collision:
                parts = [role_label, user.job_title, user.email]
            disambiguator = " · ".join(parts)
            email_out = user.email

        results.append(
            MentionCandidateRead(
                user_id=user.id,
                full_name=user.full_name,
                project_role=target_role,
                job_title=user.job_title,
                disambiguator=disambiguator,
                email=email_out,
            )
        )
    return results


async def validate_mention_targets(
    db: AsyncSession,
    org_id: uuid.UUID,
    project: Project,
    visibility: str,
    mention_user_ids: Iterable[uuid.UUID],
) -> list[User]:
    """Independently verify that every canonical mention UUID is an active, eligible project viewer."""
    unique_ids = list(dict.fromkeys(mention_user_ids))
    if not unique_ids:
        return []

    rows = (
        await db.execute(
            select(User, OrganizationMembership, ProjectMembership)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .outerjoin(
                ProjectMembership,
                (ProjectMembership.project_id == project.id)
                & (ProjectMembership.user_id == User.id),
            )
            .where(
                User.id.in_(unique_ids),
                User.is_active.is_(True),
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.status == "ACTIVE",
            )
        )
    ).all()

    by_id: dict[uuid.UUID, tuple[User, str]] = {}
    for user, om, pm in rows:
        target_role = _resolve_target_project_role(om.role, project, pm)
        if target_role is None:
            continue
        if visibility == "INTERNAL" and not project_role_has_permission(
            target_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        ):
            raise AppError(
                "External guests cannot be mentioned in INTERNAL comments",
                code="mention_visibility_ineligible",
            )
        by_id[user.id] = (user, target_role)

    resolved: list[User] = []
    for uid in unique_ids:
        if uid not in by_id:
            raise AppError(
                "One or more mentioned users do not exist, are inactive, or lack project access",
                code="invalid_mention_target",
            )
        resolved.append(by_id[uid][0])
    return resolved
