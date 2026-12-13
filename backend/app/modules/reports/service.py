from typing import Literal, Optional
import uuid
from fastapi import Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import AppError, ForbiddenError
from app.core.permissions import OrgPermission, ProjectPermission
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.projects.dependencies import load_project_context
from app.modules.reports.cache import (
    REPORT_CACHE_TTL_SECONDS,
    SPRINT_REPORT_CACHE_TTL_SECONDS,
    ReportsCache,
)
from app.modules.reports.csv_export import build_csv_download_response
from app.modules.reports.queries import (
    build_org_dashboard,
    build_project_dashboard,
    compute_created_vs_resolved,
    compute_cycle_lead_time,
    compute_priority_distribution,
    compute_status_distribution,
    fetch_filtered_issue_rows,
    get_accessible_projects,
    load_workflow_status_maps,
    resolve_authorized_team_member_ids,
)
from app.modules.reports.sprint_workload_queries import (
    _load_board_checked,
    _load_sprint_and_board_checked,
    compute_assignee_workload,
    compute_sprint_burndown,
    compute_sprint_progress,
    compute_sprint_velocity,
    compute_team_workload,
)
from app.modules.reports.schemas import (
    AssigneeWorkloadReportRead,
    CreatedVsResolvedReportRead,
    CsvReportTypeLiteral,
    CycleLeadTimeReportRead,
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


class ReportsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _org_fingerprint(org_ctx: OrganizationContext) -> str:
        role = org_ctx.membership.role if org_ctx.membership else None
        return ReportsCache.build_access_fingerprint(
            user_id=org_ctx.user.id,
            org_role=role,
            is_superadmin=org_ctx.user.is_superadmin,
        )

    @staticmethod
    def _proj_fingerprint(org_ctx: OrganizationContext, effective_role: str) -> str:
        role = org_ctx.membership.role if org_ctx.membership else None
        return ReportsCache.build_access_fingerprint(
            user_id=org_ctx.user.id,
            org_role=role,
            is_superadmin=org_ctx.user.is_superadmin,
            project_role=effective_role,
        )

    async def get_org_dashboard(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
        *,
        bypass_cache: bool = False,
    ) -> OrgAnalyticsDashboardRead:
        team_member_ids = await resolve_authorized_team_member_ids(
            self.db, org_ctx, filters.team_id
        )
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(organization_id=org_ctx.organization.id)
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id="org",
                report_name="dashboard",
                access_fingerprint=self._org_fingerprint(org_ctx),
                params_dict=filters.cache_key_dict(),
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return OrgAnalyticsDashboardRead.model_validate_json(cached)
        result = await build_org_dashboard(
            self.db, org_ctx, filters, team_member_ids=team_member_ids
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_project_dashboard(
        self,
        org_ctx: OrganizationContext,
        project_id: uuid.UUID,
        filters: ReportFilterParams,
        *,
        bypass_cache: bool = False,
    ) -> ProjectAnalyticsDashboardRead:
        pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.VIEW_REPORTS)
        team_member_ids = await resolve_authorized_team_member_ids(
            self.db, org_ctx, filters.team_id
        )
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=pctx.project.id,
                include_org_data=bool(filters.team_id),
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=f"project:{pctx.project.id}",
                report_name="dashboard",
                access_fingerprint=self._proj_fingerprint(org_ctx, pctx.effective_role),
                params_dict=filters.cache_key_dict(),
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return ProjectAnalyticsDashboardRead.model_validate_json(cached)
        result = await build_project_dashboard(
            self.db,
            org_ctx,
            pctx.project,
            filters,
            effective_project_role=pctx.effective_role,
            team_member_ids=team_member_ids,
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_status_distribution(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
        *,
        project_id: Optional[uuid.UUID] = None,
        created_in_range_only: bool = False,
        bypass_cache: bool = False,
    ) -> StatusDistributionReportRead:
        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.VIEW_REPORTS)
            project_ids = [pctx.project.id]
            scope: Literal["organization", "project"] = "project"
            scope_id = f"project:{pctx.project.id}"
            fp = self._proj_fingerprint(org_ctx, pctx.effective_role)
        else:
            projects = await get_accessible_projects(
                self.db,
                org_ctx,
                filter_project_id=filters.project_id,
                include_archived=filters.include_archived,
            )
            project_ids = [p.id for p in projects]
            scope = "organization"
            scope_id = "org"
            fp = self._org_fingerprint(org_ctx)

        team_member_ids = await resolve_authorized_team_member_ids(
            self.db, org_ctx, filters.team_id
        )
        params = {**filters.cache_key_dict(), "created_only": "1" if created_in_range_only else "0"}
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=project_id,
                include_org_data=bool(filters.team_id),
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=scope_id,
                report_name="status_distribution",
                access_fingerprint=fp,
                params_dict=params,
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return StatusDistributionReportRead.model_validate_json(cached)

        by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(
            self.db, org_ctx.organization.id, project_ids
        )
        rows = await fetch_filtered_issue_rows(
            self.db,
            organization_id=org_ctx.organization.id,
            project_ids=project_ids,
            filters=filters,
            team_member_ids=team_member_ids,
        )
        result = compute_status_distribution(
            rows=rows,
            filters=filters,
            scope=scope,
            by_id=by_id,
            by_proj_key=by_proj_key,
            created_in_range_only=created_in_range_only,
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_priority_distribution(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
        *,
        project_id: Optional[uuid.UUID] = None,
        created_in_range_only: bool = False,
        bypass_cache: bool = False,
    ) -> PriorityDistributionReportRead:
        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.VIEW_REPORTS)
            project_ids = [pctx.project.id]
            scope: Literal["organization", "project"] = "project"
            scope_id = f"project:{pctx.project.id}"
            fp = self._proj_fingerprint(org_ctx, pctx.effective_role)
        else:
            projects = await get_accessible_projects(
                self.db,
                org_ctx,
                filter_project_id=filters.project_id,
                include_archived=filters.include_archived,
            )
            project_ids = [p.id for p in projects]
            scope = "organization"
            scope_id = "org"
            fp = self._org_fingerprint(org_ctx)

        team_member_ids = await resolve_authorized_team_member_ids(
            self.db, org_ctx, filters.team_id
        )
        params = {**filters.cache_key_dict(), "created_only": "1" if created_in_range_only else "0"}
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=project_id,
                include_org_data=bool(filters.team_id),
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=scope_id,
                report_name="priority_distribution",
                access_fingerprint=fp,
                params_dict=params,
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return PriorityDistributionReportRead.model_validate_json(cached)

        by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(
            self.db, org_ctx.organization.id, project_ids
        )
        rows = await fetch_filtered_issue_rows(
            self.db,
            organization_id=org_ctx.organization.id,
            project_ids=project_ids,
            filters=filters,
            team_member_ids=team_member_ids,
        )
        result = compute_priority_distribution(
            rows=rows,
            filters=filters,
            scope=scope,
            by_id=by_id,
            by_proj_key=by_proj_key,
            created_in_range_only=created_in_range_only,
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_created_vs_resolved(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
        *,
        project_id: Optional[uuid.UUID] = None,
        bypass_cache: bool = False,
    ) -> CreatedVsResolvedReportRead:
        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.VIEW_REPORTS)
            project_ids = [pctx.project.id]
            scope: Literal["organization", "project"] = "project"
            scope_id = f"project:{pctx.project.id}"
            fp = self._proj_fingerprint(org_ctx, pctx.effective_role)
        else:
            projects = await get_accessible_projects(
                self.db,
                org_ctx,
                filter_project_id=filters.project_id,
                include_archived=filters.include_archived,
            )
            project_ids = [p.id for p in projects]
            scope = "organization"
            scope_id = "org"
            fp = self._org_fingerprint(org_ctx)

        team_member_ids = await resolve_authorized_team_member_ids(
            self.db, org_ctx, filters.team_id
        )
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=project_id,
                include_org_data=bool(filters.team_id),
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=scope_id,
                report_name="created_vs_resolved",
                access_fingerprint=fp,
                params_dict=filters.cache_key_dict(),
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return CreatedVsResolvedReportRead.model_validate_json(cached)

        by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(
            self.db, org_ctx.organization.id, project_ids
        )
        rows = await fetch_filtered_issue_rows(
            self.db,
            organization_id=org_ctx.organization.id,
            project_ids=project_ids,
            filters=filters,
            team_member_ids=team_member_ids,
        )
        result = compute_created_vs_resolved(
            rows=rows,
            filters=filters,
            scope=scope,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_cycle_lead_time(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
        *,
        project_id: Optional[uuid.UUID] = None,
        recent_limit: int = 50,
        bypass_cache: bool = False,
    ) -> CycleLeadTimeReportRead:
        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.VIEW_REPORTS)
            project_ids = [pctx.project.id]
            scope: Literal["organization", "project"] = "project"
            scope_id = f"project:{pctx.project.id}"
            fp = self._proj_fingerprint(org_ctx, pctx.effective_role)
        else:
            projects = await get_accessible_projects(
                self.db,
                org_ctx,
                filter_project_id=filters.project_id,
                include_archived=filters.include_archived,
            )
            project_ids = [p.id for p in projects]
            scope = "organization"
            scope_id = "org"
            fp = self._org_fingerprint(org_ctx)

        team_member_ids = await resolve_authorized_team_member_ids(
            self.db, org_ctx, filters.team_id
        )
        params = {**filters.cache_key_dict(), "limit": str(recent_limit)}
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=project_id,
                include_org_data=bool(filters.team_id),
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=scope_id,
                report_name="cycle_lead_time",
                access_fingerprint=fp,
                params_dict=params,
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return CycleLeadTimeReportRead.model_validate_json(cached)

        result = await compute_cycle_lead_time(
            self.db,
            organization_id=org_ctx.organization.id,
            project_ids=project_ids,
            filters=filters,
            scope=scope,
            recent_limit=recent_limit,
            team_member_ids=team_member_ids,
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    # --- Phase 7B: Sprint Analytics & Workload ---

    async def get_sprint_velocity(
        self,
        org_ctx: OrganizationContext,
        board_id: uuid.UUID,
        *,
        limit: int = 10,
        include_active: bool = True,
        bypass_cache: bool = False,
    ) -> SprintVelocityReportRead:
        board, pctx = await _load_board_checked(self.db, org_ctx, board_id)
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=board.project_id,
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=f"board:{board_id}",
                report_name="sprint_velocity",
                access_fingerprint=self._proj_fingerprint(org_ctx, pctx.effective_role),
                params_dict={"limit": limit, "include_active": include_active},
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return SprintVelocityReportRead.model_validate_json(cached)
        result = await compute_sprint_velocity(
            self.db, org_ctx, board_id, limit=limit, include_active=include_active
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=SPRINT_REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_sprint_burndown(
        self,
        org_ctx: OrganizationContext,
        sprint_id: uuid.UUID,
        *,
        bypass_cache: bool = False,
    ) -> SprintBurndownReportRead:
        _sprint, board, pctx = await _load_sprint_and_board_checked(self.db, org_ctx, sprint_id)
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=board.project_id,
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=f"sprint:{sprint_id}",
                report_name="sprint_burndown",
                access_fingerprint=self._proj_fingerprint(org_ctx, pctx.effective_role),
                params_dict={"board_id": str(board.id)},
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return SprintBurndownReportRead.model_validate_json(cached)
        result = await compute_sprint_burndown(self.db, org_ctx, sprint_id)
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_sprint_progress(
        self,
        org_ctx: OrganizationContext,
        sprint_id: uuid.UUID,
        *,
        bypass_cache: bool = False,
    ) -> SprintProgressReportRead:
        _sprint, board, pctx = await _load_sprint_and_board_checked(self.db, org_ctx, sprint_id)
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=board.project_id,
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=f"sprint:{sprint_id}",
                report_name="sprint_progress",
                access_fingerprint=self._proj_fingerprint(org_ctx, pctx.effective_role),
                params_dict={"board_id": str(board.id)},
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return SprintProgressReportRead.model_validate_json(cached)
        result = await compute_sprint_progress(self.db, org_ctx, sprint_id)
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def get_team_workload(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
    ) -> TeamWorkloadReportRead:
        # Check directory permission BEFORE cache read
        result = await compute_team_workload(self.db, org_ctx, filters)
        return result

    async def get_assignee_workload(
        self,
        org_ctx: OrganizationContext,
        filters: ReportFilterParams,
        *,
        project_id: Optional[uuid.UUID] = None,
        bypass_cache: bool = False,
    ) -> AssigneeWorkloadReportRead:
        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.VIEW_REPORTS)
            fp = self._proj_fingerprint(org_ctx, pctx.effective_role)
            scope_id = f"project:{pctx.project.id}"
            hide_emails = pctx.effective_role == "GUEST"
        else:
            fp = self._org_fingerprint(org_ctx)
            scope_id = "org"
            hide_emails = org_ctx.membership is not None and org_ctx.membership.role == "GUEST"

        await resolve_authorized_team_member_ids(self.db, org_ctx, filters.team_id)
        gen = (
            None
            if bypass_cache
            else await ReportsCache.get_generation_token(
                organization_id=org_ctx.organization.id,
                project_id=project_id,
                include_org_data=bool(filters.team_id),
            )
        )
        key: Optional[str] = None
        if gen is not None:
            key = ReportsCache.build_key(
                organization_id=org_ctx.organization.id,
                scope_id=scope_id,
                report_name="assignee_workload",
                access_fingerprint=fp,
                params_dict=filters.cache_key_dict(),
                generation=gen,
            )
            cached = await ReportsCache.get_json(key)
            if cached is not None:
                return AssigneeWorkloadReportRead.model_validate_json(cached)
        result = await compute_assignee_workload(
            self.db, org_ctx, filters, project_id=project_id, hide_emails=hide_emails
        )
        if key is not None:
            await ReportsCache.set_json(
                key, result.model_dump_json(), ttl_seconds=REPORT_CACHE_TTL_SECONDS
            )
        return result

    async def export_csv(
        self,
        org_ctx: OrganizationContext,
        report_type: CsvReportTypeLiteral,
        filters: ReportFilterParams,
        *,
        project_id: Optional[uuid.UUID] = None,
        board_id: Optional[uuid.UUID] = None,
        sprint_id: Optional[uuid.UUID] = None,
        request: Optional[Request] = None,
    ) -> StreamingResponse:
        if org_ctx.membership is not None and org_ctx.membership.role == "GUEST":
            raise ForbiddenError("External guests cannot export CSV reports", code="guest_export_denied")

        if project_id is not None:
            pctx = await load_project_context(org_ctx, project_id, self.db, ProjectPermission.EXPORT_REPORTS)
            prefix = pctx.project.key.lower()
        else:
            prefix = org_ctx.organization.slug.lower()

        headers: list[str]
        rows: list[list[object]]

        if report_type == "summary":
            if project_id is not None:
                dash = await self.get_project_dashboard(
                    org_ctx, project_id, filters, bypass_cache=True
                )
                kpis = dash.kpis
            else:
                dash = await self.get_org_dashboard(org_ctx, filters, bypass_cache=True)
                kpis = dash.kpis
            headers = [
                "scope",
                "date_from",
                "date_to",
                "total_issues",
                "todo_issues",
                "in_progress_issues",
                "done_issues",
                "completion_rate_percent",
                "unassigned_issues",
                "overdue_issues",
                "created_in_range",
                "resolved_in_range",
                "total_story_points",
                "completed_story_points",
                "avg_cycle_time_hours",
                "median_cycle_time_hours",
                "avg_lead_time_hours",
                "median_lead_time_hours",
            ]
            rows = [
                [
                    prefix,
                    filters.date_from.isoformat() if filters.date_from else "",
                    filters.date_to.isoformat() if filters.date_to else "",
                    kpis.total_issues,
                    kpis.todo_issues,
                    kpis.in_progress_issues,
                    kpis.done_issues,
                    kpis.completion_rate_percent,
                    kpis.unassigned_issues,
                    kpis.overdue_issues,
                    kpis.created_in_range,
                    kpis.resolved_in_range,
                    kpis.total_story_points,
                    kpis.completed_story_points,
                    kpis.avg_cycle_time_hours,
                    kpis.median_cycle_time_hours,
                    kpis.avg_lead_time_hours,
                    kpis.median_lead_time_hours,
                ]
            ]
        elif report_type == "status_distribution":
            rep = await self.get_status_distribution(
                org_ctx, filters, project_id=project_id, bypass_cache=True
            )
            headers = ["status_key", "status_name", "category", "count", "story_points", "percent"]
            rows = [
                [i.status_key, i.status_name, i.category, i.count, i.story_points, i.percent]
                for i in rep.items
            ]
        elif report_type == "priority_distribution":
            rep = await self.get_priority_distribution(
                org_ctx, filters, project_id=project_id, bypass_cache=True
            )
            headers = ["priority", "total_count", "open_count", "done_count", "story_points", "percent"]
            rows = [
                [i.priority, i.total_count, i.open_count, i.done_count, i.story_points, i.percent]
                for i in rep.items
            ]
        elif report_type == "created_vs_resolved":
            rep = await self.get_created_vs_resolved(
                org_ctx, filters, project_id=project_id, bypass_cache=True
            )
            headers = ["bucket_start", "bucket_end", "created_count", "resolved_count", "net_change", "cumulative_net"]
            rows = [
                [
                    pt.bucket_start.isoformat(),
                    pt.bucket_end.isoformat(),
                    pt.created_count,
                    pt.resolved_count,
                    pt.net_change,
                    pt.cumulative_net,
                ]
                for pt in rep.series
            ]
        elif report_type == "cycle_lead_time":
            rep = await self.get_cycle_lead_time(
                org_ctx, filters, project_id=project_id, recent_limit=2000, bypass_cache=True
            )
            headers = [
                "issue_key",
                "summary",
                "issue_type",
                "priority",
                "status",
                "created_at",
                "resolved_at",
                "lead_time_hours",
                "cycle_time_hours",
            ]
            rows = [
                [
                    item.issue_key,
                    item.summary,
                    item.issue_type,
                    item.priority,
                    item.status,
                    item.created_at.isoformat(),
                    item.resolved_at.isoformat(),
                    item.lead_time_hours,
                    item.cycle_time_hours if item.cycle_time_hours is not None else "",
                ]
                for item in rep.recent_issues
            ]
        elif report_type == "team_workload":
            if project_id is not None:
                raise AppError(
                    "team_workload export is only available at organization scope",
                    code="unsupported_export_type",
                )
            rep = await self.get_team_workload(org_ctx, filters)
            headers = [
                "team_name",
                "department",
                "member_count",
                "open_issues",
                "in_progress_issues",
                "done_in_range_issues",
                "overdue_issues",
                "open_story_points",
                "high_priority_issues",
            ]
            rows = [
                [
                    t.team_name,
                    t.department or "",
                    t.member_count,
                    t.open_issues,
                    t.in_progress_issues,
                    t.done_in_range_issues,
                    t.overdue_issues,
                    t.open_story_points,
                    t.high_priority_issues,
                ]
                for t in rep.items
            ]
        elif report_type == "assignee_workload":
            rep = await self.get_assignee_workload(
                org_ctx, filters, project_id=project_id, bypass_cache=True
            )
            headers = [
                "full_name",
                "is_unassigned",
                "total_assigned",
                "todo_issues",
                "in_progress_issues",
                "open_issues",
                "done_in_range_issues",
                "overdue_issues",
                "open_story_points",
                "estimated_minutes",
                "remaining_minutes",
            ]
            rows = [
                [
                    a.full_name,
                    a.is_unassigned,
                    a.total_assigned,
                    a.todo_issues,
                    a.in_progress_issues,
                    a.open_issues,
                    a.done_in_range_issues,
                    a.overdue_issues,
                    a.open_story_points,
                    a.estimated_minutes,
                    a.remaining_minutes,
                ]
                for a in rep.items
            ]
        elif report_type == "sprint_velocity":
            if board_id is None:
                raise AppError("board_id is required for sprint_velocity CSV export", code="missing_board_id")
            _b, pctx_b = await _load_board_checked(self.db, org_ctx, board_id)
            if not pctx_b or pctx_b.effective_role == "GUEST":
                raise ForbiddenError("Insufficient permissions to export sprint velocity", code="insufficient_project_permission")
            rep = await self.get_sprint_velocity(org_ctx, board_id, limit=20, bypass_cache=True)
            headers = [
                "sprint_name",
                "status",
                "start_date",
                "end_date",
                "committed_issues",
                "completed_issues",
                "planned_points",
                "committed_points",
                "completed_points",
                "completion_percent",
            ]
            rows = [
                [
                    s.sprint_name,
                    s.status,
                    s.start_date.isoformat() if s.start_date else "",
                    s.end_date.isoformat() if s.end_date else "",
                    s.committed_issues,
                    s.completed_issues,
                    s.planned_points,
                    s.committed_points,
                    s.completed_points,
                    s.completion_percent,
                ]
                for s in rep.items
            ]
        elif report_type == "sprint_burndown":
            if sprint_id is None:
                raise AppError("sprint_id is required for sprint_burndown CSV export", code="missing_sprint_id")
            rep = await self.get_sprint_burndown(org_ctx, sprint_id, bypass_cache=True)
            headers = [
                "day",
                "ideal_remaining_points",
                "actual_remaining_points",
                "ideal_remaining_issues",
                "actual_remaining_issues",
                "scope_added_issues",
                "scope_removed_issues",
                "completed_on_day",
            ]
            rows = [
                [
                    pt.day.isoformat(),
                    pt.ideal_remaining_points,
                    pt.actual_remaining_points if pt.actual_remaining_points is not None else "",
                    pt.ideal_remaining_issues,
                    pt.actual_remaining_issues if pt.actual_remaining_issues is not None else "",
                    pt.scope_added_issues,
                    pt.scope_removed_issues,
                    pt.completed_on_day,
                ]
                for pt in rep.series
            ]
        else:
            raise AppError(
                f"Report type '{report_type}' is not supported for this export endpoint",
                code="unsupported_export_type",
            )

        await record_audit_event(
            self.db,
            action="REPORT_EXPORTED",
            resource_type="report",
            resource_id=str(project_id) if project_id else str(org_ctx.organization.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={"report_type": report_type, "scope": "project" if project_id else "organization"},
        )
        await self.db.commit()
        return build_csv_download_response(
            filename=f"{prefix}_{report_type}.csv",
            headers=headers,
            rows=rows,
        )
