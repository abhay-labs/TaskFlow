from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.modules.issues.schemas import IssuePriorityLiteral, IssueTypeLiteral

DatePresetLiteral = Literal["7d", "30d", "90d", "custom"]
GranularityLiteral = Literal["auto", "day", "week"]
CsvReportTypeLiteral = Literal[
    "summary",
    "status_distribution",
    "priority_distribution",
    "created_vs_resolved",
    "cycle_lead_time",
    "team_workload",
    "assignee_workload",
    "sprint_velocity",
    "sprint_burndown",
]


class ReportFilterParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: DatePresetLiteral = "30d"
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    granularity: GranularityLiteral = "auto"
    issue_type: Optional[IssueTypeLiteral] = None
    priority: Optional[IssuePriorityLiteral] = None
    assignee_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    team_id: Optional[uuid.UUID] = None
    include_archived: bool = False

    @model_validator(mode="after")
    def validate_and_normalize_dates(self) -> "ReportFilterParams":
        today_utc = datetime.now(timezone.utc).date()
        if self.preset == "custom":
            if self.date_from is None or self.date_to is None:
                raise ValueError("date_from and date_to are required when preset is 'custom'")
        else:
            days_map = {"7d": 7, "30d": 30, "90d": 90}
            span = days_map[self.preset]
            if self.date_to is None:
                self.date_to = today_utc
            if self.date_from is None:
                self.date_from = self.date_to - timedelta(days=span - 1)

        assert self.date_from is not None and self.date_to is not None
        if self.date_from > self.date_to:
            raise ValueError("date_from cannot be after date_to")
        if (self.date_to - self.date_from).days > 366:
            raise ValueError("Date range cannot exceed 366 days")
        return self

    @property
    def start_dt(self) -> datetime:
        assert self.date_from is not None
        return datetime.combine(self.date_from, time.min, tzinfo=timezone.utc)

    @property
    def end_dt(self) -> datetime:
        assert self.date_to is not None
        return datetime.combine(self.date_to, time.max, tzinfo=timezone.utc)

    @property
    def effective_granularity(self) -> Literal["day", "week"]:
        if self.granularity != "auto":
            return self.granularity
        assert self.date_from is not None and self.date_to is not None
        return "day" if (self.date_to - self.date_from).days <= 45 else "week"

    def cache_key_dict(self) -> dict[str, str]:
        return {
            "date_from": self.date_from.isoformat() if self.date_from else "",
            "date_to": self.date_to.isoformat() if self.date_to else "",
            "granularity": self.effective_granularity,
            "issue_type": self.issue_type or "",
            "priority": self.priority or "",
            "assignee_id": str(self.assignee_id) if self.assignee_id else "",
            "project_id": str(self.project_id) if self.project_id else "",
            "team_id": str(self.team_id) if self.team_id else "",
            "include_archived": "1" if self.include_archived else "0",
        }


class StatusDistributionItem(BaseModel):
    status_key: str
    status_name: str
    category: str
    color: str
    count: int
    story_points: float
    percent: float


class StatusDistributionReportRead(BaseModel):
    scope: Literal["organization", "project"]
    total_issues: int
    total_story_points: float
    items: list[StatusDistributionItem]
    by_category: dict[str, int]
    date_from: date
    date_to: date


class PriorityDistributionItem(BaseModel):
    priority: str
    total_count: int
    open_count: int
    done_count: int
    story_points: float
    percent: float


class PriorityDistributionReportRead(BaseModel):
    scope: Literal["organization", "project"]
    total_issues: int
    items: list[PriorityDistributionItem]
    date_from: date
    date_to: date


class CreatedVsResolvedPoint(BaseModel):
    bucket_start: date
    bucket_end: date
    label: str
    created_count: int
    resolved_count: int
    net_change: int
    cumulative_net: int


class CreatedVsResolvedReportRead(BaseModel):
    scope: Literal["organization", "project"]
    granularity: Literal["day", "week"]
    date_from: date
    date_to: date
    total_created: int
    total_resolved: int
    net_change: int
    series: list[CreatedVsResolvedPoint]


class DurationStatsRead(BaseModel):
    sample_size: int
    avg_hours: Optional[float] = None
    median_hours: Optional[float] = None
    p85_hours: Optional[float] = None
    p95_hours: Optional[float] = None
    min_hours: Optional[float] = None
    max_hours: Optional[float] = None


class DurationHistogramBucket(BaseModel):
    label: str
    count: int


class ResolvedIssueCycleLeadRow(BaseModel):
    issue_id: uuid.UUID
    issue_key: str
    summary: str
    issue_type: str
    priority: str
    status: str
    created_at: datetime
    resolved_at: datetime
    lead_time_hours: float
    cycle_time_hours: Optional[float] = None


class CycleLeadTimeReportRead(BaseModel):
    scope: Literal["organization", "project"]
    date_from: date
    date_to: date
    resolved_issues_count: int
    skipped_in_progress_count: int
    lead_time: DurationStatsRead
    cycle_time: DurationStatsRead
    lead_histogram: list[DurationHistogramBucket]
    cycle_histogram: list[DurationHistogramBucket]
    recent_issues: list[ResolvedIssueCycleLeadRow] = Field(default_factory=list)


class DashboardSummaryKpis(BaseModel):
    total_issues: int
    todo_issues: int
    in_progress_issues: int
    done_issues: int
    completion_rate_percent: float
    unassigned_issues: int
    overdue_issues: int
    created_in_range: int
    resolved_in_range: int
    total_story_points: float
    completed_story_points: float
    avg_cycle_time_hours: Optional[float] = None
    median_cycle_time_hours: Optional[float] = None
    avg_lead_time_hours: Optional[float] = None
    median_lead_time_hours: Optional[float] = None


class ProjectBreakdownItem(BaseModel):
    project_id: uuid.UUID
    project_key: str
    project_name: str
    visibility: str
    total_issues: int
    open_issues: int
    done_issues: int
    overdue_issues: int
    completion_rate_percent: float


class ActiveSprintOverview(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    board_id: uuid.UUID
    board_name: str
    total_issues: int
    done_issues: int
    total_story_points: float
    completed_story_points: float
    completion_percent: float
    end_date: Optional[date] = None


class OrgAnalyticsDashboardRead(BaseModel):
    organization_id: uuid.UUID
    date_from: date
    date_to: date
    total_projects: int
    active_sprints_count: int
    kpis: DashboardSummaryKpis
    status_distribution: list[StatusDistributionItem]
    priority_distribution: list[PriorityDistributionItem]
    created_vs_resolved: list[CreatedVsResolvedPoint]
    project_breakdown: list[ProjectBreakdownItem]


class ProjectAnalyticsDashboardRead(BaseModel):
    organization_id: uuid.UUID
    project_id: uuid.UUID
    project_key: str
    project_name: str
    date_from: date
    date_to: date
    kpis: DashboardSummaryKpis
    status_distribution: list[StatusDistributionItem]
    priority_distribution: list[PriorityDistributionItem]
    created_vs_resolved: list[CreatedVsResolvedPoint]
    active_sprints: list[ActiveSprintOverview]


# --- Phase 7B: Sprint Analytics & Workload Schemas ---


class SprintVelocityItem(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    status: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    committed_issues: int
    completed_issues: int
    planned_points: float
    committed_points: float
    completed_points: float
    unestimated_issues: int
    scope_added_issues: int
    scope_removed_issues: int
    completion_percent: float


class SprintVelocityReportRead(BaseModel):
    board_id: uuid.UUID
    board_name: str
    project_id: uuid.UUID
    completed_sprints_count: int
    average_velocity_points: float
    average_velocity_issues: float
    items: list[SprintVelocityItem]


class SprintBurndownPoint(BaseModel):
    day: date
    ideal_remaining_points: float
    actual_remaining_points: Optional[float] = None
    ideal_remaining_issues: float
    actual_remaining_issues: Optional[int] = None
    scope_added_issues: int = 0
    scope_removed_issues: int = 0
    completed_on_day: int = 0


class SprintBurndownReportRead(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    sprint_status: str
    board_id: uuid.UUID
    board_name: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_started: bool
    initial_points: float
    initial_issues: int
    remaining_points: float
    remaining_issues: int
    series: list[SprintBurndownPoint]


class SprintProgressReportRead(BaseModel):
    sprint_id: uuid.UUID
    sprint_name: str
    sprint_status: str
    board_id: uuid.UUID
    board_name: str
    goal: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_overdue: bool
    days_elapsed: int
    days_remaining: int
    total_issues: int
    todo_issues: int
    in_progress_issues: int
    done_issues: int
    blocked_issues: int
    total_story_points: float
    completed_story_points: float
    remaining_story_points: float
    completion_percent: float
    points_completion_percent: float
    priority_breakdown: list[PriorityDistributionItem]
    scope_added_count: int
    scope_removed_count: int


class TeamWorkloadItem(BaseModel):
    team_id: uuid.UUID
    team_name: str
    department: Optional[str] = None
    member_count: int
    open_issues: int
    in_progress_issues: int
    done_in_range_issues: int
    overdue_issues: int
    open_story_points: float
    high_priority_issues: int
    priority_counts: dict[str, int]


class TeamWorkloadReportRead(BaseModel):
    organization_id: uuid.UUID
    date_from: date
    date_to: date
    org_distinct_open_issues: int
    items: list[TeamWorkloadItem]


class AssigneeWorkloadItem(BaseModel):
    assignee_id: Optional[uuid.UUID] = None
    full_name: str
    email: Optional[str] = None
    is_unassigned: bool
    total_assigned: int
    todo_issues: int
    in_progress_issues: int
    open_issues: int
    done_in_range_issues: int
    overdue_issues: int
    open_story_points: float
    estimated_minutes: int
    remaining_minutes: int
    priority_counts: dict[str, int]


class AssigneeWorkloadReportRead(BaseModel):
    scope: Literal["organization", "project"]
    date_from: date
    date_to: date
    total_open_issues: int
    unassigned_open_issues: int
    items: list[AssigneeWorkloadItem]
