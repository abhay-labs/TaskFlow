from dataclasses import dataclass, field
import hashlib
from typing import Any, Optional
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.logging import redact_sensitive
from app.database.base import utc_now
from app.modules.automation.models import AUTOMATION_TRIGGERS, AutomationOutbox


@dataclass(frozen=True)
class AutomationChainContext:
    """Propagates causal correlation and loop/depth bounds across nested domain mutations."""

    correlation_id: uuid.UUID
    causation_id: Optional[uuid.UUID] = None
    depth: int = 0
    visited_rule_ids: tuple[str, ...] = field(default_factory=tuple)
    source_type: str = "USER"


def build_automation_idempotency_key(*parts: object) -> str:
    canonical = ":".join("none" if p is None else str(p) for p in parts)
    if len(canonical) <= 180:
        return canonical
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return f"{canonical[:147]}:{digest}"


async def enqueue_automation_outbox(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    actor_user_id: Optional[uuid.UUID],
    payload: dict[str, Any],
    idempotency_key: Optional[str] = None,
    chain_ctx: Optional[AutomationChainContext] = None,
) -> AutomationOutbox:
    """Append an automation event inside the active domain transaction."""
    if event_type not in AUTOMATION_TRIGGERS:
        raise ValueError(f"Unsupported automation trigger_event: {event_type}")
    safe_key = idempotency_key or f"auto:{event_type}:{aggregate_type}:{aggregate_id}:{uuid.uuid4().hex}"
    ctx = chain_ctx or AutomationChainContext(correlation_id=uuid.uuid4())
    row = AutomationOutbox(
        organization_id=organization_id,
        project_id=project_id,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        actor_user_id=actor_user_id,
        payload_json=redact_sensitive(payload),
        idempotency_key=safe_key[:180],
        status="PENDING",
        attempt_count=0,
        available_at=utc_now(),
        correlation_id=ctx.correlation_id,
        causation_id=ctx.causation_id,
        depth=ctx.depth,
        visited_rule_ids_json=list(ctx.visited_rule_ids),
        source_type=ctx.source_type,
    )
    db.add(row)
    return row
