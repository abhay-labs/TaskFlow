import math
from typing import Optional
import uuid
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import NotFoundError
from app.database.base import utc_now
from app.modules.notifications.models import (
    EmailDeliveryLog,
    Notification,
    NotificationPreference,
)
from app.modules.notifications.schemas import (
    BatchReadNotificationsRequest,
    BatchReadNotificationsResponse,
    EmailDeliveryLogAdminRead,
    NotificationPreferencesRead,
    NotificationPreferencesUpdateRequest,
    NotificationRead,
    PaginatedEmailDeliveryLogsRead,
    PaginatedNotificationsRead,
    build_default_event_preferences,
)


class NotificationInboxService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_unread_count(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> int:
        return int(
            (
                await self.db.execute(
                    select(func.count(Notification.id)).where(
                        Notification.organization_id == org_id,
                        Notification.recipient_user_id == user_id,
                        Notification.is_read.is_(False),
                    )
                )
            ).scalar_one()
        )

    async def list_notifications(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        is_read: Optional[bool] = None,
        event_type: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedNotificationsRead:
        filters = [
            Notification.organization_id == org_id,
            Notification.recipient_user_id == user_id,
        ]
        if is_read is not None:
            filters.append(Notification.is_read.is_(is_read))
        if event_type:
            filters.append(Notification.event_type == event_type)

        total = int(
            (await self.db.execute(select(func.count(Notification.id)).where(*filters))).scalar_one()
        )
        unread_count = await self.get_unread_count(org_id, user_id)
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

        rows = (
            await self.db.execute(
                select(Notification)
                .where(*filters)
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()

        return PaginatedNotificationsRead(
            items=[NotificationRead.model_validate(r) for r in rows],
            total=total,
            unread_count=unread_count,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def mark_read(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        notification_id: uuid.UUID,
    ) -> NotificationRead:
        # Strict ownership check: non-owner / cross-tenant receives 404
        row = (
            await self.db.execute(
                select(Notification).where(
                    Notification.id == notification_id,
                    Notification.organization_id == org_id,
                    Notification.recipient_user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Notification not found", code="notification_not_found")

        if not row.is_read:
            row.is_read = True
            row.read_at = utc_now()
            await self.db.flush()
        out = NotificationRead.model_validate(row)
        await self.db.commit()
        return out

    async def list_email_delivery_logs(
        self,
        org_id: uuid.UUID,
        *,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedEmailDeliveryLogsRead:
        filters = [EmailDeliveryLog.organization_id == org_id]
        if status:
            filters.append(EmailDeliveryLog.status == status)
        total = int(
            (await self.db.execute(select(func.count(EmailDeliveryLog.id)).where(*filters))).scalar_one()
        )
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        rows = (
            await self.db.execute(
                select(EmailDeliveryLog)
                .where(*filters)
                .order_by(EmailDeliveryLog.created_at.desc(), EmailDeliveryLog.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return PaginatedEmailDeliveryLogsRead(
            items=[EmailDeliveryLogAdminRead.model_validate(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def mark_read_batch(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: BatchReadNotificationsRequest,
    ) -> BatchReadNotificationsResponse:
        now = utc_now()
        stmt = (
            update(Notification)
            .where(
                Notification.organization_id == org_id,
                Notification.recipient_user_id == user_id,
                Notification.is_read.is_(False),
            )
            .values(is_read=True, read_at=now)
        )
        if not payload.mark_all:
            ids = list(dict.fromkeys(payload.notification_ids or []))
            if not ids:
                unread = await self.get_unread_count(org_id, user_id)
                return BatchReadNotificationsResponse(updated_count=0, unread_count=unread)
            stmt = stmt.where(Notification.id.in_(ids))

        res = await self.db.execute(stmt)
        updated_count = int(res.rowcount or 0)
        await self.db.flush()
        unread = await self.get_unread_count(org_id, user_id)
        await self.db.commit()
        return BatchReadNotificationsResponse(updated_count=updated_count, unread_count=unread)

    async def get_preferences(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationPreferencesRead:
        row = (
            await self.db.execute(
                select(NotificationPreference).where(
                    NotificationPreference.organization_id == org_id,
                    NotificationPreference.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return NotificationPreferencesRead(
                organization_id=org_id,
                user_id=user_id,
                in_app_enabled=True,
                email_enabled=True,
                events=build_default_event_preferences(None),
                updated_at=None,
            )
        return NotificationPreferencesRead(
            organization_id=org_id,
            user_id=user_id,
            in_app_enabled=row.in_app_enabled,
            email_enabled=row.email_enabled,
            events=build_default_event_preferences(row.preferences_json),
            updated_at=row.updated_at,
        )

    async def update_preferences(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: NotificationPreferencesUpdateRequest,
    ) -> NotificationPreferencesRead:
        row = (
            await self.db.execute(
                select(NotificationPreference).where(
                    NotificationPreference.organization_id == org_id,
                    NotificationPreference.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        merged = build_default_event_preferences(row.preferences_json if row else None)
        for evt_key, cfg in payload.events.items():
            merged[evt_key] = cfg
        serialized_json = {k: v.model_dump() for k, v in merged.items()}

        if row is None:
            row = NotificationPreference(
                organization_id=org_id,
                user_id=user_id,
                in_app_enabled=payload.in_app_enabled,
                email_enabled=payload.email_enabled,
                preferences_json=serialized_json,
            )
            self.db.add(row)
        else:
            row.in_app_enabled = payload.in_app_enabled
            row.email_enabled = payload.email_enabled
            row.preferences_json = serialized_json
        await self.db.flush()

        out = NotificationPreferencesRead(
            organization_id=org_id,
            user_id=user_id,
            in_app_enabled=row.in_app_enabled,
            email_enabled=row.email_enabled,
            events=build_default_event_preferences(row.preferences_json),
            updated_at=row.updated_at,
        )
        await self.db.commit()
        return out

    async def list_email_delivery_logs(
        self,
        org_id: uuid.UUID,
        *,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedEmailDeliveryLogsRead:
        filters = [EmailDeliveryLog.organization_id == org_id]
        if status:
            filters.append(EmailDeliveryLog.status == status)
        total = int(
            (await self.db.execute(select(func.count(EmailDeliveryLog.id)).where(*filters))).scalar_one()
        )
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        rows = (
            await self.db.execute(
                select(EmailDeliveryLog)
                .where(*filters)
                .order_by(EmailDeliveryLog.created_at.desc(), EmailDeliveryLog.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return PaginatedEmailDeliveryLogsRead(
            items=[EmailDeliveryLogAdminRead.model_validate(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
