import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock, Layers } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, StatCard } from "@/components/ui/feedback";
import { CardSkeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/AuthContext";
import { stage3Api } from "@/services/stage3-api";
import { formatRelativeTime } from "@/utils/projectMeta";

const PRIORITY_ORDER = ["HIGHEST", "HIGH", "MEDIUM", "LOW", "LOWEST"] as const;
const TYPE_ORDER = ["EPIC", "STORY", "TASK", "BUG", "SUBTASK"] as const;

export function ProjectSummaryPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;

  const { data: project, isLoading: projLoading } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: stats, isLoading: statsLoading, isError, error, refetch } = useQuery({
    queryKey: ["project-statistics", orgId, projectId],
    queryFn: () => stage3Api.getProjectStatistics(orgId!, projectId),
    enabled: Boolean(orgId && projectId && project),
  });

  const { data: recentIssues } = useQuery({
    queryKey: ["project-summary-recent", orgId, projectId],
    queryFn: () =>
      stage3Api.searchProjectIssues(orgId!, projectId, {
        sort_by: "updated_at",
        sort_dir: "desc",
        page: 1,
        page_size: 8,
      }),
    enabled: Boolean(orgId && projectId && project),
  });

  if (!orgId) return <EmptyState title="Select an organization first" />;
  if (projLoading || statsLoading) return <CardSkeleton count={3} />;
  if (isError || !stats || !project) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Unable to load project summary."}
        onRetry={() => void refetch()}
      />
    );
  }

  const orgQuery = `?org=${encodeURIComponent(orgId)}`;
  const total = stats.total_issues;
  const doneCount = stats.resolved_issues + stats.closed_issues;
  const completionPct = total > 0 ? Math.round((doneCount / total) * 100) : 0;

  const statusRows = [
    { label: "Open / To Do", count: stats.open_issues, color: "bg-slate-400" },
    { label: "In Progress", count: stats.in_progress_issues, color: "bg-indigo-600" },
    { label: "Resolved", count: stats.resolved_issues, color: "bg-emerald-600" },
    { label: "Closed", count: stats.closed_issues, color: "bg-blue-600" },
  ];

  const priorityMax = Math.max(
    1,
    ...PRIORITY_ORDER.map((p) => stats.by_priority[p] ?? 0),
  );

  return (
    <div className="space-y-6">
      {/* Top Stat Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Completed"
          value={doneCount}
          hint={`${completionPct}% of ${total} total issues`}
          icon={<CheckCircle2 className="h-4 w-4" />}
          tone="success"
        />
        <StatCard
          label="In Progress"
          value={stats.in_progress_issues}
          hint="Active work across boards"
          icon={<Clock className="h-4 w-4" />}
          tone="primary"
        />
        <StatCard
          label="Open Backlog"
          value={stats.open_issues}
          hint="Queued for triage or sprint"
          icon={<Layers className="h-4 w-4" />}
          tone="default"
        />
        <StatCard
          label="Overdue"
          value={stats.overdue_issues}
          hint={stats.overdue_issues > 0 ? "Requires immediate attention" : "Schedule on track"}
          icon={<AlertTriangle className="h-4 w-4" />}
          tone={stats.overdue_issues > 0 ? "danger" : "default"}
        />
      </div>

      {/* Status + Priority */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
            <div>
              <CardTitle className="text-base">Status Overview</CardTitle>
              <p className="text-xs text-muted-foreground">
                Distribution of active project work items
              </p>
            </div>
            <Link
              to={`/projects/${projectId}/issues${orgQuery}`}
              className="text-xs font-medium text-primary hover:underline"
            >
              View all issues →
            </Link>
          </CardHeader>
          <CardContent className="space-y-4 pt-4">
            <div className="flex items-baseline justify-between">
              <span className="text-3xl font-bold tabular-nums text-foreground">{completionPct}%</span>
              <span className="text-xs text-muted-foreground">Completion rate</span>
            </div>
            <div className="flex h-3 w-full overflow-hidden rounded-full bg-muted">
              {total > 0 &&
                statusRows.map((row) => (
                  <div
                    key={row.label}
                    style={{ width: `${(row.count / total) * 100}%` }}
                    className={row.color}
                    title={`${row.label}: ${row.count}`}
                  />
                ))}
            </div>
            <div className="grid gap-2.5 pt-2 sm:grid-cols-2">
              {statusRows.map((row) => {
                const pct = total > 0 ? Math.round((row.count / total) * 100) : 0;
                return (
                  <div
                    key={row.label}
                    className="flex items-center justify-between rounded-lg border border-border bg-muted/25 px-3 py-2 text-xs"
                  >
                    <span className="inline-flex items-center gap-2 font-medium text-foreground">
                      <span className={`h-2.5 w-2.5 rounded-full ${row.color}`} />
                      {row.label}
                    </span>
                    <span className="tabular-nums text-muted-foreground">
                      <strong className="text-foreground">{row.count}</strong> ({pct}%)
                    </span>
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="border-b border-border pb-3.5">
            <CardTitle className="text-base">Priority Breakdown</CardTitle>
            <p className="text-xs text-muted-foreground">
              Work items grouped by priority severity
            </p>
          </CardHeader>
          <CardContent className="space-y-3 pt-4 text-xs">
            {PRIORITY_ORDER.map((prio) => {
              const count = stats.by_priority[prio] ?? 0;
              const widthPct = total > 0 ? Math.round((count / priorityMax) * 100) : 0;
              const barColor =
                prio === "HIGHEST"
                  ? "bg-rose-600"
                  : prio === "HIGH"
                    ? "bg-amber-500"
                    : prio === "MEDIUM"
                      ? "bg-indigo-500"
                      : "bg-slate-400";
              return (
                <div key={prio} className="space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">{prio}</span>
                    <span className="tabular-nums text-muted-foreground">{count}</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      style={{ width: `${widthPct}%` }}
                      className={`h-full rounded-full ${barColor}`}
                    />
                  </div>
                </div>
              );
            })}
          </CardContent>
        </Card>
      </div>

      {/* Types of Work + Recent Updates */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="border-b border-border pb-3.5">
            <CardTitle className="text-base">Types of Work</CardTitle>
            <p className="text-xs text-muted-foreground">Breakdown across epics, stories, tasks, and bugs</p>
          </CardHeader>
          <CardContent className="space-y-3 pt-4 text-xs">
            {TYPE_ORDER.map((t) => {
              const count = stats.by_type[t] ?? 0;
              const pct = total > 0 ? Math.round((count / total) * 100) : 0;
              return (
                <div key={t} className="flex items-center gap-3">
                  <div className="w-24 shrink-0">
                    <IssueTypeBadge type={t} />
                  </div>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-muted">
                    <div
                      style={{ width: `${pct}%` }}
                      className="h-full rounded-full bg-primary"
                    />
                  </div>
                  <span className="w-16 text-right tabular-nums text-muted-foreground">
                    <strong className="text-foreground">{count}</strong> ({pct}%)
                  </span>
                </div>
              );
            })}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
            <div>
              <CardTitle className="text-base">Recent Issue Updates</CardTitle>
              <p className="text-xs text-muted-foreground">Latest created and updated work items</p>
            </div>
          </CardHeader>
          <CardContent className="pt-3">
            {!recentIssues || recentIssues.items.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">
                No issues recorded yet.
              </p>
            ) : (
              <div className="divide-y divide-border">
                {recentIssues.items.map((iss) => (
                  <Link
                    key={iss.id}
                    to={`/projects/${projectId}/issues/${iss.id}${orgQuery}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md px-2 py-2 text-xs hover:bg-muted/50"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="font-mono font-semibold text-primary">{iss.issue_key}</span>
                      <span className="truncate font-medium text-foreground">{iss.summary}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <IssuePriorityBadge priority={iss.priority} />
                      <IssueStatusBadge status={iss.status} />
                      <span className="text-[11px] text-muted-foreground">
                        {formatRelativeTime(iss.updated_at)}
                      </span>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
