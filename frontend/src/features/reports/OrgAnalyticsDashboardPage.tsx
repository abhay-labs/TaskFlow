import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BarChart3 } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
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
import {
  AssigneeWorkloadCard,
  TeamWorkloadCard,
} from "@/features/reports/components/WorkloadViews";
import { stage3Api } from "@/services/stage3-api";
import { stage7ReportsApi } from "@/services/stage7-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { CsvReportType, ReportFilterParams } from "@/types/stage7";

type OrgTab = "overview" | "cycle" | "workload";

export function OrgAnalyticsDashboardPage() {
  const { activeOrgId, hasOrgPermission } = useAuth();
  const [tab, setTab] = useState<OrgTab>("overview");
  const [filters, setFilters] = useState<ReportFilterParams>({ preset: "30d" });
  const [isExporting, setIsExporting] = useState(false);
  const [exportErr, setExportErr] = useState<string | null>(null);

  const canExport = hasOrgPermission("org:export_reports");
  const canViewDirectory = hasOrgPermission("org:view_directory");

  const { data: projects = [] } = useQuery({
    queryKey: ["org-projects-list", activeOrgId],
    queryFn: () => stage3Api.listOrgProjects(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const { data: teams = [] } = useQuery({
    queryKey: ["org-teams-list", activeOrgId],
    queryFn: () => taskflowApi.listTeams(activeOrgId!),
    enabled: Boolean(activeOrgId && canViewDirectory),
  });

  const {
    data: dashboard,
    isLoading: dashLoading,
    isError: dashError,
    error: dashErrObj,
  } = useQuery({
    queryKey: ["org-analytics-dashboard", activeOrgId, filters],
    queryFn: () => stage7ReportsApi.getOrgDashboard(activeOrgId!, filters),
    enabled: Boolean(activeOrgId),
  });

  const { data: cycleLead, isLoading: cycleLoading } = useQuery({
    queryKey: ["org-analytics-cycle", activeOrgId, filters],
    queryFn: () => stage7ReportsApi.getOrgCycleLeadTime(activeOrgId!, filters),
    enabled: Boolean(activeOrgId && tab === "cycle"),
  });

  const { data: teamWorkload, isLoading: teamWlLoading } = useQuery({
    queryKey: ["org-analytics-team-wl", activeOrgId, filters],
    queryFn: () => stage7ReportsApi.getTeamWorkload(activeOrgId!, filters),
    enabled: Boolean(activeOrgId && tab === "workload" && canViewDirectory),
  });

  const { data: assigneeWorkload, isLoading: assigneeWlLoading } = useQuery({
    queryKey: ["org-analytics-assignee-wl", activeOrgId, filters],
    queryFn: () => stage7ReportsApi.getOrgAssigneeWorkload(activeOrgId!, filters),
    enabled: Boolean(activeOrgId && tab === "workload"),
  });

  const handleExport = async (reportType: CsvReportType) => {
    if (!activeOrgId) return;
    setIsExporting(true);
    setExportErr(null);
    try {
      await stage7ReportsApi.downloadCsv({ orgId: activeOrgId, reportType, filters });
    } catch (err) {
      setExportErr(err instanceof Error ? err.message : "CSV export failed");
    } finally {
      setIsExporting(false);
    }
  };

  if (!activeOrgId) {
    return (
      <p className="text-sm text-muted-foreground">
        Select an organization to view analytics.
      </p>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <BarChart3 className="h-6 w-6 text-primary" />
            Organization Reports & Analytics
          </h1>
          <p className="text-sm text-muted-foreground">
            Cross-project delivery velocity, issue distributions, cycle/lead time, and team capacity.
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5 rounded-xl border border-border bg-card p-1">
          {[
            { id: "overview" as const, label: "Overview & Trends" },
            { id: "cycle" as const, label: "Cycle & Lead Time" },
            { id: "workload" as const, label: "Team & Assignee Workload" },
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

      <ReportFilterBar
        filters={filters}
        onChange={setFilters}
        showProjectFilter
        showTeamFilter={canViewDirectory}
        projects={projects.map((p) => ({ id: p.id, label: `${p.key} · ${p.name}` }))}
        teams={teams.map((t) => ({ id: t.id, label: t.name }))}
        canExport={canExport}
        isExporting={isExporting}
        exportOptions={[
          { type: "summary", label: "Summary KPIs CSV" },
          { type: "status_distribution", label: "Status Distribution CSV" },
          { type: "priority_distribution", label: "Priority Distribution CSV" },
          { type: "created_vs_resolved", label: "Created vs Resolved CSV" },
          { type: "cycle_lead_time", label: "Cycle & Lead Time CSV" },
          ...(canViewDirectory ? [{ type: "team_workload" as const, label: "Team Workload CSV" }] : []),
          { type: "assignee_workload", label: "Assignee Workload CSV" },
        ]}
        onExport={handleExport}
      />

      {exportErr && (
        <Card className="border-destructive/30 bg-destructive/10">
          <CardContent className="py-3 text-xs text-destructive">{exportErr}</CardContent>
        </Card>
      )}

      {dashError && (
        <Card className="border-destructive/30 bg-destructive/10">
          <CardContent className="py-4 text-sm text-destructive">
            {dashErrObj instanceof Error ? dashErrObj.message : "Failed to load analytics."}
          </CardContent>
        </Card>
      )}

      {tab === "overview" && (
        <>
          {dashLoading ? (
            <Card>
              <CardContent className="py-12 text-center text-sm text-muted-foreground">
                Loading organization analytics...
              </CardContent>
            </Card>
          ) : (
            dashboard && (
              <div className="space-y-5">
                <SummaryKpiGrid
                  kpis={dashboard.kpis}
                  extraLabel="Active Projects / Sprints"
                  extraValue={`${dashboard.total_projects} / ${dashboard.active_sprints_count}`}
                />

                <CreatedVsResolvedChartCard series={dashboard.created_vs_resolved} />

                <div className="grid gap-4 lg:grid-cols-2">
                  <StatusDistributionCard items={dashboard.status_distribution} />
                  <PriorityDistributionCard items={dashboard.priority_distribution} />
                </div>

                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-base">Project Breakdown</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {dashboard.project_breakdown.length === 0 ? (
                      <p className="py-6 text-center text-sm text-muted-foreground">
                        No accessible projects in this organization.
                      </p>
                    ) : (
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b text-muted-foreground">
                              <th className="py-2 pr-3 font-medium">Project</th>
                              <th className="py-2 pr-3 font-medium">Visibility</th>
                              <th className="py-2 pr-3 font-medium">Total</th>
                              <th className="py-2 pr-3 font-medium">Open</th>
                              <th className="py-2 pr-3 font-medium">Done</th>
                              <th className="py-2 pr-3 font-medium">Overdue</th>
                              <th className="py-2 font-medium">Completion</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y">
                            {dashboard.project_breakdown.map((proj) => (
                              <tr key={proj.project_id}>
                                <td className="py-2 pr-3">
                                  <Link
                                    to={`/projects/${proj.project_id}/reports?org=${encodeURIComponent(activeOrgId)}`}
                                    className="font-medium text-primary hover:underline"
                                  >
                                    {proj.project_key} · {proj.project_name}
                                  </Link>
                                </td>
                                <td className="py-2 pr-3">
                                  <Badge variant="outline" className="text-[10px]">
                                    {proj.visibility}
                                  </Badge>
                                </td>
                                <td className="py-2 pr-3 font-mono">{proj.total_issues}</td>
                                <td className="py-2 pr-3 font-mono">{proj.open_issues}</td>
                                <td className="py-2 pr-3 font-mono text-emerald-700 dark:text-emerald-400">{proj.done_issues}</td>
                                <td className={`py-2 pr-3 font-mono ${proj.overdue_issues > 0 ? "font-semibold text-destructive" : ""}`}>
                                  {proj.overdue_issues}
                                </td>
                                <td className="py-2 font-mono">{proj.completion_rate_percent}%</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </CardContent>
                </Card>
              </div>
            )
          )}
        </>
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
        <div className="space-y-4">
          {canViewDirectory && (
            teamWlLoading ? (
              <Card>
                <CardContent className="py-8 text-center text-sm text-muted-foreground">
                  Loading team workload...
                </CardContent>
              </Card>
            ) : (
              teamWorkload && <TeamWorkloadCard report={teamWorkload} />
            )
          )}

          {assigneeWlLoading ? (
            <Card>
              <CardContent className="py-8 text-center text-sm text-muted-foreground">
                Loading assignee workload...
              </CardContent>
            </Card>
          ) : (
            assigneeWorkload && <AssigneeWorkloadCard report={assigneeWorkload} />
          )}
        </div>
      )}
    </div>
  );
}
