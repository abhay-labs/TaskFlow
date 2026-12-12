from typing import Any, Optional
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.issues.models import IssueHistory


async def record_issue_history(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    issue_id: uuid.UUID,
    actor_id: uuid.UUID,
    event_type: str,
    field_name: Optional[str] = None,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None,
    visibility: str = "EXTERNAL",
    metadata: Optional[dict[str, Any]] = None,
) -> IssueHistory:
    """Append an immutable issue history event inside the active transaction."""
    row = IssueHistory(
        organization_id=organization_id,
        project_id=project_id,
        issue_id=issue_id,
        actor_id=actor_id,
        event_type=event_type,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        visibility=visibility,
        metadata_json=metadata or {},
    )
    db.add(row)
    return row
