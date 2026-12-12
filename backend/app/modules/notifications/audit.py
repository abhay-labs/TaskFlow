from datetime import datetime
from typing import Any, Literal, Optional
import uuid
from fastapi import Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.logging import redact_sensitive
from app.core.middleware import get_client_ip
from app.modules.notifications.models import AuditEvent

AuditOutcome = Literal["SUCCESS", "FAILURE", "DENIED"]


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: Optional[uuid.UUID] = None
    actor_id: Optional[uuid.UUID] = None
    actor_email: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    outcome: str
    ip_address: Optional[str] = None
    metadata_json: dict[str, Any]
    created_at: datetime


async def record_audit_event(
    db: AsyncSession,
    *,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    organization_id: Optional[uuid.UUID] = None,
    actor_id: Optional[uuid.UUID] = None,
    outcome: AuditOutcome = "SUCCESS",
    request: Optional[Request] = None,
    metadata: Optional[dict[str, Any]] = None,
    access_token: Optional[str] = None,
) -> AuditEvent:
    """Append an immutable audit event with automatic sensitive-field redaction."""
    ip_addr = get_client_ip(request)
    ua = request.headers.get("user-agent", "")[:255] if request else None
    cleaned_meta = redact_sensitive(metadata or {})
    tok = access_token or (getattr(request.state, "access_token", None) if request else None)

    dialect_name = db.bind.dialect.name if db.bind else ""
    if organization_id is None and dialect_name == "postgresql":
        import json
        from sqlalchemy import text

        await db.flush()
        new_id = (
            await db.execute(
                text(
                    "SELECT public.tf_insert_global_audit_event("
                    ":access_token, CAST(:actor_id AS uuid), :action, :resource_type, :resource_id, "
                    ":outcome, :ip_address, :user_agent, CAST(:metadata_json AS jsonb))"
                ),
                {
                    "access_token": tok,
                    "actor_id": str(actor_id) if actor_id is not None else None,
                    "action": action,
                    "resource_type": resource_type,
                    "resource_id": str(resource_id) if resource_id is not None else None,
                    "outcome": outcome,
                    "ip_address": ip_addr,
                    "user_agent": ua,
                    "metadata_json": json.dumps(cleaned_meta, default=str),
                },
            )
        ).scalar_one()
        return AuditEvent(
            id=new_id,
            organization_id=None,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            outcome=outcome,
            ip_address=ip_addr,
            user_agent=ua,
            metadata_json=cleaned_meta,
        )

    evt = AuditEvent(
        organization_id=organization_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        outcome=outcome,
        ip_address=ip_addr,
        user_agent=ua,
        metadata_json=cleaned_meta,
    )
    db.add(evt)
    await db.flush()
    return evt


async def list_org_audit_events(
    db: AsyncSession,
    organization_id: uuid.UUID,
    *,
    action: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[AuditEventRead], int]:
    base = select(AuditEvent).where(AuditEvent.organization_id == organization_id)
    if action:
        base = base.where(AuditEvent.action == action)

    total = int((await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
    stmt = (
        base.options(selectinload(AuditEvent.actor))
        .order_by(desc(AuditEvent.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = list((await db.execute(stmt)).scalars().all())
    items = [
        AuditEventRead(
            id=r.id,
            organization_id=r.organization_id,
            actor_id=r.actor_id,
            actor_email=r.actor.email if r.actor else None,
            action=r.action,
            resource_type=r.resource_type,
            resource_id=r.resource_id,
            outcome=r.outcome,
            ip_address=r.ip_address,
            metadata_json=r.metadata_json,
            created_at=r.created_at,
        )
        for r in rows
    ]
    return items, total
