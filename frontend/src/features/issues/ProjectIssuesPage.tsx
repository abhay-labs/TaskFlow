import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Plus, Search, Settings } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { IssuePriorityBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { IssueCreateModal } from "@/features/issues/IssueCreateModal";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { IssueStatus } from "@/types/stage3";

export function ProjectIssuesPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [q, setQ] = useState("");
  const [issueType, setIssueType] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [labelId, setLabelId] = useState("");
  const [componentId, setComponentId] = useState("");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [sortBy, setSortBy] = useState("updated_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);

  const { data: project } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const perms = new Set(project?.my_permissions ?? []);
  const canCreate = perms.has("project:create_issue") && !project?.is_archived;
  const canMove = perms.has("project:move_issue") && !project?.is_archived;
  const canAssign = perms.has("project:assign_issue") && !project?.is_archived;
  const canViewMembers = perms.has("project:view_internal_comments");
  const isGuest = project?.my_project_role === "GUEST";

  const { data: issuesPage, isLoading, isError, error } = useQuery({
    queryKey: [
      "project-issues",
      orgId,
      projectId,
      q,
      issueType,
      status,
      priority,
      labelId,
      componentId,
      includeArchived,
      sortBy,
      sortDir,
      page,
    ],
    queryFn: () =>
      stage3Api.searchProjectIssues(orgId!, projectId, {
        q: q.trim() || undefined,
        issue_type: issueType || undefined,
        status: status || undefined,
        priority: priority || undefined,
        label_id: labelId || undefined,
        component_id: componentId || undefined,
        include_archived: includeArchived,
        sort_by: sortBy,
        sort_dir: sortDir,
        page,
        page_size: 20,
      }),
    enabled: Boolean(orgId && projectId),
  });

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  const { data: labels = [] } = useQuery({
    queryKey: ["project-labels", orgId, projectId],
    queryFn: () => stage3Api.listLabels(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: components = [] } = useQuery({
    queryKey: ["project-components", orgId, projectId],
    queryFn: () => stage3Api.listComponents(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: customFields = [] } = useQuery({
    queryKey: ["project-custom-fields", orgId, projectId],
    queryFn: () => stage3Api.listCustomFields(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const quickStatusMut = useMutation({
    mutationFn: ({ id, nextStatus }: { id: string; nextStatus: IssueStatus }) =>
      stage3Api.updateIssueStatus(orgId!, id, nextStatus),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
      queryClient.invalidateQueries({ queryKey: ["project-statistics", orgId, projectId] });
    },
  });

  const quickAssignMut = useMutation({
    mutationFn: ({ id, assigneeId }: { id: string; assigneeId: string | null }) =>
      stage3Api.updateIssueAssignee(orgId!, id, assigneeId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
    },
  });

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link
            to={`/projects/${projectId}?org=${encodeURIComponent(orgId)}`}
            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            {project?.key ?? "Project"} Overview
          </Link>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">
            {project ? `${project.key} — ${project.name} Issues` : "Project Issues"}
          </h1>
        </div>
        <div className="flex gap-2">
          {perms.has("project:edit_settings") && (
            <Link to={`/projects/${projectId}/settings?org=${encodeURIComponent(orgId)}`}>
              <Button size="sm" variant="outline">
                <Settings className="h-4 w-4" />
                Settings
              </Button>
            </Link>
          )}
          {canCreate && (
            <Button type="button" size="sm" onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" />
              Create Issue
            </Button>
          )}
        </div>
      </div>

      {/* Filter & Full-Text Search Bar */}
      <Card>
        <CardContent className="grid gap-2.5 pt-4 sm:grid-cols-4 lg:grid-cols-8">
          <div className="relative sm:col-span-2">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder="Search key, summary, description..."
              className="pl-8"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(1);
              }}
            />
          </div>
          <select
            aria-label="Filter by Type"
            value={issueType}
            onChange={(e) => {
              setIssueType(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="">All Types</option>
            <option value="EPIC">EPIC</option>
            <option value="STORY">STORY</option>
            <option value="TASK">TASK</option>
            <option value="BUG">BUG</option>
            <option value="SUBTASK">SUBTASK</option>
          </select>
          <select
            aria-label="Filter by Status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="">All Statuses</option>
            <option value="OPEN">OPEN</option>
            <option value="IN_PROGRESS">IN_PROGRESS</option>
            <option value="RESOLVED">RESOLVED</option>
            <option value="CLOSED">CLOSED</option>
          </select>
          <select
            aria-label="Filter by Priority"
            value={priority}
            onChange={(e) => {
              setPriority(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="">All Priorities</option>
            <option value="HIGHEST">HIGHEST</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="LOW">LOW</option>
            <option value="LOWEST">LOWEST</option>
          </select>
          <select
            aria-label="Filter by Label"
            value={labelId}
            onChange={(e) => {
              setLabelId(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="">All Labels</option>
            {labels.map((l) => (
              <option key={l.id} value={l.id}>
                {l.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by Component"
            value={componentId}
            onChange={(e) => {
              setComponentId(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="">All Components</option>
            {components.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <div className="flex gap-1">
            <select
              aria-label="Sort by"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="h-9 flex-1 rounded-md border border-input bg-background px-2 text-xs"
            >
              <option value="updated_at">Updated</option>
              <option value="created_at">Created</option>
              <option value="priority">Priority</option>
              <option value="due_date">Due Date</option>
              <option value="issue_key">Key</option>
            </select>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setSortDir((d) => (d === "asc" ? "desc" : "asc"))}
            >
              {sortDir === "asc" ? "↑" : "↓"}
            </Button>
          </div>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 sm:col-span-2">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(e) => setIncludeArchived(e.target.checked)}
            />
            Show archived issues
          </label>
        </CardContent>
      </Card>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Searching issues...</p>
      ) : isError ? (
        <Card>
          <CardContent className="py-6 text-sm text-rose-700">
            {error instanceof Error ? error.message : "Failed to load issues."}
          </CardContent>
        </Card>
      ) : !issuesPage || issuesPage.items.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            No issues match your current filters.
          </CardContent>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Key</th>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Summary</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Priority</th>
                  <th className="px-4 py-2.5">Assignee</th>
                  <th className="px-4 py-2.5">Due Date</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {issuesPage.items.map((iss) => (
                  <tr key={iss.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                      <Link
                        to={`/projects/${projectId}/issues/${iss.id}?org=${encodeURIComponent(orgId)}`}
                        className="text-primary hover:underline"
                      >
                        {iss.issue_key}
                      </Link>
                      {iss.is_archived && (
                        <Badge variant="destructive" className="ml-1.5 text-[10px]">
                          ARCHIVED
                        </Badge>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <IssueTypeBadge type={iss.issue_type} />
                    </td>
                    <td className="px-4 py-2.5 font-medium text-slate-900">
                      <Link
                        to={`/projects/${projectId}/issues/${iss.id}?org=${encodeURIComponent(orgId)}`}
                        className="hover:text-primary"
                      >
                        {iss.summary}
                      </Link>
                      {iss.labels.length > 0 && (
                        <div className="mt-1 flex flex-wrap gap-1">
                          {iss.labels.map((l) => (
                            <span
                              key={l.id}
                              className="rounded-full border px-1.5 py-0 text-[10px] text-slate-600"
                            >
                              {l.name}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      {canMove && !iss.is_archived ? (
                        <select
                          aria-label={`Status for ${iss.issue_key}`}
                          value={iss.status}
                          onChange={(e) =>
                            quickStatusMut.mutate({
                              id: iss.id,
                              nextStatus: e.target.value as IssueStatus,
                            })
                          }
                          className="h-7 rounded border border-input bg-background px-1.5 text-xs"
                        >
                          <option value="OPEN">OPEN</option>
                          <option value="IN_PROGRESS">IN_PROGRESS</option>
                          <option value="RESOLVED">RESOLVED</option>
                          <option value="CLOSED">CLOSED</option>
                        </select>
                      ) : (
                        <Badge variant="outline">{iss.status}</Badge>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <IssuePriorityBadge priority={iss.priority} />
                    </td>
                    <td className="px-4 py-2.5 text-xs">
                      {canAssign && !iss.is_archived ? (
                        <select
                          aria-label={`Assignee for ${iss.issue_key}`}
                          value={iss.assignee_id || ""}
                          onChange={(e) =>
                            quickAssignMut.mutate({
                              id: iss.id,
                              assigneeId: e.target.value || null,
                            })
                          }
                          className="h-7 rounded border border-input bg-background px-1.5 text-xs"
                        >
                          <option value="">Unassigned</option>
                          {members.map((m) => (
                            <option key={m.user_id} value={m.user_id}>
                              {m.full_name}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span>{iss.assignee?.full_name || "Unassigned"}</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-muted-foreground">
                      {iss.due_date || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between border-t bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
            <span>
              Total: {issuesPage.total} issue(s) · Page {issuesPage.page} of {issuesPage.total_pages}
            </span>
            <div className="flex gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
              >
                Previous
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={page >= issuesPage.total_pages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </Card>
      )}

      <IssueCreateModal
        open={createOpen}
        orgId={orgId}
        projectId={projectId}
        isGuest={isGuest}
        canAssign={canAssign}
        members={members}
        labels={labels}
        components={components}
        customFields={customFields}
        parentCandidates={issuesPage?.items ?? []}
        onClose={() => setCreateOpen(false)}
        onCreated={() => {
          setCreateOpen(false);
          queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
          queryClient.invalidateQueries({ queryKey: ["project-statistics", orgId, projectId] });
        }}
      />
    </div>
  );
}
