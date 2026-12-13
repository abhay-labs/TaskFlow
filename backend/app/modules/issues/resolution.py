from datetime import datetime
from typing import Optional
from app.database.base import utc_now
from app.modules.issues.models import Issue


def sync_issue_resolved_at(
    issue: Issue,
    *,
    target_category: str,
    now: Optional[datetime] = None,
) -> None:
    """Maintain Issue.resolved_at consistently across DONE and non-DONE transitions.

    - Entering a DONE-category status when unresolved records the UTC resolution timestamp.
    - Transitioning between two DONE statuses preserves the existing resolved_at timestamp.
    - Reopening to a non-DONE category clears resolved_at so re-resolution captures the new timestamp.
    """
    if target_category == "DONE":
        if issue.resolved_at is None:
            issue.resolved_at = now or utc_now()
    else:
        issue.resolved_at = None
