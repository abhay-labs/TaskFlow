from datetime import datetime, timedelta, timezone
import uuid
from app.modules.reports.sprint_workload_queries import _dedupe_sprint_snapshots
from app.modules.sprints.models import SprintIssue


def test_dedupe_sprint_snapshots_keeps_latest_without_double_counting():
    sid = uuid.uuid4()
    oid = uuid.uuid4()
    i1 = uuid.uuid4()
    i2 = uuid.uuid4()
    t0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(hours=4)

    sn_old = SprintIssue(
        organization_id=oid,
        sprint_id=sid,
        issue_id=i1,
        added_at=t0,
        removed_at=t0 + timedelta(hours=1),
        story_points_snapshot=3.0,
    )
    sn_new = SprintIssue(
        organization_id=oid,
        sprint_id=sid,
        issue_id=i1,
        added_at=t1,
        removed_at=None,
        story_points_snapshot=5.0,
        outcome_category="DONE",
    )
    sn_other = SprintIssue(
        organization_id=oid,
        sprint_id=sid,
        issue_id=i2,
        added_at=t0,
        removed_at=None,
        story_points_snapshot=2.0,
    )

    deduped = _dedupe_sprint_snapshots([sn_new, sn_old, sn_other])
    assert len(deduped) == 2
    by_id = {d.issue_id: d for d in deduped}
    assert by_id[i1].story_points_snapshot == 5.0
    assert by_id[i1].removed_at is None
    assert by_id[i2].story_points_snapshot == 2.0
