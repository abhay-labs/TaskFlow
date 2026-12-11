from dataclasses import dataclass
from typing import Callable, Optional
import uuid
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.permissions import OrgPermission, org_role_has_permission
from app.database.session import get_db, set_tenant_context
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.organizations.repository import OrganizationRepository


@dataclass(frozen=True)
class OrganizationContext:
    organization: Organization
    membership: Optional[OrganizationMembership]
    user: User

    @property
    def effective_role(self) -> Optional[str]:
        if self.membership is not None:
            return self.membership.role
        if self.user.is_superadmin:
            return "SUPER_ADMIN"
        return None


def require_org_access(
    permission: Optional[OrgPermission] = None,
    *,
    allow_suspended: bool = False,
) -> Callable:
    async def dependency(
        org_id: uuid.UUID,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> OrganizationContext:
        # Bind transaction-scoped tenant context FIRST so RLS isolates all subsequent org queries
        await set_tenant_context(db, org_id)
        repo = OrganizationRepository(db)
        org = await repo.get_by_id(org_id)
        if org is None:
            # Either org doesn't exist OR user/context doesn't match; check membership first or fail closed
            raise NotFoundError("Organization not found", code="organization_not_found")

        membership = await repo.get_membership(org_id, current_user.id)
        if membership is None:
            if not current_user.is_superadmin:
                raise ForbiddenError(
                    "You are not a member of this organization",
                    code="org_membership_required",
                )
        else:
            if membership.status != "ACTIVE":
                raise ForbiddenError(
                    "Your organization membership is suspended",
                    code="org_membership_suspended",
                )

        if org.status != "ACTIVE" and not allow_suspended:
            raise ForbiddenError(
                "Organization is currently suspended",
                code="organization_suspended",
            )

        if permission is not None:
            if membership is not None:
                if not org_role_has_permission(membership.role, permission):
                    raise ForbiddenError(
                        f"Missing required organization permission: {permission.value}",
                        code="insufficient_org_permission",
                    )
            elif not current_user.is_superadmin:
                raise ForbiddenError("Insufficient organization permissions")

        return OrganizationContext(organization=org, membership=membership, user=current_user)

    return dependency
