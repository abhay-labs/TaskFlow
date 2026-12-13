from datetime import datetime
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field
from app.modules.notifications.models import NOTIFICATION_EVENT_TYPES

NotificationEventTypeLiteral = Literal[
    "ISSUE_ASSIGNED",
    "ISSUE_MENTIONED",
    "COMMENT_MENTIONED",
    "COMMENT_REPLIED",
    "COMMENT_CREATED",
    "ISSUE_STATUS_CHANGED",
    "ISSUE_PRIORITY_CHANGED",
    "ISSUE_DUE_DATE_CHANGED",
    "AUTOMATION_ALERT",
]


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    recipient_user_id: uuid.UUID
    actor_user_id: Optional[uuid.UUID] = None
    event_type: str
    title: str
    body: str
    resource_type: str
    resource_id: uuid.UUID
    project_id: uuid.UUID
    issue_id: uuid.UUID
    comment_id: Optional[uuid.UUID] = None
    visibility: str
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime


class PaginatedNotificationsRead(BaseModel):
    items: list[NotificationRead]
    total: int
    unread_count: int
    page: int
    page_size: int
    total_pages: int


class UnreadCountRead(BaseModel):
    unread_count: int


class BatchReadNotificationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notification_ids: Optional[list[uuid.UUID]] = Field(default=None, max_length=100)
    mark_all: bool = False


class BatchReadNotificationsResponse(BaseModel):
    updated_count: int
    unread_count: int


class EventChannelPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    in_app: bool = True
    email: bool = True


class NotificationPreferencesRead(BaseModel):
    organization_id: uuid.UUID
    user_id: uuid.UUID
    in_app_enabled: bool
    email_enabled: bool
    events: dict[NotificationEventTypeLiteral, EventChannelPreference]
    updated_at: Optional[datetime] = None


class NotificationPreferencesUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    in_app_enabled: bool = True
    email_enabled: bool = True
    events: dict[NotificationEventTypeLiteral, EventChannelPreference] = Field(default_factory=dict)


def build_default_event_preferences(
    stored: Optional[dict] = None,
) -> dict[str, EventChannelPreference]:
    raw = stored or {}
    out: dict[str, EventChannelPreference] = {}
    for evt in NOTIFICATION_EVENT_TYPES:
        entry = raw.get(evt)
        if isinstance(entry, dict):
            out[evt] = EventChannelPreference(
                in_app=bool(entry.get("in_app", True)),
                email=bool(entry.get("email", True)),
            )
        else:
            out[evt] = EventChannelPreference(in_app=True, email=True)
    return out


class EmailDeliveryLogAdminRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    recipient_user_id: uuid.UUID
    notification_id: Optional[uuid.UUID] = None
    email_type: str
    status: str
    attempts: int
    last_error_code: Optional[str] = None
    provider_message_id: Optional[str] = None
    created_at: datetime
    sent_at: Optional[datetime] = None


class PaginatedEmailDeliveryLogsRead(BaseModel):
    items: list[EmailDeliveryLogAdminRead]
    total: int
    page: int
    page_size: int
    total_pages: int
