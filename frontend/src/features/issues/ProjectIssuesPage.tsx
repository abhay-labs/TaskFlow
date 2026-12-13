import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckSquare,
  ExternalLink,
  LayoutList,
  PanelRight,
  Plus,
  X,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  IssuePriorityBadge,
  IssueStatusBadge,
  IssueTypeBadge,
} from "@/components/common/IssueBadges";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, FilterBar, PageHeader } from "@/components/ui/feedback";
import { SearchInput } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { TableSkeleton } from "@/components/ui/skeleton";
import {
  DataTableContainer,
  Pagination,
  Table,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAuth } from "@/features/auth/AuthContext";
import { IssueCreateModal } from "@/features/issues/IssueCreateModal";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { IssueStatus } from "@/types/stage3";
import { formatRelativeTime } from "@/utils/projectMeta";

export function ProjectIssuesPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, user } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [q, setQ] = useState("");
  const [issueType, setIssueType] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [labelId, setLabelId] = useState("");
  const [componentId, setComponentId] = useState(() => searchParams.get("component_id") || "");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [sortBy, setSortBy] = useState("updated_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);

  const [layoutMode, setLayoutMode] = useState<"table" | "split">("table");
  const [selectedIssueId, setSelectedIssueId] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkStatus, setBulkStatus] = useState("");
  const [bulkAssignee, setBulkAssignee] = useState("");
  const [actionMsg, setActionMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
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

  useEffect(() => {
    if (searchParams.get("create") === "1" && canCreate) {
      setCreateOpen(true);
    }
  }, [searchParams, canCreate]);

  useEffect(() => {
    const comp = searchParams.get("component_id");
    if (comp !== null) {
      setComponentId(comp);
      setPage(1);
    }
  }, [searchParams]);

  // Keyboard shortcut: press 'c' outside inputs to quick-create issue
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (!inInput && !e.metaKey && !e.ctrlKey && e.key === "c" && canCreate && !createOpen) {
        e.preventDefault();
        setCreateOpen(true);
      } else if (e.key === "Escape") {
        setSelectedIds([]);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [canCreate, createOpen]);

  const { data: issuesPage, isLoading, isError, error, refetch } = useQuery({
    queryKey: [
      "project-issues",
      orgId,
      projectId,
      q,
      issueType,
      status,
      priority,
      assigneeId,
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
        assignee_id: assigneeId || undefined,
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
      setActionMsg(null);
      queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
      queryClient.invalidateQueries({ queryKey: ["project-statistics", orgId, projectId] });
    },
    onError: (err) => {
      setActionMsg({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to update issue status.",
      });
    },
  });

  const quickAssignMut = useMutation({
    mutationFn: ({ id, targetAssignee }: { id: string; targetAssignee: string | null }) =>
      stage3Api.updateIssueAssignee(orgId!, id, targetAssignee),
    onSuccess: () => {
      setActionMsg(null);
      queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
    },
    onError: (err) => {
      setActionMsg({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to update assignee.",
      });
    },
  });

  const items = useMemo(() => issuesPage?.items ?? [], [issuesPage?.items]);
  const activeDetailIssue = useMemo(
    () => items.find((i) => i.id === selectedIssueId) ?? items[0] ?? null,
    [items, selectedIssueId],
  );

  const allOnPageSelected =
    items.length > 0 && items.every((iss) => selectedIds.includes(iss.id));

  function toggleSelectAll() {
    if (allOnPageSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(items.map((i) => i.id));
    }
  }

  function toggleRow(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  }

  async function applyBulkStatus(nextStatus: IssueStatus) {
    if (!orgId || selectedIds.length === 0) return;
    setBulkBusy(true);
    setActionMsg(null);
    let okCount = 0;
    let errText: string | null = null;
    for (const id of selectedIds) {
      try {
        await stage3Api.updateIssueStatus(orgId, id, nextStatus);
        okCount += 1;
      } catch (err) {
        errText = err instanceof ApiRequestError ? err.message : "Some updates failed.";
      }
    }
    setBulkBusy(false);
    setBulkStatus("");
    setSelectedIds([]);
    queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
    queryClient.invalidateQueries({ queryKey: ["project-statistics", orgId, projectId] });
    if (errText) {
      setActionMsg({ kind: "err", text: `Updated ${okCount} issue(s). ${errText}` });
    } else {
      setActionMsg({ kind: "ok", text: `Updated status to ${nextStatus} on ${okCount} issue(s).` });
    }
  }

  async function applyBulkAssignee(target: string) {
    if (!orgId || selectedIds.length === 0) return;
    setBulkBusy(true);
    setActionMsg(null);
    const nextAssignee = target === "__UNASSIGN__" ? null : target;
    let okCount = 0;
    let errText: string | null = null;
    for (const id of selectedIds) {
      try {
        await stage3Api.updateIssueAssignee(orgId, id, nextAssignee);
        okCount += 1;
      } catch (err) {
        errText = err instanceof ApiRequestError ? err.message : "Some assignments failed.";
      }
    }
    setBulkBusy(false);
    setBulkAssignee("");
    setSelectedIds([]);
    queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
    if (errText) {
      setActionMsg({ kind: "err", text: `Updated ${okCount} issue(s). ${errText}` });
    } else {
      setActionMsg({ kind: "ok", text: `Updated assignee on ${okCount} issue(s).` });
    }
  }

  function clearAllFilters() {
    setQ("");
    setIssueType("");
    setStatus("");
    setPriority("");
    setAssigneeId("");
    setLabelId("");
    setComponentId("");
    setIncludeArchived(false);
    setPage(1);
  }

  if (!orgId) return <EmptyState title="Select an organization first" />;
  const orgQuery = `?org=${encodeURIComponent(orgId)}`;
  const hasFilters = Boolean(
    q.trim() || issueType || status || priority || assigneeId || labelId || componentId || includeArchived,
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title={project ? `${project.key} — Issues Navigator` : "Project Issues"}
        description="Search, filter, sort, and triage issues across this project."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div
              role="group"
              aria-label="Issue navigator view mode"
              className="inline-flex rounded-lg border border-border bg-card p-0.5"
            >
              <Button
                type="button"
                size="xs"
                variant={layoutMode === "table" ? "subtle" : "ghost"}
                onClick={() => setLayoutMode("table")}
                aria-pressed={layoutMode === "table"}
              >
                <LayoutList className="h-3.5 w-3.5" />
                List
              </Button>
              <Button
                type="button"
                size="xs"
                variant={layoutMode === "split" ? "subtle" : "ghost"}
                onClick={() => setLayoutMode("split")}
                aria-pressed={layoutMode === "split"}
              >
                <PanelRight className="h-3.5 w-3.5" />
                Detail View
              </Button>
            </div>
            {canCreate && (
              <Button type="button" size="sm" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" />
                Create Issue
              </Button>
            )}
          </div>
        }
      />

      {/* Quick Filter Presets */}
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="mr-1 font-medium text-muted-foreground">Quick Filters:</span>
        <button
          type="button"
          onClick={clearAllFilters}
          className={`rounded-full border px-2.5 py-1 transition ${
            !hasFilters
              ? "border-primary bg-primary/10 font-medium text-primary"
              : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground"
          }`}
        >
          All Issues
        </button>
        {user && !isGuest && (
          <button
            type="button"
            onClick={() => {
              setAssigneeId((prev) => (prev === user.id ? "" : user.id));
              setPage(1);
            }}
            className={`rounded-full border px-2.5 py-1 transition ${
              assigneeId === user.id
                ? "border-primary bg-primary/10 font-medium text-primary"
                : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground"
            }`}
          >
            Assigned to Me
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            setStatus((prev) => (prev === "OPEN" ? "" : "OPEN"));
            setPage(1);
          }}
          className={`rounded-full border px-2.5 py-1 transition ${
            status === "OPEN"
              ? "border-primary bg-primary/10 font-medium text-primary"
              : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground"
          }`}
        >
          Open
        </button>
        <button
          type="button"
          onClick={() => {
            setStatus((prev) => (prev === "IN_PROGRESS" ? "" : "IN_PROGRESS"));
            setPage(1);
          }}
          className={`rounded-full border px-2.5 py-1 transition ${
            status === "IN_PROGRESS"
              ? "border-primary bg-primary/10 font-medium text-primary"
              : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground"
          }`}
        >
          In Progress
        </button>
        <button
          type="button"
          onClick={() => {
            setPriority((prev) => (prev === "HIGHEST" ? "" : "HIGHEST"));
            setPage(1);
          }}
          className={`rounded-full border px-2.5 py-1 transition ${
            priority === "HIGHEST"
              ? "border-primary bg-primary/10 font-medium text-primary"
              : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground"
          }`}
        >
          Highest Priority
        </button>
        {hasFilters && (
          <button
            type="button"
            onClick={clearAllFilters}
            className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-muted-foreground hover:text-foreground"
          >
            <X className="h-3 w-3" />
            Reset
          </button>
        )}
      </div>

      {/* Filter Bar */}
      <FilterBar className="flex flex-wrap items-center gap-2.5">
        <SearchInput
          value={q}
          onValueChange={(val) => {
            setQ(val);
            setPage(1);
          }}
          placeholder="Search key, summary, description..."
          containerClassName="min-w-[200px] flex-1 basis-[220px]"
        />
        <Select
          aria-label="Filter by Type"
          value={issueType}
          onChange={(e) => {
            setIssueType(e.target.value);
            setPage(1);
          }}
          className="w-32 text-xs"
        >
          <option value="">All Types</option>
          <option value="EPIC">EPIC</option>
          <option value="STORY">STORY</option>
          <option value="TASK">TASK</option>
          <option value="BUG">BUG</option>
          <option value="SUBTASK">SUBTASK</option>
        </Select>
        <Select
          aria-label="Filter by Status"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
          className="w-36 text-xs"
        >
          <option value="">All Statuses</option>
          <option value="OPEN">OPEN</option>
          <option value="IN_PROGRESS">IN_PROGRESS</option>
          <option value="RESOLVED">RESOLVED</option>
          <option value="CLOSED">CLOSED</option>
        </Select>
        <Select
          aria-label="Filter by Priority"
          value={priority}
          onChange={(e) => {
            setPriority(e.target.value);
            setPage(1);
          }}
          className="w-36 text-xs"
        >
          <option value="">All Priorities</option>
          <option value="HIGHEST">HIGHEST</option>
          <option value="HIGH">HIGH</option>
          <option value="MEDIUM">MEDIUM</option>
          <option value="LOW">LOW</option>
          <option value="LOWEST">LOWEST</option>
        </Select>
        {canViewMembers && (
          <Select
            aria-label="Filter by Assignee"
            value={assigneeId}
            onChange={(e) => {
              setAssigneeId(e.target.value);
              setPage(1);
            }}
            className="w-40 text-xs"
          >
            <option value="">All Assignees</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.full_name}
              </option>
            ))}
          </Select>
        )}
        <Select
          aria-label="Filter by Label"
          value={labelId}
          onChange={(e) => {
            setLabelId(e.target.value);
            setPage(1);
          }}
          className="w-36 text-xs"
        >
          <option value="">All Labels</option>
          {labels.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Filter by Component"
          value={componentId}
          onChange={(e) => {
            setComponentId(e.target.value);
            setPage(1);
          }}
          className="w-40 text-xs"
        >
          <option value="">All Components</option>
          {components.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
        <div className="flex gap-1">
          <Select
            aria-label="Sort by"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="flex-1 text-xs"
          >
            <option value="updated_at">Updated</option>
            <option value="created_at">Created</option>
            <option value="priority">Priority</option>
            <option value="due_date">Due Date</option>
            <option value="issue_key">Key</option>
          </Select>
          <Button
            type="button"
            size="sm"
            variant="outline"
            aria-label="Toggle sort direction"
            onClick={() => setSortDir((d) => (d === "asc" ? "desc" : "asc"))}
          >
            {sortDir === "asc" ? "↑" : "↓"}
          </Button>
        </div>
        <label className="inline-flex items-center gap-1.5 text-xs text-muted-foreground sm:col-span-2">
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(e) => setIncludeArchived(e.target.checked)}
            className="rounded border-input accent-primary"
          />
          Show archived issues
        </label>
      </FilterBar>

      {actionMsg && (
        <div
          className={`rounded-lg border px-3.5 py-2 text-xs ${
            actionMsg.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200"
              : "border-destructive/30 bg-destructive/10 text-destructive"
          }`}
        >
          {actionMsg.text}
        </div>
      )}

      {/* Bulk Action Bar */}
      {selectedIds.length > 0 && (canMove || canAssign) && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/30 bg-primary/5 px-4 py-2.5 text-xs">
          <span className="inline-flex items-center gap-2 font-semibold text-foreground">
            <CheckSquare className="h-4 w-4 text-primary" />
            {selectedIds.length} issue{selectedIds.length > 1 ? "s" : ""} selected
          </span>
          <div className="flex flex-wrap items-center gap-2">
            {canMove && (
              <Select
                aria-label="Bulk status update"
                disabled={bulkBusy}
                value={bulkStatus}
                onChange={(e) => {
                  const val = e.target.value;
                  if (val) void applyBulkStatus(val as IssueStatus);
                }}
                className="h-8 w-40 text-xs"
              >
                <option value="">Set status...</option>
                <option value="OPEN">OPEN</option>
                <option value="IN_PROGRESS">IN_PROGRESS</option>
                <option value="RESOLVED">RESOLVED</option>
                <option value="CLOSED">CLOSED</option>
              </Select>
            )}
            {canAssign && (
              <Select
                aria-label="Bulk assignee update"
                disabled={bulkBusy}
                value={bulkAssignee}
                onChange={(e) => {
                  const val = e.target.value;
                  if (val) void applyBulkAssignee(val);
                }}
                className="h-8 w-44 text-xs"
              >
                <option value="">Assign to...</option>
                <option value="__UNASSIGN__">Unassigned</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name}
                  </option>
                ))}
              </Select>
            )}
            <Button
              type="button"
              size="xs"
              variant="ghost"
              disabled={bulkBusy}
              onClick={() => setSelectedIds([])}
            >
              Clear
            </Button>
          </div>
        </div>
      )}

      {isLoading ? (
        <TableSkeleton rows={6} cols={6} />
      ) : isError ? (
        <ErrorState
          message={error instanceof Error ? error.message : "Failed to load issues."}
          onRetry={() => void refetch()}
        />
      ) : !issuesPage || issuesPage.items.length === 0 ? (
        <EmptyState
          title="No issues match your current filters"
          description="Try clearing filters or create a new issue to start tracking work."
          action={
            hasFilters ? (
              <Button type="button" variant="outline" onClick={clearAllFilters}>
                Clear Filters
              </Button>
            ) : canCreate ? (
              <Button type="button" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" />
                Create Issue
              </Button>
            ) : undefined
          }
        />
      ) : layoutMode === "split" ? (
        <div className="grid gap-4 lg:grid-cols-12">
          <div className="space-y-2 lg:col-span-5">
            {items.map((iss) => {
              const selected = activeDetailIssue?.id === iss.id;
              return (
                <button
                  key={iss.id}
                  type="button"
                  onClick={() => setSelectedIssueId(iss.id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selected
                      ? "border-primary bg-primary/5 ring-1 ring-primary"
                      : "border-border bg-card hover:bg-muted/40"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-primary">
                      {iss.issue_key}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <IssuePriorityBadge priority={iss.priority} />
                      <IssueStatusBadge status={iss.status} />
                    </div>
                  </div>
                  <p className="mt-1.5 line-clamp-2 text-sm font-medium text-foreground">
                    {iss.summary}
                  </p>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-muted-foreground">
                    <IssueTypeBadge type={iss.issue_type} />
                    <span>{iss.assignee?.full_name || "Unassigned"}</span>
                  </div>
                </button>
              );
            })}
            <Pagination
              page={issuesPage.page}
              totalPages={issuesPage.total_pages}
              totalItems={issuesPage.total}
              onPageChange={setPage}
            />
          </div>

          {activeDetailIssue && (
            <Card className="lg:col-span-7 h-fit">
              <CardHeader className="border-b border-border pb-3.5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-primary">
                        {activeDetailIssue.issue_key}
                      </span>
                      <IssueTypeBadge type={activeDetailIssue.issue_type} />
                      {activeDetailIssue.is_archived && (
                        <Badge variant="destructive">ARCHIVED</Badge>
                      )}
                    </div>
                    <CardTitle className="mt-1.5 text-lg">{activeDetailIssue.summary}</CardTitle>
                  </div>
                  <Link to={`/projects/${projectId}/issues/${activeDetailIssue.id}${orgQuery}`}>
                    <Button size="sm" variant="outline">
                      Open Full View
                      <ExternalLink className="h-3.5 w-3.5" />
                    </Button>
                  </Link>
                </div>
              </CardHeader>
              <CardContent className="space-y-4 pt-4 text-sm">
                <div className="grid gap-3 rounded-lg border border-border bg-muted/25 p-3.5 text-xs sm:grid-cols-2">
                  <div>
                    <p className="mb-1 text-muted-foreground">Status</p>
                    {canMove && !activeDetailIssue.is_archived ? (
                      <Select
                        aria-label={`Detail status for ${activeDetailIssue.issue_key}`}
                        value={activeDetailIssue.status}
                        onChange={(e) =>
                          quickStatusMut.mutate({
                            id: activeDetailIssue.id,
                            nextStatus: e.target.value as IssueStatus,
                          })
                        }
                        className="h-8 text-xs"
                      >
                        <option value="OPEN">OPEN</option>
                        <option value="IN_PROGRESS">IN_PROGRESS</option>
                        <option value="RESOLVED">RESOLVED</option>
                        <option value="CLOSED">CLOSED</option>
                      </Select>
                    ) : (
                      <IssueStatusBadge status={activeDetailIssue.status} />
                    )}
                  </div>
                  <div>
                    <p className="mb-1 text-muted-foreground">Assignee</p>
                    {canAssign && !activeDetailIssue.is_archived ? (
                      <Select
                        aria-label={`Detail assignee for ${activeDetailIssue.issue_key}`}
                        value={activeDetailIssue.assignee_id || ""}
                        onChange={(e) =>
                          quickAssignMut.mutate({
                            id: activeDetailIssue.id,
                            targetAssignee: e.target.value || null,
                          })
                        }
                        className="h-8 text-xs"
                      >
                        <option value="">Unassigned</option>
                        {members.map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.full_name}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <span className="font-medium text-foreground">
                        {activeDetailIssue.assignee?.full_name || "Unassigned"}
                      </span>
                    )}
                  </div>
                  <div>
                    <p className="text-muted-foreground">Priority</p>
                    <div className="mt-1">
                      <IssuePriorityBadge priority={activeDetailIssue.priority} />
                    </div>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Reporter</p>
                    <p className="mt-1 font-medium text-foreground">
                      {activeDetailIssue.reporter?.full_name || "—"}
                    </p>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Due Date</p>
                    <p className="mt-1 font-medium text-foreground">
                      {activeDetailIssue.due_date || "—"}
                    </p>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Updated</p>
                    <p className="mt-1 font-medium text-foreground">
                      {formatRelativeTime(activeDetailIssue.updated_at)}
                    </p>
                  </div>
                </div>

                <div>
                  <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Description
                  </p>
                  <p className="whitespace-pre-wrap text-xs leading-relaxed text-foreground">
                    {activeDetailIssue.description || "No description provided."}
                  </p>
                </div>

                {activeDetailIssue.labels.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {activeDetailIssue.labels.map((l) => (
                      <Badge key={l.id} variant="outline">
                        {l.name}
                      </Badge>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      ) : (
        <DataTableContainer>
          <Table>
            <TableHeader>
              <TableRow>
                {(canMove || canAssign) && (
                  <TableHead className="w-8">
                    <input
                      type="checkbox"
                      aria-label="Select all issues on page"
                      checked={allOnPageSelected}
                      onChange={toggleSelectAll}
                      className="rounded border-input accent-primary"
                    />
                  </TableHead>
                )}
                <TableHead>Key</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Summary</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Priority</TableHead>
                <TableHead>Assignee</TableHead>
                <TableHead className="hidden xl:table-cell">Reporter</TableHead>
                <TableHead>Due Date</TableHead>
                <TableHead className="hidden lg:table-cell">Updated</TableHead>
              </TableRow>
            </TableHeader>
            <tbody>
              {items.map((iss) => (
                <TableRow key={iss.id}>
                  {(canMove || canAssign) && (
                    <TableCell>
                      <input
                        type="checkbox"
                        aria-label={`Select ${iss.issue_key}`}
                        checked={selectedIds.includes(iss.id)}
                        onChange={() => toggleRow(iss.id)}
                        className="rounded border-input accent-primary"
                      />
                    </TableCell>
                  )}
                  <TableCell className="font-mono text-xs font-semibold">
                    <Link
                      to={`/projects/${projectId}/issues/${iss.id}${orgQuery}`}
                      className="text-primary hover:underline"
                    >
                      {iss.issue_key}
                    </Link>
                    {iss.is_archived && (
                      <Badge variant="destructive" className="ml-1.5 text-[10px]">
                        ARCHIVED
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell>
                    <IssueTypeBadge type={iss.issue_type} />
                  </TableCell>
                  <TableCell className="font-medium text-foreground">
                    <Link
                      to={`/projects/${projectId}/issues/${iss.id}${orgQuery}`}
                      className="hover:text-primary"
                    >
                      {iss.summary}
                    </Link>
                    {iss.labels.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-1">
                        {iss.labels.map((l) => (
                          <span
                            key={l.id}
                            className="rounded-full border border-border bg-muted/50 px-1.5 py-0 text-[10px] text-muted-foreground"
                          >
                            {l.name}
                          </span>
                        ))}
                      </div>
                    )}
                  </TableCell>
                  <TableCell>
                    {canMove && !iss.is_archived ? (
                      <Select
                        aria-label={`Status for ${iss.issue_key}`}
                        value={iss.status}
                        onChange={(e) =>
                          quickStatusMut.mutate({
                            id: iss.id,
                            nextStatus: e.target.value as IssueStatus,
                          })
                        }
                        className="h-7 w-32 px-1.5 text-xs"
                      >
                        <option value="OPEN">OPEN</option>
                        <option value="IN_PROGRESS">IN_PROGRESS</option>
                        <option value="RESOLVED">RESOLVED</option>
                        <option value="CLOSED">CLOSED</option>
                      </Select>
                    ) : (
                      <IssueStatusBadge status={iss.status} />
                    )}
                  </TableCell>
                  <TableCell>
                    <IssuePriorityBadge priority={iss.priority} />
                  </TableCell>
                  <TableCell className="text-xs">
                    {canAssign && !iss.is_archived ? (
                      <Select
                        aria-label={`Assignee for ${iss.issue_key}`}
                        value={iss.assignee_id || ""}
                        onChange={(e) =>
                          quickAssignMut.mutate({
                            id: iss.id,
                            targetAssignee: e.target.value || null,
                          })
                        }
                        className="h-7 w-36 px-1.5 text-xs"
                      >
                        <option value="">Unassigned</option>
                        {members.map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.full_name}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <div className="flex items-center gap-1.5 text-muted-foreground">
                        {iss.assignee?.full_name && (
                          <Avatar name={iss.assignee.full_name} size="xs" />
                        )}
                        <span>{iss.assignee?.full_name || "Unassigned"}</span>
                      </div>
                    )}
                  </TableCell>
                  <TableCell className="hidden text-xs text-muted-foreground xl:table-cell">
                    {iss.reporter?.full_name || "—"}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {iss.due_date || "—"}
                  </TableCell>
                  <TableCell
                    className="hidden text-xs text-muted-foreground lg:table-cell"
                    title={new Date(iss.updated_at).toLocaleString()}
                  >
                    {formatRelativeTime(iss.updated_at)}
                  </TableCell>
                </TableRow>
              ))}
            </tbody>
          </Table>

          <Pagination
            page={issuesPage.page}
            totalPages={issuesPage.total_pages}
            totalItems={issuesPage.total}
            onPageChange={setPage}
          />
        </DataTableContainer>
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
        parentCandidates={items}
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
