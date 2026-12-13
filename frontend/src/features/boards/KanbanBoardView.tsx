import { FormEvent, useEffect, useState } from "react";
import {
  DndContext,
  DragEndEvent,
  DragOverlay,
  DragStartEvent,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { SortableContext, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus, Search, Settings2, Trash2 } from "lucide-react";
import { Link } from "react-router-dom";
import { IssuePriorityBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { IssuePriority, IssueRead, IssueType } from "@/types/stage3";
import type {
  BoardColumnIssuesRead,
  BoardFilterParams,
  BoardViewRead,
  BoardWarningRead,
} from "@/types/stage4";

interface KanbanBoardViewProps {
  orgId: string;
  projectId: string;
  boardId: string;
  permissions: string[];
  onSwitchToBacklog?: () => void;
}

function IssueCardContent({
  issue,
  orgId,
  projectId,
  isDragging = false,
}: {
  issue: IssueRead;
  orgId: string;
  projectId: string;
  isDragging?: boolean;
}) {
  return (
    <div
      className={`rounded-lg border border-border bg-card p-3.5 text-card-foreground shadow-xs transition ${
        isDragging ? "ring-2 ring-primary/50 shadow-lg" : "hover:border-primary/40"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <IssueTypeBadge type={issue.issue_type} />
          <Link
            to={`/projects/${projectId}/issues/${issue.id}?org=${encodeURIComponent(orgId)}`}
            className="font-mono text-xs font-semibold text-primary hover:underline"
            onPointerDown={(e) => e.stopPropagation()}
          >
            {issue.issue_key}
          </Link>
        </div>
        <div className="flex items-center gap-1">
          {issue.story_points != null && (
            <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
              {issue.story_points} pt
            </Badge>
          )}
          <IssuePriorityBadge priority={issue.priority} />
        </div>
      </div>
      <p className="mt-2 line-clamp-2 text-sm font-medium leading-snug text-foreground">
        {issue.summary}
      </p>
      {issue.labels.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {issue.labels.slice(0, 2).map((lbl) => (
            <span
              key={lbl.id}
              className="rounded border border-border bg-muted/60 px-1.5 py-0 text-[10px] font-medium text-muted-foreground"
            >
              {lbl.name}
            </span>
          ))}
        </div>
      )}
      <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border/60 pt-2 text-xs text-muted-foreground">
        <span className="truncate text-[11px]">
          {issue.assignee?.full_name || "Unassigned"}
        </span>
        {issue.assignee?.full_name && <Avatar name={issue.assignee.full_name} size="xs" />}
      </div>
    </div>
  );
}

function SortableIssueCard({
  issue,
  orgId,
  projectId,
  disabled,
}: {
  issue: IssueRead;
  orgId: string;
  projectId: string;
  disabled: boolean;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: issue.id,
    disabled,
  });
  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.4 : 1,
  };

  return (
    <div
      ref={setNodeRef}
      style={style}
      {...attributes}
      {...listeners}
      data-testid={`kanban-card-${issue.issue_key}`}
      className={disabled ? "cursor-default" : "cursor-grab active:cursor-grabbing"}
    >
      <IssueCardContent issue={issue} orgId={orgId} projectId={projectId} />
    </div>
  );
}

function KanbanColumnContainer({
  colData,
  orgId,
  projectId,
  canMove,
  onQuickStatusMove,
}: {
  colData: BoardColumnIssuesRead;
  orgId: string;
  projectId: string;
  canMove: boolean;
  onQuickStatusMove?: (issue: IssueRead, direction: "next") => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: `col:${colData.column.id}` });

  return (
    <div
      ref={setNodeRef}
      data-testid={`kanban-col-${colData.column.name}`}
      className={`flex min-h-[420px] min-w-[275px] flex-1 flex-col rounded-xl border p-3 transition ${
        isOver ? "border-primary bg-primary/5" : "border-border bg-muted/40"
      }`}
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-foreground">
            {colData.column.name}
          </h3>
          <Badge variant={colData.wip_exceeded ? "destructive" : "secondary"}>
            {colData.issue_count}
            {colData.column.wip_limit != null ? ` / ${colData.column.wip_limit}` : ""}
          </Badge>
        </div>
        {colData.wip_exceeded && (
          <span
            className="inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
            title="Soft WIP limit exceeded"
          >
            <AlertTriangle className="h-3 w-3" />
            WIP exceeded
          </span>
        )}
      </div>

      <SortableContext
        items={colData.issues.map((i) => i.id)}
        strategy={verticalListSortingStrategy}
      >
        <div className="flex flex-1 flex-col gap-2.5">
          {colData.issues.length === 0 ? (
            <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-border p-4 text-xs text-muted-foreground">
              Drop issues here
            </div>
          ) : (
            colData.issues.map((issue) => (
              <div key={issue.id} className="space-y-1">
                <SortableIssueCard
                  issue={issue}
                  orgId={orgId}
                  projectId={projectId}
                  disabled={!canMove}
                />
                {canMove && onQuickStatusMove && (
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => onQuickStatusMove(issue, "next")}
                      className="text-[10px] font-medium text-muted-foreground hover:text-primary"
                    >
                      Advance →
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </SortableContext>
    </div>
  );
}

export function KanbanBoardView({
  orgId,
  projectId,
  boardId,
  permissions,
  onSwitchToBacklog,
}: KanbanBoardViewProps) {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<BoardFilterParams>({});
  const [boardState, setBoardState] = useState<BoardViewRead | null>(null);
  const [activeIssue, setActiveIssue] = useState<IssueRead | null>(null);
  const [warnings, setWarnings] = useState<BoardWarningRead[]>([]);
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Quick issue creation & Board settings toggles
  const [showQuickCreate, setShowQuickCreate] = useState(false);
  const [quickSummary, setQuickSummary] = useState("");
  const [quickType, setQuickType] = useState<IssueType>("TASK");
  const [quickPriority, setQuickPriority] = useState<IssuePriority>("MEDIUM");
  const [quickPoints, setQuickPoints] = useState("");

  const [showSettings, setShowSettings] = useState(false);
  const [newColName, setNewColName] = useState("");
  const [newColWip, setNewColWip] = useState("");
  const [newColStatusId, setNewColStatusId] = useState("");

  const canMove = permissions.includes("project:move_issue");
  const canCreate = permissions.includes("project:create_issue");
  const canManageBoard = permissions.includes("project:manage_boards");
  const canViewMembers = permissions.includes("project:view_internal_comments");

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );

  const {
    data: viewData,
    isLoading,
    isError,
    error,
  } = useQuery({
    queryKey: ["board-view", orgId, boardId, filters],
    queryFn: () => stage4Api.getBoardView(orgId, boardId, filters),
    enabled: Boolean(orgId && boardId),
  });

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  useEffect(() => {
    if (viewData) {
      setBoardState(viewData);
      setWarnings(viewData.warnings);
    }
  }, [viewData]);

  const moveMutation = useMutation({
    mutationFn: (args: {
      payload: {
        issue_id: string;
        target_column_id: string;
        before_issue_id?: string | null;
        after_issue_id?: string | null;
        expected_version?: number;
      };
      snapshot: BoardViewRead;
    }) => stage4Api.moveBoardIssue(orgId, boardId, args.payload),
    onSuccess: (res) => {
      setWarnings(res.warnings);
      if (res.warnings.length > 0) {
        setBanner({ kind: "ok", text: res.warnings.map((w) => w.message).join(" ") });
      } else {
        setBanner(null);
      }
      queryClient.invalidateQueries({ queryKey: ["board-view", orgId, boardId] });
      queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
    },
    onError: (err, vars) => {
      setBoardState(vars.snapshot);
      setBanner({
        kind: "err",
        text: err instanceof Error ? err.message : "Issue move rejected by workflow rules.",
      });
    },
  });

  const quickCreateMutation = useMutation({
    mutationFn: () =>
      stage3Api.createIssue(orgId, projectId, {
        summary: quickSummary.trim(),
        issue_type: quickType,
        priority: quickPriority,
        story_points: quickPoints ? Number(quickPoints) : undefined,
        sprint_id: boardState?.active_sprint?.id ?? undefined,
      } as never),
    onSuccess: (created) => {
      setQuickSummary("");
      setQuickPoints("");
      setShowQuickCreate(false);
      setBanner({ kind: "ok", text: `Created ${created.issue_key}.` });
      queryClient.invalidateQueries({ queryKey: ["board-view", orgId, boardId] });
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Create failed." }),
  });

  const addColumnMutation = useMutation({
    mutationFn: () =>
      stage4Api.createColumn(orgId, boardId, {
        name: newColName.trim(),
        wip_limit: newColWip ? Number(newColWip) : null,
        status_ids: newColStatusId ? [newColStatusId] : [],
      }),
    onSuccess: () => {
      setNewColName("");
      setNewColWip("");
      setNewColStatusId("");
      setBanner({ kind: "ok", text: "Column added." });
      queryClient.invalidateQueries({ queryKey: ["board-view", orgId, boardId] });
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to add column." }),
  });

  const updateWipMutation = useMutation({
    mutationFn: ({ columnId, wip }: { columnId: string; wip: number | null }) =>
      stage4Api.updateColumn(orgId, boardId, columnId, {
        wip_limit: wip,
        clear_wip_limit: wip === null,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["board-view", orgId, boardId] });
    },
  });

  const deleteColumnMutation = useMutation({
    mutationFn: (columnId: string) => stage4Api.deleteColumn(orgId, boardId, columnId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["board-view", orgId, boardId] });
    },
  });

  const findColumnOfIssue = (view: BoardViewRead, issueId: string) =>
    view.columns.find((c) => c.issues.some((i) => i.id === issueId));

  const performOptimisticMove = (
    draggedIssue: IssueRead,
    targetColId: string,
    targetIndex: number,
  ) => {
    if (!boardState || !canMove) return;
    const snapshot = boardState;

    const srcCol = findColumnOfIssue(boardState, draggedIssue.id);
    const dstCol = boardState.columns.find((c) => c.column.id === targetColId);
    if (!srcCol || !dstCol) return;

    const nextSrcIssues = srcCol.issues.filter((i) => i.id !== draggedIssue.id);
    const baseDstIssues =
      srcCol.column.id === dstCol.column.id
        ? nextSrcIssues
        : dstCol.issues.filter((i) => i.id !== draggedIssue.id);

    const boundedIndex = Math.max(0, Math.min(targetIndex, baseDstIssues.length));
    const afterIssue = boundedIndex > 0 ? baseDstIssues[boundedIndex - 1] : null;
    const beforeIssue = boundedIndex < baseDstIssues.length ? baseDstIssues[boundedIndex] : null;

    const updatedDstIssues = [
      ...baseDstIssues.slice(0, boundedIndex),
      draggedIssue,
      ...baseDstIssues.slice(boundedIndex),
    ];

    const optimisticCols = boardState.columns.map((c) => {
      if (c.column.id === srcCol.column.id && c.column.id === dstCol.column.id) {
        return {
          ...c,
          issues: updatedDstIssues,
          issue_count: updatedDstIssues.length,
          wip_exceeded:
            c.column.wip_limit != null && updatedDstIssues.length > c.column.wip_limit,
        };
      }
      if (c.column.id === srcCol.column.id) {
        return {
          ...c,
          issues: nextSrcIssues,
          issue_count: nextSrcIssues.length,
          wip_exceeded: c.column.wip_limit != null && nextSrcIssues.length > c.column.wip_limit,
        };
      }
      if (c.column.id === dstCol.column.id) {
        return {
          ...c,
          issues: updatedDstIssues,
          issue_count: updatedDstIssues.length,
          wip_exceeded:
            c.column.wip_limit != null && updatedDstIssues.length > c.column.wip_limit,
        };
      }
      return c;
    });

    setBoardState({ ...boardState, columns: optimisticCols });
    moveMutation.mutate({
      payload: {
        issue_id: draggedIssue.id,
        target_column_id: targetColId,
        after_issue_id: afterIssue?.id ?? null,
        before_issue_id: beforeIssue?.id ?? null,
        expected_version: draggedIssue.version,
      },
      snapshot,
    });
  };

  const handleDragStart = (event: DragStartEvent) => {
    if (!boardState) return;
    const id = String(event.active.id);
    const col = findColumnOfIssue(boardState, id);
    setActiveIssue(col?.issues.find((i) => i.id === id) ?? null);
  };

  const handleDragEnd = (event: DragEndEvent) => {
    setActiveIssue(null);
    if (!boardState || !event.over || !canMove) return;

    const draggedId = String(event.active.id);
    const overId = String(event.over.id);
    if (draggedId === overId) return;

    const srcCol = findColumnOfIssue(boardState, draggedId);
    const draggedIssue = srcCol?.issues.find((i) => i.id === draggedId);
    if (!draggedIssue) return;

    if (overId.startsWith("col:")) {
      const targetColId = overId.slice(4);
      const dstCol = boardState.columns.find((c) => c.column.id === targetColId);
      if (!dstCol) return;
      performOptimisticMove(draggedIssue, targetColId, dstCol.issues.length);
      return;
    }

    const dstCol = findColumnOfIssue(boardState, overId);
    if (!dstCol) return;
    const targetIdx = dstCol.issues.findIndex((i) => i.id === overId);
    performOptimisticMove(draggedIssue, dstCol.column.id, targetIdx >= 0 ? targetIdx : dstCol.issues.length);
  };

  if (isLoading) return <p className="text-sm text-muted-foreground">Loading board columns...</p>;
  if (isError || !boardState) {
    return (
      <Card>
        <CardContent className="py-8 text-sm text-destructive">
          {error instanceof Error ? error.message : "Board unavailable."}
        </CardContent>
      </Card>
    );
  }

  const handleQuickCreate = (e: FormEvent) => {
    e.preventDefault();
    if (!quickSummary.trim()) return;
    quickCreateMutation.mutate();
  };

  const handleAddCol = (e: FormEvent) => {
    e.preventDefault();
    if (!newColName.trim()) return;
    addColumnMutation.mutate();
  };

  const isScrumWithoutSprint =
    boardState.board.board_type === "SCRUM" && !boardState.active_sprint;

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
            <Input
              className="h-8 w-52 pl-8 text-xs"
              placeholder="Filter board issues..."
              value={filters.q || ""}
              onChange={(e) => setFilters((f) => ({ ...f, q: e.target.value || undefined }))}
            />
          </div>
          <select
            aria-label="Filter by type"
            className="h-8 rounded-md border border-input bg-card px-2 text-xs text-foreground"
            value={filters.issue_type || ""}
            onChange={(e) =>
              setFilters((f) => ({ ...f, issue_type: (e.target.value as IssueType) || "" }))
            }
          >
            <option value="">All types</option>
            <option value="STORY">STORY</option>
            <option value="TASK">TASK</option>
            <option value="BUG">BUG</option>
            <option value="SUBTASK">SUBTASK</option>
          </select>
          <select
            aria-label="Filter by priority"
            className="h-8 rounded-md border border-input bg-card px-2 text-xs text-foreground"
            value={filters.priority || ""}
            onChange={(e) =>
              setFilters((f) => ({ ...f, priority: (e.target.value as IssuePriority) || "" }))
            }
          >
            <option value="">All priorities</option>
            <option value="HIGHEST">HIGHEST</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="LOW">LOW</option>
            <option value="LOWEST">LOWEST</option>
          </select>
          {canViewMembers && members.length > 0 && (
            <>
              <div className="hidden items-center -space-x-1 pl-1 sm:flex">
                {members.slice(0, 5).map((m) => {
                  const selected = filters.assignee_id === m.user_id;
                  return (
                    <button
                      key={m.user_id}
                      type="button"
                      title={`Filter by ${m.full_name}`}
                      onClick={() =>
                        setFilters((f) => ({
                          ...f,
                          assignee_id: selected ? undefined : m.user_id,
                        }))
                      }
                      className={`rounded-full transition ${
                        selected ? "ring-2 ring-primary ring-offset-1" : "hover:scale-105"
                      }`}
                    >
                      <Avatar name={m.full_name} size="xs" />
                    </button>
                  );
                })}
              </div>
              <select
                aria-label="Filter by assignee"
                className="h-8 rounded-md border border-input bg-card px-2 text-xs text-foreground"
                value={filters.assignee_id || ""}
                onChange={(e) =>
                  setFilters((f) => ({ ...f, assignee_id: e.target.value || undefined }))
                }
              >
                <option value="">All assignees</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {boardState.active_sprint && (
            <Badge variant="success">
              Active Sprint: {boardState.active_sprint.name}
            </Badge>
          )}
          {canCreate && !isScrumWithoutSprint && (
            <Button size="sm" variant="outline" onClick={() => setShowQuickCreate((v) => !v)}>
              <Plus className="mr-1 h-3.5 w-3.5" />
              Quick Issue
            </Button>
          )}
          {canManageBoard && (
            <Button size="sm" variant="outline" onClick={() => setShowSettings((v) => !v)}>
              <Settings2 className="mr-1 h-3.5 w-3.5" />
              Board Columns
            </Button>
          )}
        </div>
      </div>

      {/* Banners & Soft WIP Warnings */}
      {warnings.length > 0 && (
        <div
          data-testid="wip-warning-banner"
          className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 dark:border-amber-800/70 dark:bg-amber-950/50 dark:text-amber-200"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
          <div>
            <p className="font-semibold">Soft WIP Warning</p>
            {warnings.map((w) => (
              <p key={w.column_id}>{w.message}</p>
            ))}
          </div>
        </div>
      )}

      {banner && (
        <div
          data-testid="board-banner"
          className={`rounded-lg border px-3.5 py-2.5 text-xs ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200"
              : "border-destructive/30 bg-destructive/10 text-destructive"
          }`}
        >
          {banner.text}
        </div>
      )}

      {/* Quick Issue Form */}
      {showQuickCreate && canCreate && (
        <Card>
          <CardContent className="pt-4">
            <form onSubmit={handleQuickCreate} className="grid gap-2 sm:grid-cols-6">
              <Input
                className="sm:col-span-2"
                placeholder="Issue summary..."
                value={quickSummary}
                onChange={(e) => setQuickSummary(e.target.value)}
                required
              />
              <select
                className="h-9 rounded-md border border-input bg-card px-2 text-sm text-foreground"
                value={quickType}
                onChange={(e) => setQuickType(e.target.value as IssueType)}
              >
                <option value="TASK">TASK</option>
                <option value="STORY">STORY</option>
                <option value="BUG">BUG</option>
              </select>
              <select
                className="h-9 rounded-md border border-input bg-card px-2 text-sm text-foreground"
                value={quickPriority}
                onChange={(e) => setQuickPriority(e.target.value as IssuePriority)}
              >
                <option value="HIGHEST">HIGHEST</option>
                <option value="HIGH">HIGH</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="LOW">LOW</option>
              </select>
              <Input
                type="number"
                min={0}
                step="0.5"
                placeholder="Points"
                value={quickPoints}
                onChange={(e) => setQuickPoints(e.target.value)}
              />
              <Button type="submit" size="sm" disabled={quickCreateMutation.isPending}>
                Create
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      {/* Column & WIP Configuration Drawer */}
      {showSettings && canManageBoard && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Column & Soft WIP Configuration</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="grid gap-2 md:grid-cols-3">
              {boardState.columns.map((c) => (
                <div key={c.column.id} className="flex items-center justify-between rounded border p-2.5">
                  <div>
                    <p className="text-xs font-semibold">{c.column.name}</p>
                    <p className="text-[11px] text-muted-foreground">
                      WIP limit: {c.column.wip_limit ?? "None"}
                    </p>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        updateWipMutation.mutate({
                          columnId: c.column.id,
                          wip: c.column.wip_limit ? c.column.wip_limit + 1 : 3,
                        })
                      }
                    >
                      WIP {c.column.wip_limit ? "+1" : "=3"}
                    </Button>
                    {c.column.wip_limit != null && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => updateWipMutation.mutate({ columnId: c.column.id, wip: null })}
                      >
                        Clear
                      </Button>
                    )}
                    {boardState.columns.length > 1 && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => deleteColumnMutation.mutate(c.column.id)}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-destructive" />
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <form onSubmit={handleAddCol} className="flex flex-wrap gap-2">
              <Input
                className="w-48"
                placeholder="New column name"
                value={newColName}
                onChange={(e) => setNewColName(e.target.value)}
                required
              />
              <Input
                type="number"
                min={1}
                className="w-32"
                placeholder="WIP limit"
                value={newColWip}
                onChange={(e) => setNewColWip(e.target.value)}
              />
              <select
                className="h-9 rounded-md border border-input bg-card px-2 text-xs text-foreground"
                value={newColStatusId}
                onChange={(e) => setNewColStatusId(e.target.value)}
              >
                <option value="">Map workflow status...</option>
                {boardState.workflow.statuses.map((st) => (
                  <option key={st.id} value={st.id}>
                    {st.name} ({st.status_key})
                  </option>
                ))}
              </select>
              <Button type="submit" size="sm" disabled={addColumnMutation.isPending}>
                Add Column
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      {/* Scrum empty sprint state */}
      {isScrumWithoutSprint ? (
        <Card>
          <CardContent className="space-y-3 py-10 text-center">
            <p className="text-sm font-medium text-foreground">
              No active sprint is currently running on "{boardState.board.name}".
            </p>
            <p className="text-xs text-muted-foreground">
              Plan issues and start a sprint from the Backlog view to populate the active Scrum board.
            </p>
            {onSwitchToBacklog && (
              <Button size="sm" onClick={onSwitchToBacklog}>
                Go to Backlog & Sprints
              </Button>
            )}
          </CardContent>
        </Card>
      ) : (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCorners}
          onDragStart={handleDragStart}
          onDragEnd={handleDragEnd}
        >
          <div className="flex gap-4 overflow-x-auto pb-2">
            {boardState.columns.map((colData, idx) => (
              <KanbanColumnContainer
                key={colData.column.id}
                colData={colData}
                orgId={orgId}
                projectId={projectId}
                canMove={canMove}
                onQuickStatusMove={
                  idx < boardState.columns.length - 1
                    ? (iss) =>
                        performOptimisticMove(
                          iss,
                          boardState.columns[idx + 1].column.id,
                          boardState.columns[idx + 1].issues.length,
                        )
                    : undefined
                }
              />
            ))}
          </div>
          <DragOverlay>
            {activeIssue ? (
              <div className="w-[260px]">
                <IssueCardContent
                  issue={activeIssue}
                  orgId={orgId}
                  projectId={projectId}
                  isDragging
                />
              </div>
            ) : null}
          </DragOverlay>
        </DndContext>
      )}
    </div>
  );
}
