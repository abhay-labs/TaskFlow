from typing import Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission
from app.database.session import get_db
from app.modules.notifications.audit import AuditEventRead, list_org_audit_events
from app.modules.organizations.dependencies import OrganizationContext, require_org_access

router = APIRouter(prefix="/organizations/{org_id}/audit-logs", tags=["Audit Logs"])


class PaginatedAuditEventsResponse(BaseModel):
    items: list[AuditEventRead]
    total: int
    page: int
    page_size: int


@router.get("", response_model=PaginatedAuditEventsResponse)
async def list_audit_logs(
    action: Optional[str] = Query(default=None, max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_AUDIT_LOGS)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedAuditEventsResponse:
    items, total = await list_org_audit_events(
        db, ctx.organization.id, action=action, page=page, page_size=page_size
    )
    return PaginatedAuditEventsResponse(items=items, total=total, page=page, page_size=page_size)
