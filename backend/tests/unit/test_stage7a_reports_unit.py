from datetime import date, datetime, timedelta, timezone
import uuid
import pytest
from pydantic import ValidationError
from app.core.permissions import (
    OrgPermission,
    ProjectPermission,
    org_role_has_permission,
    project_role_has_permission,
)
from app.modules.issues.models import Issue
from app.modules.issues.resolution import sync_issue_resolved_at
from app.modules.reports.cache import ReportsCache
from app.modules.reports.csv_export import render_csv_bytes, sanitize_csv_cell
from app.modules.reports.queries import build_duration_histogram, build_duration_stats
from app.modules.reports.schemas import ReportFilterParams


def test_stage7a_permissions_matrix():
    assert org_role_has_permission("ORG_OWNER", OrgPermission.VIEW_ORG_REPORTS) is True
    assert org_role_has_permission("ORG_ADMIN", OrgPermission.VIEW_ORG_REPORTS) is True
    assert org_role_has_permission("MEMBER", OrgPermission.VIEW_ORG_REPORTS) is True
    assert org_role_has_permission("GUEST", OrgPermission.VIEW_ORG_REPORTS) is False
    assert org_role_has_permission("GUEST", OrgPermission.EXPORT_ORG_REPORTS) is False

    assert project_role_has_permission("GUEST", ProjectPermission.VIEW_REPORTS) is True
    assert project_role_has_permission("GUEST", ProjectPermission.EXPORT_REPORTS) is False
    assert project_role_has_permission("VIEWER", ProjectPermission.VIEW_REPORTS) is True
    assert project_role_has_permission("VIEWER", ProjectPermission.EXPORT_REPORTS) is True
    assert project_role_has_permission("PROJECT_ADMIN", ProjectPermission.EXPORT_REPORTS) is True


def test_report_filter_params_validation():
    default_f = ReportFilterParams()
    assert default_f.date_from is not None and default_f.date_to is not None
    assert (default_f.date_to - default_f.date_from).days == 29
    assert default_f.effective_granularity == "day"

    custom_long = ReportFilterParams(
        preset="custom",
        date_from=date(2026, 1, 1),
        date_to=date(2026, 5, 1),
    )
    assert custom_long.effective_granularity == "week"

    with pytest.raises(ValidationError):
        ReportFilterParams(preset="custom")

    with pytest.raises(ValidationError):
        ReportFilterParams(
            preset="custom",
            date_from=date(2026, 6, 10),
            date_to=date(2026, 6, 1),
        )

    with pytest.raises(ValidationError):
        ReportFilterParams(
            preset="custom",
            date_from=date(2025, 1, 1),
            date_to=date(2026, 2, 1),
        )


def test_csv_formula_injection_neutralization():
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("-2+3") == "'-2+3"
    assert sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_csv_cell("\t=1+1") == "'\t=1+1"
    assert sanitize_csv_cell("  =1+1") == "'  =1+1"
    assert sanitize_csv_cell(42) == "42"
    assert sanitize_csv_cell(3.14) == "3.14"
    assert sanitize_csv_cell("Safe Issue Summary") == "Safe Issue Summary"

    raw = render_csv_bytes(
        ["key", "summary", "points"],
        [["PRJ-1", "=HYPERLINK(\"http://evil\")", 5]],
    ).decode("utf-8")
    assert "'=HYPERLINK" in raw


def test_duration_stats_and_histogram():
    empty = build_duration_stats([])
    assert empty.sample_size == 0
    assert empty.avg_hours is None
    assert empty.median_hours is None

    stats = build_duration_stats([2.0, 10.0, 30.0, 90.0, 200.0])
    assert stats.sample_size == 5
    assert stats.min_hours == 2.0
    assert stats.max_hours == 200.0
    assert stats.median_hours == 30.0

    hist = build_duration_histogram([2.0, 10.0, 30.0, 90.0, 200.0])
    assert [b.count for b in hist] == [1, 1, 1, 1, 1]


def test_sync_issue_resolved_at_reopen_lifecycle():
    t1 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    t2 = t1 + timedelta(hours=5)
    t3 = t1 + timedelta(hours=10)
    t4 = t1 + timedelta(hours=15)

    issue = Issue(
        organization_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        issue_number=1,
        issue_key="TF-1",
        issue_type="TASK",
        status="OPEN",
        priority="MEDIUM",
        summary="Lifecycle test",
        reporter_id=uuid.uuid4(),
        created_by_id=uuid.uuid4(),
        updated_by_id=uuid.uuid4(),
    )
    assert issue.resolved_at is None

    sync_issue_resolved_at(issue, target_category="IN_PROGRESS", now=t1)
    assert issue.resolved_at is None

    sync_issue_resolved_at(issue, target_category="DONE", now=t2)
    assert issue.resolved_at == t2

    # Transitioning between two DONE statuses must preserve original resolution time
    sync_issue_resolved_at(issue, target_category="DONE", now=t3)
    assert issue.resolved_at == t2

    # Reopening clears resolved_at
    sync_issue_resolved_at(issue, target_category="IN_PROGRESS", now=t3)
    assert issue.resolved_at is None

    # Re-resolving records the new resolution timestamp
    sync_issue_resolved_at(issue, target_category="DONE", now=t4)
    assert issue.resolved_at == t4


def test_reports_cache_key_isolation():
    org_id = uuid.uuid4()
    u1 = uuid.uuid4()
    u2 = uuid.uuid4()
    params = ReportFilterParams().cache_key_dict()

    fp_admin = ReportsCache.build_access_fingerprint(
        user_id=u1, org_role="ORG_ADMIN", is_superadmin=False
    )
    fp_member1 = ReportsCache.build_access_fingerprint(
        user_id=u1, org_role="MEMBER", is_superadmin=False, project_role="VIEWER"
    )
    fp_member2 = ReportsCache.build_access_fingerprint(
        user_id=u2, org_role="MEMBER", is_superadmin=False, project_role="VIEWER"
    )
    fp_guest = ReportsCache.build_access_fingerprint(
        user_id=u2, org_role="GUEST", is_superadmin=False, project_role="GUEST"
    )
    assert len({fp_admin, fp_member1, fp_member2, fp_guest}) == 4

    k1 = ReportsCache.build_key(
        organization_id=org_id,
        scope_id="org",
        report_name="dashboard",
        access_fingerprint=fp_member1,
        params_dict=params,
    )
    k2 = ReportsCache.build_key(
        organization_id=org_id,
        scope_id="org",
        report_name="dashboard",
        access_fingerprint=fp_member2,
        params_dict=params,
    )
    assert k1 != k2
