from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import math
from typing import Any, Literal, Optional, Sequence
import uuid
from sqlalchemy import Select, and_, false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.permissions import OrgPermission, org_role_has_permission
from app.modules.boards.models import Board, BoardMembership
from app.modules.issues.models import Issue, IssueHistory
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.projects.models import Project, ProjectMembership
from app.modules.teams.models import Team, TeamMember
from app.modules.reports.schemas import (
    ActiveSprintOverview,
    CreatedVsResolvedPoint,
    CreatedVsResolvedReportRead,
    CycleLeadTimeReportRead,
    DashboardSummaryKpis,
    DurationHistogramBucket,
    DurationStatsRead,
    OrgAnalyticsDashboardRead,
    PriorityDistributionItem,
    PriorityDistributionReportRead,
    ProjectAnalyticsDashboardRead,
    ProjectBreakdownItem,
    ReportFilterParams,
    ResolvedIssueCycleLeadRow,
    StatusDistributionItem,
    StatusDistributionReportRead,
)
from app.modules.sprints.models import Sprint, SprintIssue
from app.modules.workflows.models import Workflow, WorkflowStatus

PRIORITY_ORDER = ("HIGHEST", "HIGH", "MEDIUM", "LOW", "LOWEST")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _percentile_sorted(sorted_values: list[float], pct: float) -> Optional[float]:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return round(sorted_values[0], 2)
    rank = (len(sorted_values) - 1) * pct
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return round(sorted_values[low], 2)
    interpolated = sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (rank - low)
    return round(interpolated, 2)


def build_duration_stats(values: list[float]) -> DurationStatsRead:
    if not values:
        return DurationStatsRead(sample_size=0)
    ordered = sorted(values)
    return DurationStatsRead(
        sample_size=len(ordered),
        avg_hours=round(sum(ordered) / len(ordered), 2),
        median_hours=_percentile_sorted(ordered, 0.5),
        p85_hours=_percentile_sorted(ordered, 0.85),
        p95_hours=_percentile_sorted(ordered, 0.95),
        min_hours=round(ordered[0], 2),
        max_hours=round(ordered[-1], 2),
    )


def build_duration_histogram(values: list[float]) -> list[DurationHistogramBucket]:
    buckets = [
        ("< 4h", 0),
        ("4h - 24h", 0),
        ("1d - 3d", 0),
        ("3d - 7d", 0),
        ("> 7d", 0),
    ]
    counts = [0, 0, 0, 0, 0]
    for h in values:
        if h < 4.0:
            counts[0] += 1
        elif h < 24.0:
            counts[1] += 1
        elif h < 72.0:
            counts[2] += 1
        elif h < 168.0:
            counts[3] += 1
        else:
            counts[4] += 1
    return [DurationHistogramBucket(label=buckets[i][0], count=counts[i]) for i in range(5)]


async def get_accessible_projects(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    *,
    filter_project_id: Optional[uuid.UUID] = None,
    include_archived: bool = False,
) -> list[Project]:
    org_id = org_ctx.organization.id
    stmt = select(Project).where(
        Project.organization_id == org_id,
        Project.deleted_at.is_(None),
    )
    if not include_archived:
        stmt = stmt.where(Project.is_archived.is_(False))
    if filter_project_id is not None:
        stmt = stmt.where(Project.id == filter_project_id)

    role = org_ctx.membership.role if org_ctx.membership else None
    is_privileged = org_ctx.user.is_superadmin or role in {"ORG_OWNER", "ORG_ADMIN"}
    if not is_privileged:
        member_project_ids = select(ProjectMembership.project_id).where(
            ProjectMembership.organization_id == org_id,
            ProjectMembership.user_id == org_ctx.user.id,
        )
        if role == "GUEST":
            stmt = stmt.where(Project.id.in_(member_project_ids))
        else:
            stmt = stmt.where(
                or_(
                    Project.visibility == "ORGANIZATION",
                    Project.id.in_(member_project_ids),
                )
            )
    return list((await db.execute(stmt.order_by(Project.name.asc()))).scalars().all())


async def load_workflow_status_maps(
    db: AsyncSession,
    organization_id: uuid.UUID,
    project_ids: Sequence[uuid.UUID],
) -> tuple[
    dict[uuid.UUID, WorkflowStatus],
    dict[tuple[uuid.UUID, str], WorkflowStatus],
    dict[uuid.UUID, set[str]],
    dict[uuid.UUID, set[str]],
]:
    if not project_ids:
        return {}, {}, {}, {}
    rows = (
        await db.execute(
            select(WorkflowStatus, Workflow.project_id, Workflow.is_default)
            .join(Workflow, Workflow.id == WorkflowStatus.workflow_id)
            .where(
                Workflow.organization_id == organization_id,
                Workflow.project_id.in_(project_ids),
            )
            .order_by(Workflow.is_default.desc(), WorkflowStatus.position.asc())
        )
    ).all()

    by_id: dict[uuid.UUID, WorkflowStatus] = {}
    by_proj_key: dict[tuple[uuid.UUID, str], WorkflowStatus] = {}
    in_progress_keys: dict[uuid.UUID, set[str]] = defaultdict(set)
    done_keys: dict[uuid.UUID, set[str]] = defaultdict(set)

    for ws, proj_id, _is_default in rows:
        by_id[ws.id] = ws
        by_proj_key.setdefault((proj_id, ws.status_key), ws)
        if ws.category == "IN_PROGRESS":
            in_progress_keys[proj_id].add(ws.status_key)
        elif ws.category == "DONE":
            done_keys[proj_id].add(ws.status_key)

    return by_id, by_proj_key, in_progress_keys, done_keys


def resolve_status_meta(
    *,
    project_id: uuid.UUID,
    status_id: Optional[uuid.UUID],
    status_key: str,
    by_id: dict[uuid.UUID, WorkflowStatus],
    by_proj_key: dict[tuple[uuid.UUID, str], WorkflowStatus],
) -> tuple[str, str, str, str, int]:
    ws = by_id.get(status_id) if status_id else None
    if ws is None:
        ws = by_proj_key.get((project_id, status_key))
    if ws is not None:
        return ws.status_key, ws.name, ws.category, ws.color, ws.position
    return status_key, status_key.replace("_", " ").title(), "TO_DO", "#64748b", 999


async def resolve_authorized_team_member_ids(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    team_id: Optional[uuid.UUID],
) -> Optional[set[uuid.UUID]]:
    """Verify directory permission and return member user IDs when filtering by team_id."""
    if team_id is None:
        return None
    role = org_ctx.membership.role if org_ctx.membership else None
    if not org_ctx.user.is_superadmin and not (
        role and org_role_has_permission(role, OrgPermission.VIEW_DIRECTORY)
    ):
        raise ForbiddenError(
            "Directory visibility is required to filter by team",
            code="insufficient_org_permission",
        )
    team_exists = (
        await db.execute(
            select(Team.id).where(
                Team.id == team_id,
                Team.organization_id == org_ctx.organization.id,
                Team.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if team_exists is None:
        raise NotFoundError("Team not found", code="team_not_found")
    return set(
        (
            await db.execute(
                select(TeamMember.user_id).where(
                    TeamMember.organization_id == org_ctx.organization.id,
                    TeamMember.team_id == team_id,
                )
            )
        )
        .scalars()
        .all()
    )


def apply_common_issue_filters(
    stmt: Select,
    *,
    organization_id: uuid.UUID,
    project_ids: Sequence[uuid.UUID],
    filters: ReportFilterParams,
    team_member_ids: Optional[set[uuid.UUID]] = None,
) -> Select:
    stmt = stmt.where(
        Issue.organization_id == organization_id,
        Issue.project_id.in_(project_ids),
        Issue.deleted_at.is_(None),
    )
    if not filters.include_archived:
        stmt = stmt.where(Issue.is_archived.is_(False))
    if filters.issue_type is not None:
        stmt = stmt.where(Issue.issue_type == filters.issue_type)
    if filters.priority is not None:
        stmt = stmt.where(Issue.priority == filters.priority)
    if filters.assignee_id is not None:
        stmt = stmt.where(Issue.assignee_id == filters.assignee_id)
    if team_member_ids is not None:
        if not team_member_ids:
            stmt = stmt.where(false())
        else:
            stmt = stmt.where(Issue.assignee_id.in_(team_member_ids))
    return stmt


async def fetch_filtered_issue_rows(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_ids: Sequence[uuid.UUID],
    filters: ReportFilterParams,
    team_member_ids: Optional[set[uuid.UUID]] = None,
) -> list[Any]:
    if not project_ids or (team_member_ids is not None and not team_member_ids):
        return []
    stmt = select(
        Issue.id,
        Issue.project_id,
        Issue.issue_key,
        Issue.summary,
        Issue.issue_type,
        Issue.status,
        Issue.status_id,
        Issue.priority,
        Issue.assignee_id,
        Issue.story_points,
        Issue.due_date,
        Issue.created_at,
        Issue.resolved_at,
    )
    stmt = apply_common_issue_filters(
        stmt,
        organization_id=organization_id,
        project_ids=project_ids,
        filters=filters,
        team_member_ids=team_member_ids,
    )
    return list((await db.execute(stmt)).all())


async def compute_cycle_lead_time(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_ids: Sequence[uuid.UUID],
    filters: ReportFilterParams,
    scope: Literal["organization", "project"],
    recent_limit: int = 50,
    prefetched_rows: Optional[list[Any]] = None,
    status_maps: Optional[tuple] = None,
    team_member_ids: Optional[set[uuid.UUID]] = None,
) -> CycleLeadTimeReportRead:
    assert filters.date_from is not None and filters.date_to is not None
    if not project_ids or (team_member_ids is not None and not team_member_ids):
        empty_stats = build_duration_stats([])
        return CycleLeadTimeReportRead(
            scope=scope,
            date_from=filters.date_from,
            date_to=filters.date_to,
            resolved_issues_count=0,
            skipped_in_progress_count=0,
            lead_time=empty_stats,
            cycle_time=empty_stats,
            lead_histogram=build_duration_histogram([]),
            cycle_histogram=build_duration_histogram([]),
            recent_issues=[],
        )

    by_id, by_proj_key, in_progress_keys, _done_keys = (
        status_maps
        if status_maps is not None
        else await load_workflow_status_maps(db, organization_id, project_ids)
    )
    rows = (
        prefetched_rows
        if prefetched_rows is not None
        else await fetch_filtered_issue_rows(
            db,
            organization_id=organization_id,
            project_ids=project_ids,
            filters=filters,
            team_member_ids=team_member_ids,
        )
    )
    start_dt = filters.start_dt
    end_dt = filters.end_dt

    resolved_rows = []
    for row in rows:
        if row.resolved_at is None:
            continue
        res_utc = _ensure_utc(row.resolved_at)
        if not (start_dt <= res_utc <= end_dt):
            continue
        _sk, _sn, category, _col, _pos = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        if category == "DONE":
            resolved_rows.append((row, res_utc))

    resolved_rows.sort(key=lambda pair: pair[1], reverse=True)
    issue_ids = [r.id for r, _ in resolved_rows]

    first_in_progress_by_issue: dict[uuid.UUID, datetime] = {}
    if issue_ids:
        hist_rows = (
            await db.execute(
                select(
                    IssueHistory.issue_id,
                    IssueHistory.new_value,
                    IssueHistory.created_at,
                )
                .where(
                    IssueHistory.organization_id == organization_id,
                    IssueHistory.issue_id.in_(issue_ids),
                    IssueHistory.event_type == "STATUS_CHANGED",
                )
                .order_by(IssueHistory.created_at.asc())
            )
        ).all()
        proj_lookup = {r.id: r.project_id for r, _ in resolved_rows}
        res_lookup = {r.id: res_utc for r, res_utc in resolved_rows}
        for iid, new_val, created_at in hist_rows:
            if iid in first_in_progress_by_issue:
                continue
            pid = proj_lookup.get(iid)
            if pid is None or not new_val:
                continue
            if new_val in in_progress_keys.get(pid, set()):
                hist_utc = _ensure_utc(created_at)
                if hist_utc <= res_lookup[iid]:
                    first_in_progress_by_issue[iid] = hist_utc

    lead_values: list[float] = []
    cycle_values: list[float] = []
    skipped_in_progress = 0
    recent: list[ResolvedIssueCycleLeadRow] = []

    for row, res_utc in resolved_rows:
        created_utc = _ensure_utc(row.created_at)
        lead_hours = max(0.0, round((res_utc - created_utc).total_seconds() / 3600.0, 2))
        lead_values.append(lead_hours)

        first_ip = first_in_progress_by_issue.get(row.id)
        cycle_hours: Optional[float] = None
        if first_ip is not None:
            cycle_hours = max(0.0, round((res_utc - first_ip).total_seconds() / 3600.0, 2))
            cycle_values.append(cycle_hours)
        else:
            skipped_in_progress += 1

        if len(recent) < recent_limit:
            recent.append(
                ResolvedIssueCycleLeadRow(
                    issue_id=row.id,
                    issue_key=row.issue_key,
                    summary=row.summary,
                    issue_type=row.issue_type,
                    priority=row.priority,
                    status=row.status,
                    created_at=created_utc,
                    resolved_at=res_utc,
                    lead_time_hours=lead_hours,
                    cycle_time_hours=cycle_hours,
                )
            )

    return CycleLeadTimeReportRead(
        scope=scope,
        date_from=filters.date_from,
        date_to=filters.date_to,
        resolved_issues_count=len(resolved_rows),
        skipped_in_progress_count=skipped_in_progress,
        lead_time=build_duration_stats(lead_values),
        cycle_time=build_duration_stats(cycle_values),
        lead_histogram=build_duration_histogram(lead_values),
        cycle_histogram=build_duration_histogram(cycle_values),
        recent_issues=recent,
    )


def _generate_date_buckets(
    date_from: date, date_to: date, granularity: Literal["day", "week"]
) -> list[tuple[date, date, str]]:
    buckets: list[tuple[date, date, str]] = []
    if granularity == "day":
        cur = date_from
        while cur <= date_to:
            buckets.append((cur, cur, cur.isoformat()))
            cur += timedelta(days=1)
        return buckets

    # Week buckets anchored Monday..Sunday clipped to [date_from, date_to]
    cur = date_from - timedelta(days=date_from.weekday())
    while cur <= date_to:
        b_start = max(cur, date_from)
        b_end = min(cur + timedelta(days=6), date_to)
        buckets.append((b_start, b_end, b_start.isoformat()))
        cur += timedelta(days=7)
    return buckets


def compute_created_vs_resolved(
    *,
    rows: list[Any],
    filters: ReportFilterParams,
    scope: Literal["organization", "project"],
    by_id: dict[uuid.UUID, WorkflowStatus],
    by_proj_key: dict[tuple[uuid.UUID, str], WorkflowStatus],
) -> CreatedVsResolvedReportRead:
    assert filters.date_from is not None and filters.date_to is not None
    granularity = filters.effective_granularity
    buckets = _generate_date_buckets(filters.date_from, filters.date_to, granularity)
    created_map: dict[date, int] = defaultdict(int)
    resolved_map: dict[date, int] = defaultdict(int)

    start_dt = filters.start_dt
    end_dt = filters.end_dt

    def _bucket_key(d: date) -> date:
        if granularity == "day":
            return d
        return max(d - timedelta(days=d.weekday()), filters.date_from)  # type: ignore[arg-type]

    for row in rows:
        created_utc = _ensure_utc(row.created_at)
        if start_dt <= created_utc <= end_dt:
            created_map[_bucket_key(created_utc.date())] += 1

        if row.resolved_at is not None:
            res_utc = _ensure_utc(row.resolved_at)
            if start_dt <= res_utc <= end_dt:
                _sk, _sn, category, _col, _pos = resolve_status_meta(
                    project_id=row.project_id,
                    status_id=row.status_id,
                    status_key=row.status,
                    by_id=by_id,
                    by_proj_key=by_proj_key,
                )
                if category == "DONE":
                    resolved_map[_bucket_key(res_utc.date())] += 1

    series: list[CreatedVsResolvedPoint] = []
    cumulative = 0
    total_created = 0
    total_resolved = 0
    for b_start, b_end, label in buckets:
        c_cnt = created_map.get(b_start, 0)
        r_cnt = resolved_map.get(b_start, 0)
        net = c_cnt - r_cnt
        cumulative += net
        total_created += c_cnt
        total_resolved += r_cnt
        series.append(
            CreatedVsResolvedPoint(
                bucket_start=b_start,
                bucket_end=b_end,
                label=label,
                created_count=c_cnt,
                resolved_count=r_cnt,
                net_change=net,
                cumulative_net=cumulative,
            )
        )

    return CreatedVsResolvedReportRead(
        scope=scope,
        granularity=granularity,
        date_from=filters.date_from,
        date_to=filters.date_to,
        total_created=total_created,
        total_resolved=total_resolved,
        net_change=total_created - total_resolved,
        series=series,
    )


def compute_status_distribution(
    *,
    rows: list[Any],
    filters: ReportFilterParams,
    scope: Literal["organization", "project"],
    by_id: dict[uuid.UUID, WorkflowStatus],
    by_proj_key: dict[tuple[uuid.UUID, str], WorkflowStatus],
    created_in_range_only: bool = False,
) -> StatusDistributionReportRead:
    assert filters.date_from is not None and filters.date_to is not None
    start_dt = filters.start_dt
    end_dt = filters.end_dt

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    by_cat: dict[str, int] = {"TO_DO": 0, "IN_PROGRESS": 0, "DONE": 0}
    total_issues = 0
    total_pts = 0.0

    for row in rows:
        if created_in_range_only:
            c_utc = _ensure_utc(row.created_at)
            if not (start_dt <= c_utc <= end_dt):
                continue
        s_key, s_name, category, color, pos = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        pts = float(row.story_points or 0.0)
        total_issues += 1
        total_pts += pts
        by_cat[category] = by_cat.get(category, 0) + 1

        group_key = (s_key, category)
        entry = grouped.get(group_key)
        if entry is None:
            grouped[group_key] = {
                "status_key": s_key,
                "status_name": s_name,
                "category": category,
                "color": color,
                "position": pos,
                "count": 1,
                "story_points": pts,
            }
        else:
            entry["count"] += 1
            entry["story_points"] += pts

    cat_rank = {"TO_DO": 0, "IN_PROGRESS": 1, "DONE": 2}
    ordered_entries = sorted(
        grouped.values(),
        key=lambda e: (cat_rank.get(e["category"], 9), e["position"], e["status_key"]),
    )
    items = [
        StatusDistributionItem(
            status_key=e["status_key"],
            status_name=e["status_name"],
            category=e["category"],
            color=e["color"],
            count=e["count"],
            story_points=round(e["story_points"], 2),
            percent=round((e["count"] / total_issues) * 100.0, 2) if total_issues > 0 else 0.0,
        )
        for e in ordered_entries
    ]
    return StatusDistributionReportRead(
        scope=scope,
        total_issues=total_issues,
        total_story_points=round(total_pts, 2),
        items=items,
        by_category=by_cat,
        date_from=filters.date_from,
        date_to=filters.date_to,
    )


def compute_priority_distribution(
    *,
    rows: list[Any],
    filters: ReportFilterParams,
    scope: Literal["organization", "project"],
    by_id: dict[uuid.UUID, WorkflowStatus],
    by_proj_key: dict[tuple[uuid.UUID, str], WorkflowStatus],
    created_in_range_only: bool = False,
) -> PriorityDistributionReportRead:
    assert filters.date_from is not None and filters.date_to is not None
    start_dt = filters.start_dt
    end_dt = filters.end_dt

    buckets: dict[str, dict[str, Any]] = {
        p: {"total": 0, "open": 0, "done": 0, "points": 0.0} for p in PRIORITY_ORDER
    }
    total_issues = 0
    for row in rows:
        if created_in_range_only:
            c_utc = _ensure_utc(row.created_at)
            if not (start_dt <= c_utc <= end_dt):
                continue
        _sk, _sn, category, _col, _pos = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        prio = row.priority if row.priority in buckets else "MEDIUM"
        pts = float(row.story_points or 0.0)
        total_issues += 1
        buckets[prio]["total"] += 1
        buckets[prio]["points"] += pts
        if category == "DONE":
            buckets[prio]["done"] += 1
        else:
            buckets[prio]["open"] += 1

    items = [
        PriorityDistributionItem(
            priority=p,
            total_count=buckets[p]["total"],
            open_count=buckets[p]["open"],
            done_count=buckets[p]["done"],
            story_points=round(buckets[p]["points"], 2),
            percent=round((buckets[p]["total"] / total_issues) * 100.0, 2) if total_issues > 0 else 0.0,
        )
        for p in PRIORITY_ORDER
    ]
    return PriorityDistributionReportRead(
        scope=scope,
        total_issues=total_issues,
        items=items,
        date_from=filters.date_from,
        date_to=filters.date_to,
    )


def _compute_summary_kpis(
    *,
    rows: list[Any],
    filters: ReportFilterParams,
    by_id: dict[uuid.UUID, WorkflowStatus],
    by_proj_key: dict[tuple[uuid.UUID, str], WorkflowStatus],
    cycle_lead: CycleLeadTimeReportRead,
    created_vs_resolved: CreatedVsResolvedReportRead,
) -> DashboardSummaryKpis:
    today_utc = datetime.now(timezone.utc).date()
    todo = 0
    in_prog = 0
    done = 0
    unassigned = 0
    overdue = 0
    total_pts = 0.0
    done_pts = 0.0

    for row in rows:
        _sk, _sn, category, _col, _pos = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        pts = float(row.story_points or 0.0)
        total_pts += pts
        if category == "DONE":
            done += 1
            done_pts += pts
        elif category == "IN_PROGRESS":
            in_prog += 1
        else:
            todo += 1

        if row.assignee_id is None and category != "DONE":
            unassigned += 1
        if row.due_date is not None and row.due_date < today_utc and category != "DONE":
            overdue += 1

    total = len(rows)
    return DashboardSummaryKpis(
        total_issues=total,
        todo_issues=todo,
        in_progress_issues=in_prog,
        done_issues=done,
        completion_rate_percent=round((done / total) * 100.0, 2) if total > 0 else 0.0,
        unassigned_issues=unassigned,
        overdue_issues=overdue,
        created_in_range=created_vs_resolved.total_created,
        resolved_in_range=created_vs_resolved.total_resolved,
        total_story_points=round(total_pts, 2),
        completed_story_points=round(done_pts, 2),
        avg_cycle_time_hours=cycle_lead.cycle_time.avg_hours,
        median_cycle_time_hours=cycle_lead.cycle_time.median_hours,
        avg_lead_time_hours=cycle_lead.lead_time.avg_hours,
        median_lead_time_hours=cycle_lead.lead_time.median_hours,
    )


async def build_org_dashboard(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    filters: ReportFilterParams,
    *,
    team_member_ids: Optional[set[uuid.UUID]] = None,
) -> OrgAnalyticsDashboardRead:
    assert filters.date_from is not None and filters.date_to is not None
    org_id = org_ctx.organization.id
    resolved_team_ids = (
        team_member_ids
        if team_member_ids is not None or filters.team_id is None
        else await resolve_authorized_team_member_ids(db, org_ctx, filters.team_id)
    )
    projects = await get_accessible_projects(
        db,
        org_ctx,
        filter_project_id=filters.project_id,
        include_archived=filters.include_archived,
    )
    project_ids = [p.id for p in projects]
    status_maps = await load_workflow_status_maps(db, org_id, project_ids)
    by_id, by_proj_key, _ip, _dn = status_maps
    rows = await fetch_filtered_issue_rows(
        db,
        organization_id=org_id,
        project_ids=project_ids,
        filters=filters,
        team_member_ids=resolved_team_ids,
    )
    cycle_lead = await compute_cycle_lead_time(
        db,
        organization_id=org_id,
        project_ids=project_ids,
        filters=filters,
        scope="organization",
        recent_limit=0,
        prefetched_rows=rows,
        status_maps=status_maps,
    )
    cvr = compute_created_vs_resolved(
        rows=rows, filters=filters, scope="organization", by_id=by_id, by_proj_key=by_proj_key
    )
    status_dist = compute_status_distribution(
        rows=rows, filters=filters, scope="organization", by_id=by_id, by_proj_key=by_proj_key
    )
    prio_dist = compute_priority_distribution(
        rows=rows, filters=filters, scope="organization", by_id=by_id, by_proj_key=by_proj_key
    )
    kpis = _compute_summary_kpis(
        rows=rows,
        filters=filters,
        by_id=by_id,
        by_proj_key=by_proj_key,
        cycle_lead=cycle_lead,
        created_vs_resolved=cvr,
    )

    # Accessible active sprints count (respecting PRIVATE boards for non-admins)
    active_sprints_count = 0
    if project_ids:
        role = org_ctx.membership.role if org_ctx.membership else None
        is_privileged = org_ctx.user.is_superadmin or role in {"ORG_OWNER", "ORG_ADMIN"}
        sprint_rows = (
            await db.execute(
                select(Sprint.id, Board.id, Board.visibility)
                .join(Board, Board.id == Sprint.board_id)
                .where(
                    Sprint.organization_id == org_id,
                    Sprint.project_id.in_(project_ids),
                    Sprint.status == "ACTIVE",
                )
            )
        ).all()
        if is_privileged:
            active_sprints_count = len(sprint_rows)
        else:
            board_member_ids = set(
                (
                    await db.execute(
                        select(BoardMembership.board_id).where(
                            BoardMembership.organization_id == org_id,
                            BoardMembership.user_id == org_ctx.user.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            active_sprints_count = sum(
                1 for _sid, bid, vis in sprint_rows if vis == "PROJECT" or bid in board_member_ids
            )

    # Project breakdown
    today_utc = datetime.now(timezone.utc).date()
    per_proj: dict[uuid.UUID, dict[str, int]] = {
        p.id: {"total": 0, "open": 0, "done": 0, "overdue": 0} for p in projects
    }
    for row in rows:
        _sk, _sn, category, _col, _pos = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        stat = per_proj[row.project_id]
        stat["total"] += 1
        if category == "DONE":
            stat["done"] += 1
        else:
            stat["open"] += 1
            if row.due_date is not None and row.due_date < today_utc:
                stat["overdue"] += 1

    breakdown = sorted(
        [
            ProjectBreakdownItem(
                project_id=p.id,
                project_key=p.key,
                project_name=p.name,
                visibility=p.visibility,
                total_issues=per_proj[p.id]["total"],
                open_issues=per_proj[p.id]["open"],
                done_issues=per_proj[p.id]["done"],
                overdue_issues=per_proj[p.id]["overdue"],
                completion_rate_percent=round(
                    (per_proj[p.id]["done"] / per_proj[p.id]["total"]) * 100.0, 2
                )
                if per_proj[p.id]["total"] > 0
                else 0.0,
            )
            for p in projects
        ],
        key=lambda item: (-item.open_issues, item.project_key),
    )

    return OrgAnalyticsDashboardRead(
        organization_id=org_id,
        date_from=filters.date_from,
        date_to=filters.date_to,
        total_projects=len(projects),
        active_sprints_count=active_sprints_count,
        kpis=kpis,
        status_distribution=status_dist.items,
        priority_distribution=prio_dist.items,
        created_vs_resolved=cvr.series,
        project_breakdown=breakdown,
    )


async def build_project_dashboard(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    project: Project,
    filters: ReportFilterParams,
    *,
    effective_project_role: str,
    team_member_ids: Optional[set[uuid.UUID]] = None,
) -> ProjectAnalyticsDashboardRead:
    assert filters.date_from is not None and filters.date_to is not None
    org_id = org_ctx.organization.id
    resolved_team_ids = (
        team_member_ids
        if team_member_ids is not None or filters.team_id is None
        else await resolve_authorized_team_member_ids(db, org_ctx, filters.team_id)
    )
    project_ids = [project.id]
    status_maps = await load_workflow_status_maps(db, org_id, project_ids)
    by_id, by_proj_key, _ip, _dn = status_maps
    rows = await fetch_filtered_issue_rows(
        db,
        organization_id=org_id,
        project_ids=project_ids,
        filters=filters,
        team_member_ids=resolved_team_ids,
    )
    cycle_lead = await compute_cycle_lead_time(
        db,
        organization_id=org_id,
        project_ids=project_ids,
        filters=filters,
        scope="project",
        recent_limit=0,
        prefetched_rows=rows,
        status_maps=status_maps,
    )
    cvr = compute_created_vs_resolved(
        rows=rows, filters=filters, scope="project", by_id=by_id, by_proj_key=by_proj_key
    )
    status_dist = compute_status_distribution(
        rows=rows, filters=filters, scope="project", by_id=by_id, by_proj_key=by_proj_key
    )
    prio_dist = compute_priority_distribution(
        rows=rows, filters=filters, scope="project", by_id=by_id, by_proj_key=by_proj_key
    )
    kpis = _compute_summary_kpis(
        rows=rows,
        filters=filters,
        by_id=by_id,
        by_proj_key=by_proj_key,
        cycle_lead=cycle_lead,
        created_vs_resolved=cvr,
    )

    # Active sprints in this project (filter private boards safely)
    sprint_rows = (
        await db.execute(
            select(Sprint, Board.name, Board.visibility)
            .join(Board, Board.id == Sprint.board_id)
            .where(
                Sprint.organization_id == org_id,
                Sprint.project_id == project.id,
                Sprint.status == "ACTIVE",
            )
            .order_by(Sprint.started_at.asc())
        )
    ).all()

    is_proj_admin = (
        org_ctx.user.is_superadmin
        or effective_project_role == "PROJECT_ADMIN"
        or (org_ctx.membership is not None and org_ctx.membership.role in {"ORG_OWNER", "ORG_ADMIN"})
    )
    board_member_ids: set[uuid.UUID] = set()
    if sprint_rows and not is_proj_admin:
        board_member_ids = set(
            (
                await db.execute(
                    select(BoardMembership.board_id).where(
                        BoardMembership.organization_id == org_id,
                        BoardMembership.user_id == org_ctx.user.id,
                    )
                )
            )
            .scalars()
            .all()
        )

    active_sprints: list[ActiveSprintOverview] = []
    if sprint_rows:
        sprint_issue_rows = (
            await db.execute(
                select(
                    Issue.sprint_id,
                    Issue.status,
                    Issue.status_id,
                    Issue.story_points,
                ).where(
                    Issue.organization_id == org_id,
                    Issue.project_id == project.id,
                    Issue.deleted_at.is_(None),
                    Issue.is_archived.is_(False),
                    Issue.sprint_id.in_([sp.id for sp, _, _ in sprint_rows]),
                )
            )
        ).all()
        by_sprint: dict[uuid.UUID, list[Any]] = defaultdict(list)
        for sir in sprint_issue_rows:
            if sir.sprint_id is not None:
                by_sprint[sir.sprint_id].append(sir)

        for sp, b_name, b_vis in sprint_rows:
            if b_vis == "PRIVATE" and not is_proj_admin and sp.board_id not in board_member_ids:
                continue
            sp_issues = by_sprint.get(sp.id, [])
            sp_total = len(sp_issues)
            sp_done = 0
            sp_pts = 0.0
            sp_done_pts = 0.0
            for sir in sp_issues:
                _sk, _sn, cat, _col, _pos = resolve_status_meta(
                    project_id=project.id,
                    status_id=sir.status_id,
                    status_key=sir.status,
                    by_id=by_id,
                    by_proj_key=by_proj_key,
                )
                pts = float(sir.story_points or 0.0)
                sp_pts += pts
                if cat == "DONE":
                    sp_done += 1
                    sp_done_pts += pts
            active_sprints.append(
                ActiveSprintOverview(
                    sprint_id=sp.id,
                    sprint_name=sp.name,
                    board_id=sp.board_id,
                    board_name=b_name,
                    total_issues=sp_total,
                    done_issues=sp_done,
                    total_story_points=round(sp_pts, 2),
                    completed_story_points=round(sp_done_pts, 2),
                    completion_percent=round((sp_done / sp_total) * 100.0, 2) if sp_total > 0 else 0.0,
                    end_date=sp.end_date,
                )
            )

    return ProjectAnalyticsDashboardRead(
        organization_id=org_id,
        project_id=project.id,
        project_key=project.key,
        project_name=project.name,
        date_from=filters.date_from,
        date_to=filters.date_to,
        kpis=kpis,
        status_distribution=status_dist.items,
        priority_distribution=prio_dist.items,
        created_vs_resolved=cvr.series,
        active_sprints=active_sprints,
    )
