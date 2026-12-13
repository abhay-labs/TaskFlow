import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock,
  FolderKanban,
  GitMerge,
  Kanban,
  ListTodo,
  Settings,
  Users,
  Zap,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";

export function ProjectDetailPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;

  const { data: project, isLoading: projLoading, isError, error } = useQuery({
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
    project?.my_permissions.includes("project:view_internal_comments"),
  );
  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  if (projLoading) return <p className="text-sm text-muted-foreground">Loading project overview...</p>;
  if (isError || !project) {
    return (
      <Card>
        <CardContent className="py-8 text-sm text-rose-700">
          {error instanceof Error ? error.message : "Project unavailable."}
        </CardContent>
      </Card>
    );
  }

  const canOpenSettings =
    project.my_permissions.includes("project:edit_settings") ||
    project.my_permissions.includes("project:manage_members") ||
    project.my_permissions.includes("project:manage_labels") ||
    project.my_permissions.includes("project:manage_components") ||
    project.my_permissions.includes("project:manage_custom_fields");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className="font-mono">
              {project.key}
            </Badge>
            <Badge>{project.my_project_role}</Badge>
            {project.is_archived && <Badge variant="destructive">ARCHIVED</Badge>}
          </div>
          <h1 className="mt-2 flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <FolderKanban className="h-5 w-5 text-primary" />
            {project.name}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {project.description || "No description provided."} · Lead:{" "}
            <span className="font-medium text-slate-800">{project.lead_name || "Unassigned"}</span>
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Link to={`/projects/${project.id}/boards?org=${encodeURIComponent(orgId)}`}>
            <Button size="sm" variant="outline">
              <Kanban className="h-4 w-4" />
              Agile Boards
            </Button>
          </Link>
          {project.my_permissions.includes("project:view_reports") && (
            <Link to={`/projects/${project.id}/reports?org=${encodeURIComponent(orgId)}`}>
              <Button size="sm" variant="outline">
                <BarChart3 className="h-4 w-4" />
                Analytics
              </Button>
            </Link>
          )}
          {project.my_permissions.includes("project:manage_automation") && (
            <Link to={`/projects/${project.id}/automation?org=${encodeURIComponent(orgId)}`}>
              <Button size="sm" variant="outline">
                <Zap className="h-4 w-4" />
                Automation
              </Button>
            </Link>
          )}
          <Link to={`/projects/${project.id}/workflows?org=${encodeURIComponent(orgId)}`}>
            <Button size="sm" variant="outline">
              <GitMerge className="h-4 w-4" />
              Workflows
            </Button>
          </Link>
          <Link to={`/projects/${project.id}/issues?org=${encodeURIComponent(orgId)}`}>
            <Button size="sm">
              <ListTodo className="h-4 w-4" />
              Browse Issues
            </Button>
          </Link>
          {canOpenSettings && (
            <Link to={`/projects/${project.id}/settings?org=${encodeURIComponent(orgId)}`}>
              <Button size="sm" variant="outline">
                <Settings className="h-4 w-4" />
                Project Settings
              </Button>
            </Link>
          )}
        </div>
      </div>

      {stats && (
        <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
          <Card>
            <CardContent className="pt-4">
              <p className="text-xs text-muted-foreground">Total Issues</p>
              <p className="mt-1 text-2xl font-bold">{stats.total_issues}</p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="pt-4">
              <p className="text-xs text-muted-foreground">Open</p>
              <p className="mt-1 text-2xl font-bold text-slate-800">{stats.open_issues}</p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="pt-4">
              <p className="flex items-center gap-1 text-xs text-muted-foreground">
                <Clock className="h-3.5 w-3.5 text-sky-600" />
                In Progress
              </p>
              <p className="mt-1 text-2xl font-bold text-sky-700">{stats.in_progress_issues}</p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="pt-4">
              <p className="flex items-center gap-1 text-xs text-muted-foreground">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                Resolved
              </p>
              <p className="mt-1 text-2xl font-bold text-emerald-700">{stats.resolved_issues}</p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="pt-4">
              <p className="text-xs text-muted-foreground">Closed</p>
              <p className="mt-1 text-2xl font-bold text-indigo-700">{stats.closed_issues}</p>
            </CardContent>
          </Card>
          <Card className={stats.overdue_issues > 0 ? "border-rose-200 bg-rose-50/40" : ""}>
            <CardContent className="pt-4">
              <p className="flex items-center gap-1 text-xs text-muted-foreground">
                <AlertTriangle className="h-3.5 w-3.5 text-rose-600" />
                Overdue
              </p>
              <p className="mt-1 text-2xl font-bold text-rose-700">{stats.overdue_issues}</p>
            </CardContent>
          </Card>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle className="text-base">Recent Issues</CardTitle>
            <Link
              to={`/projects/${project.id}/issues?org=${encodeURIComponent(orgId)}`}
              className="text-xs font-medium text-primary hover:underline"
            >
              View all →
            </Link>
          </CardHeader>
          <CardContent>
            {!recentIssues || recentIssues.items.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No active issues in this project yet.
              </p>
            ) : (
              <div className="divide-y">
                {recentIssues.items.map((iss) => (
                  <Link
                    key={iss.id}
                    to={`/projects/${project.id}/issues/${iss.id}?org=${encodeURIComponent(orgId)}`}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm hover:bg-slate-50 px-2 rounded"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-xs font-semibold text-primary shrink-0">
                        {iss.issue_key}
                      </span>
                      <IssueTypeBadge type={iss.issue_type} />
                      <span className="truncate font-medium text-slate-900">{iss.summary}</span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <IssuePriorityBadge priority={iss.priority} />
                      <IssueStatusBadge status={iss.status} />
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Users className="h-4 w-4 text-primary" />
              Members & Breakdown
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {stats && Object.keys(stats.by_type).length > 0 && (
              <div>
                <p className="mb-1.5 font-semibold uppercase text-muted-foreground">By Type</p>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(stats.by_type).map(([t, cnt]) => (
                    <Badge key={t} variant="outline">
                      {t}: {cnt}
                    </Badge>
                  ))}
                </div>
              </div>
            )}
            {canViewMembers ? (
              <div className="border-t pt-3">
                <p className="mb-2 font-semibold uppercase text-muted-foreground">
                  Assigned Members ({members.length})
                </p>
                <div className="space-y-1.5">
                  {members.map((m) => (
                    <div key={m.id} className="flex items-center justify-between rounded border px-2.5 py-1.5">
                      <span className="truncate font-medium text-slate-800">{m.full_name}</span>
                      <Badge variant="secondary">{m.role}</Badge>
                    </div>
                  ))}
                </div>
              </div>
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
