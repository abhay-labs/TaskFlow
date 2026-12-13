from datetime import date
from typing import Literal, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission
from app.database.session import get_db
from app.modules.issues.schemas import IssuePriorityLiteral, IssueTypeLiteral
from app.modules.organizations.dependencies import OrganizationContext, require_org_access
from app.modules.reports.schemas import (
    AssigneeWorkloadReportRead,
    CreatedVsResolvedReportRead,
    CsvReportTypeLiteral,
    CycleLeadTimeReportRead,
    DatePresetLiteral,
    GranularityLiteral,
    OrgAnalyticsDashboardRead,
    PriorityDistributionReportRead,
    ProjectAnalyticsDashboardRead,
    ReportFilterParams,
    SprintBurndownReportRead,
    SprintProgressReportRead,
    SprintVelocityReportRead,
    StatusDistributionReportRead,
    TeamWorkloadReportRead,
)
from app.modules.reports.service import ReportsService

router = APIRouter(tags=["Reports & Analytics"])


def parse_org_report_filters(
    preset: DatePresetLiteral = Query(default="30d"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    granularity: GranularityLiteral = Query(default="auto"),
    issue_type: Optional[IssueTypeLiteral] = Query(default=None),
    priority: Optional[IssuePriorityLiteral] = Query(default=None),
    assignee_id: Optional[uuid.UUID] = Query(default=None),
    filter_project_id: Optional[uuid.UUID] = Query(default=None, alias="project_id"),
    team_id: Optional[uuid.UUID] = Query(default=None),
    include_archived: bool = Query(default=False),
) -> ReportFilterParams:
    try:
        return ReportFilterParams(
            preset=preset,
            date_from=date_from,
            date_to=date_to,
            granularity=granularity,
            issue_type=issue_type,
            priority=priority,
            assignee_id=assignee_id,
            project_id=filter_project_id,
            team_id=team_id,
            include_archived=include_archived,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc


def parse_report_filters(
    preset: DatePresetLiteral = Query(default="30d"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    granularity: GranularityLiteral = Query(default="auto"),
    issue_type: Optional[IssueTypeLiteral] = Query(default=None),
    priority: Optional[IssuePriorityLiteral] = Query(default=None),
    assignee_id: Optional[uuid.UUID] = Query(default=None),
    team_id: Optional[uuid.UUID] = Query(default=None),
    include_archived: bool = Query(default=False),
) -> ReportFilterParams:
    try:
        return ReportFilterParams(
            preset=preset,
            date_from=date_from,
            date_to=date_to,
            granularity=granularity,
            issue_type=issue_type,
            priority=priority,
            assignee_id=assignee_id,
            team_id=team_id,
            include_archived=include_archived,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc


# --- Organization-Scope Reports ---


@router.get("/organizations/{org_id}/reports/dashboard", response_model=OrgAnalyticsDashboardRead)
async def get_organization_analytics_dashboard(
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> OrgAnalyticsDashboardRead:
    return await ReportsService(db).get_org_dashboard(org_ctx, filters)


@router.get(
    "/organizations/{org_id}/reports/distributions/status",
    response_model=StatusDistributionReportRead,
)
async def get_organization_status_distribution(
    created_in_range_only: bool = Query(default=False),
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> StatusDistributionReportRead:
    return await ReportsService(db).get_status_distribution(
        org_ctx, filters, created_in_range_only=created_in_range_only
    )


@router.get(
    "/organizations/{org_id}/reports/distributions/priority",
    response_model=PriorityDistributionReportRead,
)
async def get_organization_priority_distribution(
    created_in_range_only: bool = Query(default=False),
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> PriorityDistributionReportRead:
    return await ReportsService(db).get_priority_distribution(
        org_ctx, filters, created_in_range_only=created_in_range_only
    )


@router.get(
    "/organizations/{org_id}/reports/created-vs-resolved",
    response_model=CreatedVsResolvedReportRead,
)
async def get_organization_created_vs_resolved(
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> CreatedVsResolvedReportRead:
    return await ReportsService(db).get_created_vs_resolved(org_ctx, filters)


@router.get(
    "/organizations/{org_id}/reports/cycle-lead-time",
    response_model=CycleLeadTimeReportRead,
)
async def get_organization_cycle_lead_time(
    recent_limit: int = Query(default=50, ge=0, le=200),
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> CycleLeadTimeReportRead:
    return await ReportsService(db).get_cycle_lead_time(
        org_ctx, filters, recent_limit=recent_limit
    )


@router.get("/organizations/{org_id}/reports/export")
async def export_organization_report_csv(
    request: Request,
    report_type: CsvReportTypeLiteral = Query(default="summary"),
    export_format: Literal["csv"] = Query(default="csv", alias="format"),
    board_id: Optional[uuid.UUID] = Query(default=None),
    sprint_id: Optional[uuid.UUID] = Query(default=None),
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.EXPORT_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    _ = export_format
    return await ReportsService(db).export_csv(
        org_ctx,
        report_type,
        filters,
        board_id=board_id,
        sprint_id=sprint_id,
        request=request,
    )


@router.get(
    "/organizations/{org_id}/reports/workload/teams",
    response_model=TeamWorkloadReportRead,
)
async def get_organization_team_workload(
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> TeamWorkloadReportRead:
    return await ReportsService(db).get_team_workload(org_ctx, filters)


@router.get(
    "/organizations/{org_id}/reports/workload/assignees",
    response_model=AssigneeWorkloadReportRead,
)
async def get_organization_assignee_workload(
    filters: ReportFilterParams = Depends(parse_org_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access(OrgPermission.VIEW_ORG_REPORTS)),
    db: AsyncSession = Depends(get_db),
) -> AssigneeWorkloadReportRead:
    return await ReportsService(db).get_assignee_workload(org_ctx, filters)


# --- Project-Scope Reports ---


@router.get(
    "/organizations/{org_id}/projects/{project_id}/reports/dashboard",
    response_model=ProjectAnalyticsDashboardRead,
)
async def get_project_analytics_dashboard(
    project_id: uuid.UUID,
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> ProjectAnalyticsDashboardRead:
    return await ReportsService(db).get_project_dashboard(org_ctx, project_id, filters)


@router.get(
    "/organizations/{org_id}/projects/{project_id}/reports/distributions/status",
    response_model=StatusDistributionReportRead,
)
async def get_project_status_distribution(
    project_id: uuid.UUID,
    created_in_range_only: bool = Query(default=False),
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> StatusDistributionReportRead:
    return await ReportsService(db).get_status_distribution(
        org_ctx,
        filters,
        project_id=project_id,
        created_in_range_only=created_in_range_only,
    )


@router.get(
    "/organizations/{org_id}/projects/{project_id}/reports/distributions/priority",
    response_model=PriorityDistributionReportRead,
)
async def get_project_priority_distribution(
    project_id: uuid.UUID,
    created_in_range_only: bool = Query(default=False),
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> PriorityDistributionReportRead:
    return await ReportsService(db).get_priority_distribution(
        org_ctx,
        filters,
        project_id=project_id,
        created_in_range_only=created_in_range_only,
    )


@router.get(
    "/organizations/{org_id}/projects/{project_id}/reports/created-vs-resolved",
    response_model=CreatedVsResolvedReportRead,
)
async def get_project_created_vs_resolved(
    project_id: uuid.UUID,
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> CreatedVsResolvedReportRead:
    return await ReportsService(db).get_created_vs_resolved(
        org_ctx, filters, project_id=project_id
    )


@router.get(
    "/organizations/{org_id}/projects/{project_id}/reports/cycle-lead-time",
    response_model=CycleLeadTimeReportRead,
)
async def get_project_cycle_lead_time(
    project_id: uuid.UUID,
    recent_limit: int = Query(default=50, ge=0, le=200),
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> CycleLeadTimeReportRead:
    return await ReportsService(db).get_cycle_lead_time(
        org_ctx, filters, project_id=project_id, recent_limit=recent_limit
    )


@router.get("/organizations/{org_id}/projects/{project_id}/reports/export")
async def export_project_report_csv(
    project_id: uuid.UUID,
    request: Request,
    report_type: CsvReportTypeLiteral = Query(default="summary"),
    export_format: Literal["csv"] = Query(default="csv", alias="format"),
    board_id: Optional[uuid.UUID] = Query(default=None),
    sprint_id: Optional[uuid.UUID] = Query(default=None),
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    _ = export_format
    return await ReportsService(db).export_csv(
        org_ctx,
        report_type,
        filters,
        project_id=project_id,
        board_id=board_id,
        sprint_id=sprint_id,
        request=request,
    )


@router.get(
    "/organizations/{org_id}/projects/{project_id}/reports/workload/assignees",
    response_model=AssigneeWorkloadReportRead,
)
async def get_project_assignee_workload(
    project_id: uuid.UUID,
    filters: ReportFilterParams = Depends(parse_report_filters),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AssigneeWorkloadReportRead:
    return await ReportsService(db).get_assignee_workload(
        org_ctx, filters, project_id=project_id
    )


# --- Board & Sprint Reports ---


@router.get(
    "/organizations/{org_id}/boards/{board_id}/reports/velocity",
    response_model=SprintVelocityReportRead,
)
async def get_board_sprint_velocity(
    board_id: uuid.UUID,
    limit: int = Query(default=10, ge=1, le=30),
    include_active: bool = Query(default=True),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintVelocityReportRead:
    return await ReportsService(db).get_sprint_velocity(
        org_ctx, board_id, limit=limit, include_active=include_active
    )


@router.get(
    "/organizations/{org_id}/sprints/{sprint_id}/reports/burndown",
    response_model=SprintBurndownReportRead,
)
async def get_sprint_burndown_report(
    sprint_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintBurndownReportRead:
    return await ReportsService(db).get_sprint_burndown(org_ctx, sprint_id)


@router.get(
    "/organizations/{org_id}/sprints/{sprint_id}/reports/progress",
    response_model=SprintProgressReportRead,
)
async def get_sprint_progress_report(
    sprint_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> SprintProgressReportRead:
    return await ReportsService(db).get_sprint_progress(org_ctx, sprint_id)
