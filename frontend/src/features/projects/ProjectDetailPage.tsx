import { useMemo } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Clock,
  FolderKanban,
  Layers,
  Lock,
  Play,
  Users,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, StatCard } from "@/components/ui/feedback";
import { CardSkeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/AuthContext";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { IssueHistoryRead } from "@/types/stage3";
import type { BoardRead, SprintBacklogOverviewRead } from "@/types/stage4";
import {
  formatCategoryLabel,
  formatProjectRoleLabel,
  formatRelativeTime,
} from "@/utils/projectMeta";

export function ProjectDetailPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;

  const {
    data: project,
    isLoading: projLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: stats } = useQuery({
    queryKey: ["project-statistics", orgId, projectId],
    queryFn: () => stage3Api.getProjectStatistics(orgId!, projectId),
    enabled: Boolean(orgId && projectId && project),
  });

  const { data: recentIssues } = useQuery({
    queryKey: ["project-recent-issues", orgId, projectId],
    queryFn: () =>
      stage3Api.searchProjectIssues(orgId!, projectId, {
        sort_by: "updated_at",
        sort_dir: "desc",
        page: 1,
        page_size: 6,
      }),
    enabled: Boolean(orgId && projectId && project),
  });

  const canViewMembers = Boolean(
    project?.my_permissions.includes("project:view_internal_comments") ||
      project?.my_permissions.includes("project:manage_members"),
  );
  const isGuest = project?.my_project_role === "GUEST";

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  const { data: boards = [] } = useQuery({
    queryKey: ["project-boards", orgId, projectId],
    queryFn: async () => {
      if (typeof stage4Api?.listBoards !== "function") return [] as BoardRead[];
      try {
        return await stage4Api.listBoards(orgId!, projectId);
      } catch {
        return [] as BoardRead[];
      }
    },
    enabled: Boolean(orgId && projectId && project && !isGuest),
    retry: false,
  });

  const scrumBoard = boards.find((b) => b.board_type === "SCRUM");

  const { data: backlogOverview } = useQuery<SprintBacklogOverviewRead | null>({
    queryKey: ["project-overview-backlog", orgId, scrumBoard?.id],
    queryFn: async () => {
      if (!scrumBoard || typeof stage4Api?.getBacklog !== "function") return null;
      try {
        return await stage4Api.getBacklog(orgId!, scrumBoard.id);
      } catch {
        return null;
      }
    },
    enabled: Boolean(orgId && scrumBoard && !isGuest),
    retry: false,
  });

  const topIssueIds = useMemo(
    () => (recentIssues?.items ?? []).slice(0, 3).map((i) => i.id),
    [recentIssues?.items],
  );

  const historyQueries = useQueries({
    queries: topIssueIds.map((issId) => ({
      queryKey: ["issue-history-preview", orgId, issId],
      queryFn: async () => {
        if (typeof stage3Api?.listHistory !== "function") return [] as IssueHistoryRead[];
        try {
          const res = await stage3Api.listHistory(orgId!, issId, 1);
          return res.items;
        } catch {
          return [] as IssueHistoryRead[];
        }
      },
      enabled: Boolean(orgId && issId),
      retry: false,
      staleTime: 30_000,
    })),
  });

  const activityItems = useMemo(() => {
    const issueKeyMap = new Map((recentIssues?.items ?? []).map((i) => [i.id, i.issue_key]));
    const merged: (IssueHistoryRead & { issue_key: string })[] = [];
    historyQueries.forEach((q, idx) => {
      const issId = topIssueIds[idx];
      const key = issueKeyMap.get(issId) ?? "";
      for (const h of q.data ?? []) {
        merged.push({ ...h, issue_key: key });
      }
    });
    return merged
      .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
      .slice(0, 6);
  }, [historyQueries, recentIssues?.items, topIssueIds]);

  if (!orgId) {
    return (
      <EmptyState
        title="No organization selected"
        description="Select an organization from the workspace switcher to view this project."
      />
    );
  }
  if (projLoading) return <CardSkeleton count={3} />;
  if (isError || !project) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Project unavailable."}
        onRetry={() => void refetch()}
      />
    );
  }

  const orgQuery = `?org=${encodeURIComponent(orgId)}`;
  const totalIssues = stats?.total_issues ?? 0;
  const doneIssues = (stats?.resolved_issues ?? 0) + (stats?.closed_issues ?? 0);
  const inProgressIssues = stats?.in_progress_issues ?? 0;
  const todoIssues = stats?.open_issues ?? 0;
  const completionPct = totalIssues > 0 ? Math.round((doneIssues / totalIssues) * 100) : 0;

  const activeSprintData = backlogOverview?.sprints.find((s) => s.status === "ACTIVE");
  const activeSprintTotal = activeSprintData?.issue_count ?? 0;
  const activeSprintDone = activeSprintData
    ? activeSprintData.issues.filter((i) => i.status === "RESOLVED" || i.status === "CLOSED").length
    : 0;
  const activeSprintPct =
    activeSprintTotal > 0 ? Math.round((activeSprintDone / activeSprintTotal) * 100) : 0;

  const methodologyLabel =
    boards.length === 0
      ? "General"
      : (boards.find((b) => b.is_default) ?? boards[0]).board_type === "SCRUM"
        ? "Scrum"
        : "Kanban";

  return (
    <div className="space-y-6">
      {/* Progress KPI Row */}
      {stats && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          <StatCard
            label="Total Issues"
            value={stats.total_issues}
            hint={`${completionPct}% completed`}
            icon={<Layers className="h-4 w-4" />}
            tone="default"
          />
          <StatCard label="To Do" value={todoIssues} tone="default" />
          <StatCard
            label="In Progress"
            value={inProgressIssues}
            icon={<Clock className="h-4 w-4" />}
            tone="primary"
          />
          <StatCard
            label="Resolved & Closed"
            value={doneIssues}
            icon={<CheckCircle2 className="h-4 w-4" />}
            tone="success"
          />
          <StatCard
            label="Overdue"
            value={stats.overdue_issues}
            icon={<AlertTriangle className="h-4 w-4" />}
            tone={stats.overdue_issues > 0 ? "danger" : "default"}
          />
        </div>
      )}

      {/* Progress Bar + Project Info */}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="min-w-0 lg:col-span-2">
          <CardHeader className="border-b border-border pb-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="text-base">Project Progress &amp; Information</CardTitle>
              <Link
                to={`/projects/${project.id}/summary${orgQuery}`}
                className="text-xs font-medium text-primary hover:underline"
              >
                Full Summary →
              </Link>
            </div>
          </CardHeader>
          <CardContent className="space-y-5 pt-4">
            <p className="text-sm leading-relaxed text-muted-foreground">
              {project.description || "No project description provided."}
            </p>

            {stats && (
              <div className="space-y-2 rounded-xl border border-border bg-muted/25 p-4">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-foreground">Delivery Progress</span>
                  <span className="font-semibold tabular-nums text-foreground">
                    {completionPct}% ({doneIssues} of {totalIssues} done)
                  </span>
                </div>
                <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted">
                  {totalIssues > 0 && (
                    <>
                      <div
                        style={{ width: `${(doneIssues / totalIssues) * 100}%` }}
                        className="bg-emerald-600 transition-all"
                        title={`Done: ${doneIssues}`}
                      />
                      <div
                        style={{ width: `${(inProgressIssues / totalIssues) * 100}%` }}
                        className="bg-primary transition-all"
                        title={`In Progress: ${inProgressIssues}`}
                      />
                    </>
                  )}
                </div>
                <div className="flex flex-wrap gap-4 pt-1 text-[11px] text-muted-foreground">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-emerald-600" />
                    Resolved/Closed ({doneIssues})
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-primary" />
                    In Progress ({inProgressIssues})
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-slate-300 dark:bg-slate-600" />
                    To Do ({todoIssues})
                  </span>
                </div>
              </div>
            )}

            <div className="grid gap-3 border-t border-border pt-4 text-xs sm:grid-cols-2 lg:grid-cols-4">
              <div className="space-y-1">
                <p className="text-muted-foreground">Project Lead</p>
                <div className="flex items-center gap-2 font-medium text-foreground">
                  <Avatar name={project.lead_name || "Unassigned"} size="xs" />
                  <span className="truncate">{project.lead_name || "Unassigned"}</span>
                </div>
              </div>
              <div className="space-y-1">
                <p className="text-muted-foreground">Type &amp; Methodology</p>
                <p className="font-medium text-foreground">
                  {formatCategoryLabel(project.category)} · {methodologyLabel}
                </p>
              </div>
              <div className="space-y-1">
                <p className="text-muted-foreground">Visibility</p>
                <p className="inline-flex items-center gap-1 font-medium text-foreground">
                  <Lock className="h-3 w-3 text-muted-foreground" />
                  {project.visibility === "ORGANIZATION" ? "Organization Read-Only" : "Private Members"}
                </p>
              </div>
              <div className="space-y-1">
                <p className="text-muted-foreground">Created &amp; Target</p>
                <p className="inline-flex items-center gap-1 font-medium text-foreground">
                  <Calendar className="h-3 w-3 text-muted-foreground" />
                  {new Date(project.created_at).toLocaleDateString()}
                  {project.target_date ? ` → ${project.target_date}` : ""}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Sprint Summary Card */}
        <Card className="min-w-0">
          <CardHeader className="border-b border-border pb-3.5">
            <CardTitle className="flex items-center gap-2 text-base">
              <Play className="h-4 w-4 text-primary" />
              Sprint Summary
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-4 text-xs">
            {isGuest ? (
              <p className="text-muted-foreground">
                Sprint boards are internal engineering artifacts; browse shared issues in the Issues tab.
              </p>
            ) : activeSprintData ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-foreground">
                    {activeSprintData.name}
                  </span>
                  <Badge variant="success">ACTIVE</Badge>
                </div>
                {activeSprintData.goal && (
                  <p className="text-muted-foreground">{activeSprintData.goal}</p>
                )}
                <div className="space-y-1.5">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Sprint Progress</span>
                    <span className="font-semibold tabular-nums text-foreground">
                      {activeSprintPct}% ({activeSprintDone}/{activeSprintTotal})
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      style={{ width: `${activeSprintPct}%` }}
                      className="h-full bg-primary transition-all"
                    />
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Remaining work: {activeSprintTotal - activeSprintDone} issues
                  </p>
                </div>
                {(activeSprintData.start_date || activeSprintData.end_date) && (
                  <p className="text-[11px] text-muted-foreground">
                    Dates: {activeSprintData.start_date || "—"} →{" "}
                    {activeSprintData.end_date || "—"}
                  </p>
                )}
                <Link to={`/projects/${project.id}/sprints${orgQuery}`} className="block pt-1">
                  <Button size="sm" variant="outline" className="w-full">
                    Open Active Sprint
                  </Button>
                </Link>
              </div>
            ) : scrumBoard ? (
              <div className="space-y-3">
                <p className="text-muted-foreground">
                  No active sprint is currently running on <strong>{scrumBoard.name}</strong>.
                </p>
                <p className="text-muted-foreground">
                  Backlog issues: <strong>{backlogOverview?.backlog_issues.length ?? 0}</strong> · Planned sprints:{" "}
                  <strong>
                    {backlogOverview?.sprints.filter((s) => s.status === "PLANNED").length ?? 0}
                  </strong>
                </p>
                <Link to={`/projects/${project.id}/backlog${orgQuery}`} className="block">
                  <Button size="sm" variant="outline" className="w-full">
                    Plan Sprint in Backlog
                  </Button>
                </Link>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex items-center gap-2 text-foreground">
                  <FolderKanban className="h-4 w-4 text-primary" />
                  <span className="font-medium">
                    {boards.length > 0 ? "Kanban Continuous Flow" : "General Workflow"}
                  </span>
                </div>
                <p className="text-muted-foreground">
                  {boards.length > 0
                    ? "This project currently tracks work on a Kanban board without timeboxed sprints."
                    : "No sprints configured. Track issues directly or create a Scrum board."}
                </p>
                <Link to={`/projects/${project.id}/boards${orgQuery}`} className="block">
                  <Button size="sm" variant="outline" className="w-full">
                    Open Board
                  </Button>
                </Link>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Recent Issues, Activity & Team */}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="min-w-0 lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
            <CardTitle className="text-base">Recent Issues</CardTitle>
            <Link
              to={`/projects/${project.id}/issues${orgQuery}`}
              className="text-xs font-medium text-primary hover:underline"
            >
              Browse all issues →
            </Link>
          </CardHeader>
          <CardContent className="pt-3">
            {!recentIssues || recentIssues.items.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">
                No active issues in this project yet.
              </p>
            ) : (
              <div className="divide-y divide-border">
                {recentIssues.items.map((iss) => (
                  <Link
                    key={iss.id}
                    to={`/projects/${project.id}/issues/${iss.id}${orgQuery}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md px-2 py-2.5 text-sm transition-colors hover:bg-muted/50"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="shrink-0 font-mono text-xs font-semibold text-primary">
                        {iss.issue_key}
                      </span>
                      <IssueTypeBadge type={iss.issue_type} />
                      <span className="truncate font-medium text-foreground">{iss.summary}</span>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <IssuePriorityBadge priority={iss.priority} />
                      <IssueStatusBadge status={iss.status} />
                    </div>
                  </Link>
                ))}
              </div>
            )}

            {activityItems.length > 0 && (
              <div className="mt-4 border-t border-border pt-4">
                <p className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  <Activity className="h-3.5 w-3.5 text-primary" />
                  Recent Activity
                </p>
                <div className="space-y-2">
                  {activityItems.map((act) => (
                    <div
                      key={act.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-muted/35 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <span className="font-mono font-semibold text-primary">{act.issue_key}</span>{" "}
                        <span className="font-medium text-foreground">{act.actor_name || "Member"}</span>{" "}
                        <span className="text-muted-foreground">
                          {act.event_type.replace(/_/g, " ").toLowerCase()}
                        </span>
                        {act.new_value && (
                          <span className="text-foreground"> → {act.new_value}</span>
                        )}
                      </div>
                      <span className="text-[11px] text-muted-foreground">
                        {formatRelativeTime(act.created_at)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
            <CardTitle className="flex items-center gap-2 text-base">
              <Users className="h-4 w-4 text-primary" />
              Team ({canViewMembers ? members.length : stats?.member_count ?? 1})
            </CardTitle>
            {canViewMembers && (
              <Link
                to={`/projects/${project.id}/people${orgQuery}`}
                className="text-xs font-medium text-primary hover:underline"
              >
                Manage →
              </Link>
            )}
          </CardHeader>
          <CardContent className="space-y-4 pt-4 text-xs">
            {canViewMembers ? (
              members.length === 0 ? (
                <p className="text-muted-foreground">No explicit members loaded yet.</p>
              ) : (
                <div className="space-y-1.5">
                  {members.slice(0, 8).map((m) => (
                    <div
                      key={m.id}
                      className="flex items-center justify-between rounded-lg border border-border bg-muted/25 px-2.5 py-2"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <Avatar name={m.full_name} size="xs" />
                        <div className="min-w-0">
                          <p className="truncate font-medium text-foreground">{m.full_name}</p>
                          <p className="truncate text-[11px] text-muted-foreground">{m.email}</p>
                        </div>
                      </div>
                      <Badge variant={m.role === "GUEST" ? "secondary" : "outline"}>
                        {formatProjectRoleLabel(m.role)}
                      </Badge>
                    </div>
                  ))}
                  {members.length > 8 && (
                    <Link
                      to={`/projects/${project.id}/people${orgQuery}`}
                      className="block pt-1 text-center font-medium text-primary hover:underline"
                    >
                      View all {members.length} members
                    </Link>
                  )}
                </div>
              )
            ) : (
              <p className="text-muted-foreground">
                External guest membership active ({stats?.member_count ?? 1} collaborators).
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
