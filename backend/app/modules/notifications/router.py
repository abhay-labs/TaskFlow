from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission
from app.database.session import get_db
from app.modules.notifications.audit import AuditEventRead, list_org_audit_events
from app.modules.notifications.schemas import (
    BatchReadNotificationsRequest,
    BatchReadNotificationsResponse,
    NotificationEventTypeLiteral,
    NotificationPreferencesRead,
    NotificationPreferencesUpdateRequest,
    NotificationRead,
    PaginatedEmailDeliveryLogsRead,
    PaginatedNotificationsRead,
    UnreadCountRead,
)
from app.modules.notifications.service import NotificationInboxService
from app.modules.organizations.dependencies import OrganizationContext, require_org_access

router = APIRouter(prefix="/organizations/{org_id}/audit-logs", tags=["Audit Logs"])
notifications_router = APIRouter(tags=["Notifications & Preferences"])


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


@notifications_router.get(
    "/organizations/{org_id}/notifications",
    response_model=PaginatedNotificationsRead,
)
async def list_my_notifications(
    is_read: Optional[bool] = Query(default=None),
    event_type: Optional[NotificationEventTypeLiteral] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> PaginatedNotificationsRead:
    svc = NotificationInboxService(db)
    return await svc.list_notifications(
        org_ctx.organization.id,
        org_ctx.user.id,
        is_read=is_read,
        event_type=event_type,
        page=page,
        page_size=page_size,
    )


@notifications_router.get(
    "/organizations/{org_id}/notifications/unread-count",
    response_model=UnreadCountRead,
)
async def get_my_unread_count(
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> UnreadCountRead:
    svc = NotificationInboxService(db)
    count = await svc.get_unread_count(org_ctx.organization.id, org_ctx.user.id)
    return UnreadCountRead(unread_count=count)


@notifications_router.patch(
    "/organizations/{org_id}/notifications/{notification_id}/read",
    response_model=NotificationRead,
)
async def mark_notification_read(
    notification_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> NotificationRead:
    svc = NotificationInboxService(db)
    return await svc.mark_read(org_ctx.organization.id, org_ctx.user.id, notification_id)


@notifications_router.post(
    "/organizations/{org_id}/notifications/read-batch",
    response_model=BatchReadNotificationsResponse,
)
async def mark_notifications_read_batch(
    payload: BatchReadNotificationsRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> BatchReadNotificationsResponse:
    svc = NotificationInboxService(db)
    return await svc.mark_read_batch(org_ctx.organization.id, org_ctx.user.id, payload)


@notifications_router.get(
    "/organizations/{org_id}/notification-preferences",
    response_model=NotificationPreferencesRead,
)
async def get_my_notification_preferences(
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> NotificationPreferencesRead:
    svc = NotificationInboxService(db)
    return await svc.get_preferences(org_ctx.organization.id, org_ctx.user.id)


@notifications_router.put(
    "/organizations/{org_id}/notification-preferences",
    response_model=NotificationPreferencesRead,
)
async def update_my_notification_preferences(
    payload: NotificationPreferencesUpdateRequest,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> NotificationPreferencesRead:
    svc = NotificationInboxService(db)
    return await svc.update_preferences(org_ctx.organization.id, org_ctx.user.id, payload)


@notifications_router.get(
    "/organizations/{org_id}/email-delivery-logs",
    response_model=PaginatedEmailDeliveryLogsRead,
)
async def list_org_email_delivery_logs(
    status: Optional[str] = Query(default=None, pattern="^(PENDING|PROCESSING|SENT|FAILED|DEAD_LETTER)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_AUDIT_LOGS)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedEmailDeliveryLogsRead:
    svc = NotificationInboxService(db)
    return await svc.list_email_delivery_logs(
        org_ctx.organization.id,
        status=status,
        page=page,
        page_size=page_size,
    )
