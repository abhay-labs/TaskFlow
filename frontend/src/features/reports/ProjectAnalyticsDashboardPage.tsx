import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, BarChart3 } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import {
  PriorityDistributionCard,
  StatusDistributionCard,
} from "@/features/reports/components/DistributionCharts";
import { ReportFilterBar } from "@/features/reports/components/ReportFilterBar";
import { SummaryKpiGrid } from "@/features/reports/components/SummaryKpiGrid";
import {
  CreatedVsResolvedChartCard,
  CycleLeadTimePanel,
} from "@/features/reports/components/TrendCharts";
import { AssigneeWorkloadCard } from "@/features/reports/components/WorkloadViews";
import { SprintAnalyticsView } from "@/features/reports/SprintAnalyticsView";
import { stage3Api } from "@/services/stage3-api";
import { stage7ReportsApi } from "@/services/stage7-api";
import type { CsvReportType, ReportFilterParams } from "@/types/stage7";

type ProjectReportTab = "overview" | "sprints" | "cycle" | "workload";

export function ProjectAnalyticsDashboardPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;

  const initialTab = (searchParams.get("tab") as ProjectReportTab) || "overview";
  const initialBoardId = searchParams.get("boardId") || undefined;
  const initialSprintId = searchParams.get("sprintId") || undefined;

  const [tab, setTab] = useState<ProjectReportTab>(
    ["overview", "sprints", "cycle", "workload"].includes(initialTab) ? initialTab : "overview",
  );
  const [focusedBoardId, setFocusedBoardId] = useState<string | undefined>(initialBoardId);
  const [focusedSprintId, setFocusedSprintId] = useState<string | undefined>(initialSprintId);
  const [filters, setFilters] = useState<ReportFilterParams>({ preset: "30d" });
  const [isExporting, setIsExporting] = useState(false);
  const [exportErr, setExportErr] = useState<string | null>(null);

  const { data: project, isLoading: projLoading, isError: projError, error: projErrObj } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const canViewReports = project ? project.my_permissions.includes("project:view_reports") : false;
  const canExport = project ? project.my_permissions.includes("project:export_reports") : false;

  const { data: dashboard, isLoading: dashLoading, isError: dashErr, error: dashErrObj } = useQuery({
    queryKey: ["project-analytics-dashboard", orgId, projectId, filters],
    queryFn: () => stage7ReportsApi.getProjectDashboard(orgId!, projectId, filters),
    enabled: Boolean(orgId && projectId && canViewReports),
  });

  const { data: cycleLead, isLoading: cycleLoading } = useQuery({
    queryKey: ["project-analytics-cycle", orgId, projectId, filters],
    queryFn: () => stage7ReportsApi.getProjectCycleLeadTime(orgId!, projectId, filters),
    enabled: Boolean(orgId && projectId && canViewReports && tab === "cycle"),
  });

  const { data: assigneeWorkload, isLoading: wlLoading } = useQuery({
    queryKey: ["project-analytics-workload", orgId, projectId, filters],
    queryFn: () => stage7ReportsApi.getProjectAssigneeWorkload(orgId!, projectId, filters),
    enabled: Boolean(orgId && projectId && canViewReports && tab === "workload"),
  });

  const handleExport = async (
    reportType: CsvReportType,
    extra?: { boardId?: string; sprintId?: string },
  ) => {
    if (!orgId || !projectId || !canExport) return;
    setIsExporting(true);
    setExportErr(null);
    try {
      await stage7ReportsApi.downloadCsv({
        orgId,
        projectId,
        reportType,
        filters,
        boardId: extra?.boardId,
        sprintId: extra?.sprintId,
      });
    } catch (err) {
      setExportErr(err instanceof Error ? err.message : "CSV export failed");
    } finally {
      setIsExporting(false);
    }
  };

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  if (projLoading) return <p className="text-sm text-muted-foreground">Loading project analytics...</p>;
  if (projError || !project) {
    return (
      <Card>
        <CardContent className="py-8 text-sm text-destructive">
          {projErrObj instanceof Error ? projErrObj.message : "Project unavailable."}
        </CardContent>
      </Card>
    );
  }
  if (!canViewReports) {
    return (
      <Card className="border-destructive/30">
        <CardHeader>
          <CardTitle className="text-destructive">Access Restricted</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          You do not have permission to view reports for {project.key}.
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link
            to={`/projects/${project.id}?org=${encodeURIComponent(orgId)}`}
            className="mb-1 inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to {project.key}
          </Link>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <BarChart3 className="h-6 w-6 text-primary" />
            {project.key} · Project Analytics
          </h1>
        </div>

        <div className="flex flex-wrap gap-1.5 rounded-xl border border-border bg-card p-1">
          {[
            { id: "overview" as const, label: "Overview" },
            { id: "sprints" as const, label: "Sprint Analytics" },
            { id: "cycle" as const, label: "Cycle & Lead Time" },
            { id: "workload" as const, label: "Assignee Workload" },
          ].map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                tab === item.id
                  ? "bg-primary text-primary-foreground shadow-xs"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {tab !== "sprints" && (
        <ReportFilterBar
          filters={filters}
          onChange={setFilters}
          canExport={canExport}
          isExporting={isExporting}
          exportOptions={[
            { type: "summary", label: "Summary KPIs CSV" },
            { type: "status_distribution", label: "Status Distribution CSV" },
            { type: "priority_distribution", label: "Priority Distribution CSV" },
            { type: "created_vs_resolved", label: "Created vs Resolved CSV" },
            { type: "cycle_lead_time", label: "Cycle & Lead Time CSV" },
            { type: "assignee_workload", label: "Assignee Workload CSV" },
          ]}
          onExport={(rt) => handleExport(rt)}
        />
      )}

      {exportErr && (
        <Card className="border-destructive/30 bg-destructive/10">
          <CardContent className="py-3 text-xs text-destructive">{exportErr}</CardContent>
        </Card>
      )}

      {dashErr && (
        <Card className="border-destructive/30 bg-destructive/10">
          <CardContent className="py-4 text-sm text-destructive">
            {dashErrObj instanceof Error ? dashErrObj.message : "Failed to load project dashboard."}
          </CardContent>
        </Card>
      )}

      {tab === "overview" && (
        dashLoading ? (
          <Card>
            <CardContent className="py-12 text-center text-sm text-muted-foreground">
              Loading project analytics...
            </CardContent>
          </Card>
        ) : (
          dashboard && (
            <div className="space-y-5">
              <SummaryKpiGrid kpis={dashboard.kpis} />

              {dashboard.active_sprints.length > 0 && (
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-base">Active Sprints</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-3 md:grid-cols-2">
                    {dashboard.active_sprints.map((sp) => (
                      <div
                        key={sp.sprint_id}
                        className="flex items-center justify-between gap-3 rounded-md border p-3 text-xs"
                      >
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-foreground">{sp.sprint_name}</span>
                            <Badge variant="outline">{sp.board_name}</Badge>
                          </div>
                          <p className="mt-1 text-muted-foreground">
                            {sp.done_issues}/{sp.total_issues} issues ({sp.completion_percent}%) ·{" "}
                            {sp.completed_story_points}/{sp.total_story_points} pts
                          </p>
                        </div>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setFocusedBoardId(sp.board_id);
                            setFocusedSprintId(sp.sprint_id);
                            setTab("sprints");
                          }}
                        >
                          Burndown & Velocity
                        </Button>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              )}

              <CreatedVsResolvedChartCard series={dashboard.created_vs_resolved} />

              <div className="grid gap-4 lg:grid-cols-2">
                <StatusDistributionCard items={dashboard.status_distribution} />
                <PriorityDistributionCard items={dashboard.priority_distribution} />
              </div>
            </div>
          )
        )
      )}

      {tab === "sprints" && (
        <SprintAnalyticsView
          orgId={orgId}
          projectId={projectId}
          initialBoardId={focusedBoardId}
          initialSprintId={focusedSprintId}
          canExport={canExport}
          filters={filters}
          onExport={handleExport}
          isExporting={isExporting}
        />
      )}

      {tab === "cycle" && (
        cycleLoading ? (
          <Card>
            <CardContent className="py-12 text-center text-sm text-muted-foreground">
              Computing cycle & lead times...
            </CardContent>
          </Card>
        ) : (
          cycleLead && <CycleLeadTimePanel report={cycleLead} />
        )
      )}

      {tab === "workload" && (
        wlLoading ? (
          <Card>
            <CardContent className="py-12 text-center text-sm text-muted-foreground">
              Loading assignee workload...
            </CardContent>
          </Card>
        ) : (
          assigneeWorkload && <AssigneeWorkloadCard report={assigneeWorkload} />
        )
      )}
    </div>
  );
}
