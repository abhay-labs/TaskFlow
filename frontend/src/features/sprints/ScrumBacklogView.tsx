import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Play,
  Plus,
  Search,
  XCircle,
} from "lucide-react";
import { Link } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import type { IssuePriority, IssueRead, IssueType } from "@/types/stage3";
import type { BoardFilterParams, SprintRead } from "@/types/stage4";

interface ScrumBacklogViewProps {
  orgId: string;
  projectId: string;
  boardId: string;
  permissions: string[];
  onSwitchToActiveBoard?: () => void;
}

export function ScrumBacklogView({
  orgId,
  projectId,
  boardId,
  permissions,
  onSwitchToActiveBoard,
}: ScrumBacklogViewProps) {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<BoardFilterParams>({});
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Create Sprint state
  const [sprintName, setSprintName] = useState("");
  const [sprintGoal, setSprintGoal] = useState("");
  const [sprintStart, setSprintStart] = useState("");
  const [sprintEnd, setSprintEnd] = useState("");

  // Quick Backlog Issue form
  const [newSummary, setNewSummary] = useState("");
  const [newType, setNewType] = useState<IssueType>("STORY");
  const [newPriority, setNewPriority] = useState<IssuePriority>("MEDIUM");
  const [newPoints, setNewPoints] = useState("");

  // Complete Sprint dialog state
  const [completingSprint, setCompletingSprint] = useState<SprintRead | null>(null);
  const [rolloverAction, setRolloverAction] = useState<"BACKLOG" | "MOVE_TO_SPRINT">("BACKLOG");
  const [rolloverSprintId, setRolloverSprintId] = useState<string>("");

  const canManageSprints = permissions.includes("project:manage_sprints");
  const canCreate = permissions.includes("project:create_issue");
  const canMove = permissions.includes("project:move_issue");

  const { data: overview, isLoading, isError, error } = useQuery({
    queryKey: ["board-backlog", orgId, boardId, filters],
    queryFn: () => stage4Api.getBacklog(orgId, boardId, filters),
    enabled: Boolean(orgId && boardId),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["board-backlog", orgId, boardId] });
    queryClient.invalidateQueries({ queryKey: ["board-view", orgId, boardId] });
  };

  const createSprintMutation = useMutation({
    mutationFn: () =>
      stage4Api.createSprint(orgId, boardId, {
        name: sprintName.trim(),
        goal: sprintGoal.trim() || undefined,
        start_date: sprintStart || null,
        end_date: sprintEnd || null,
      }),
    onSuccess: (s) => {
      setSprintName("");
      setSprintGoal("");
      setSprintStart("");
      setSprintEnd("");
      setBanner({ kind: "ok", text: `Sprint '${s.name}' created.` });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Create sprint failed." }),
  });

  const startSprintMutation = useMutation({
    mutationFn: (sprintId: string) => stage4Api.startSprint(orgId, sprintId, {}),
    onSuccess: (s) => {
      setBanner({ kind: "ok", text: `Sprint '${s.name}' started.` });
      invalidate();
      onSwitchToActiveBoard?.();
    },
    onError: (e) =>
      setBanner({
        kind: "err",
        text: e instanceof Error ? e.message : "Only one active sprint allowed per Scrum board.",
      }),
  });

  const completeSprintMutation = useMutation({
    mutationFn: () =>
      stage4Api.completeSprint(orgId, completingSprint!.id, {
        incomplete_action: rolloverAction,
        target_sprint_id: rolloverAction === "MOVE_TO_SPRINT" ? rolloverSprintId : null,
      }),
    onSuccess: (res) => {
      setCompletingSprint(null);
      setBanner({
        kind: "ok",
        text: `Completed '${res.sprint.name}' (${res.statistics.completed_issues}/${res.statistics.total_issues} issues done, ${res.moved_incomplete_count} rolled over).`,
      });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to complete sprint." }),
  });

  const cancelSprintMutation = useMutation({
    mutationFn: (sprintId: string) => stage4Api.cancelSprint(orgId, sprintId),
    onSuccess: (s) => {
      setBanner({ kind: "ok", text: `Sprint '${s.name}' cancelled; issues returned to backlog.` });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Cancel failed." }),
  });

  const allocateMutation = useMutation({
    mutationFn: ({ sprintId, issueId }: { sprintId: string | null; issueId: string }) =>
      stage4Api.allocateSprintIssues(orgId, boardId, {
        sprint_id: sprintId,
        issue_ids: [issueId],
      }),
    onSuccess: () => {
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Allocation failed." }),
  });

  const reorderMutation = useMutation({
    mutationFn: (payload: {
      issue_id: string;
      before_issue_id?: string | null;
      after_issue_id?: string | null;
      sprint_id?: string | null;
    }) => stage4Api.reorderBacklog(orgId, boardId, payload),
    onSuccess: () => invalidate(),
  });

  const quickCreateMutation = useMutation({
    mutationFn: () =>
      stage3Api.createIssue(orgId, projectId, {
        summary: newSummary.trim(),
        issue_type: newType,
        priority: newPriority,
        story_points: newPoints ? Number(newPoints) : undefined,
      } as never),
    onSuccess: (created) => {
      setNewSummary("");
      setNewPoints("");
      setBanner({ kind: "ok", text: `Added ${created.issue_key} to backlog.` });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Issue creation failed." }),
  });

  if (isLoading) return <p className="text-sm text-muted-foreground">Loading Scrum backlog...</p>;
  if (isError || !overview) {
    return (
      <Card>
        <CardContent className="py-8 text-sm text-destructive">
          {error instanceof Error ? error.message : "Backlog unavailable."}
        </CardContent>
      </Card>
    );
  }

  const hasActiveSprint = overview.sprints.some((s) => s.status === "ACTIVE");
  const plannedSprints = overview.sprints.filter((s) => s.status === "PLANNED");

  const nudgeIssue = (
    list: IssueRead[],
    idx: number,
    direction: "up" | "down",
    sprintId: string | null,
  ) => {
    const issue = list[idx];
    if (!issue) return;
    if (direction === "up" && idx > 0) {
      reorderMutation.mutate({
        issue_id: issue.id,
        before_issue_id: list[idx - 1].id,
        after_issue_id: idx > 1 ? list[idx - 2].id : null,
        sprint_id: sprintId,
      });
    } else if (direction === "down" && idx < list.length - 1) {
      reorderMutation.mutate({
        issue_id: issue.id,
        after_issue_id: list[idx + 1].id,
        before_issue_id: idx + 2 < list.length ? list[idx + 2].id : null,
        sprint_id: sprintId,
      });
    }
  };

  const handleCreateSprint = (e: FormEvent) => {
    e.preventDefault();
    if (!sprintName.trim()) return;
    createSprintMutation.mutate();
  };

  const handleQuickCreate = (e: FormEvent) => {
    e.preventDefault();
    if (!newSummary.trim()) return;
    quickCreateMutation.mutate();
  };

  return (
    <div className="space-y-6">
      {banner && (
        <div
          data-testid="scrum-banner"
          className={`rounded-lg border px-3.5 py-2.5 text-xs ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200"
              : "border-destructive/30 bg-destructive/10 text-destructive"
          }`}
        >
          {banner.text}
        </div>
      )}

      {/* Search + Create Sprint */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-3 shadow-xs">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            className="h-8 w-64 pl-8 text-xs"
            placeholder="Search backlog or sprints..."
            value={filters.q || ""}
            onChange={(e) => setFilters((f) => ({ ...f, q: e.target.value || undefined }))}
          />
        </div>
        {canManageSprints && (
          <form onSubmit={handleCreateSprint} className="flex flex-wrap items-center gap-2">
            <Input
              className="h-8 w-44 text-xs"
              placeholder="Sprint name (e.g. Sprint 4)"
              value={sprintName}
              onChange={(e) => setSprintName(e.target.value)}
              required
            />
            <Input
              className="h-8 w-44 text-xs"
              placeholder="Sprint goal (optional)"
              value={sprintGoal}
              onChange={(e) => setSprintGoal(e.target.value)}
            />
            <Input
              type="date"
              className="h-8 w-36 text-xs"
              aria-label="Sprint start date"
              value={sprintStart}
              onChange={(e) => setSprintStart(e.target.value)}
            />
            <Input
              type="date"
              className="h-8 w-36 text-xs"
              aria-label="Sprint end date"
              value={sprintEnd}
              onChange={(e) => setSprintEnd(e.target.value)}
            />
            <Button type="submit" size="sm" disabled={createSprintMutation.isPending}>
              <Plus className="mr-1 h-3.5 w-3.5" />
              Create Sprint
            </Button>
          </form>
        )}
      </div>

      {/* Complete Sprint Dialog */}
      {completingSprint && (
        <Card className="border-primary/40 bg-primary/5">
          <CardHeader>
            <CardTitle className="text-base">Complete Sprint: {completingSprint.name}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-xs text-muted-foreground">
              {completingSprint.issue_count} total issues · {completingSprint.completed_story_points}{" "}
              / {completingSprint.total_story_points} story points done. Choose where unfinished
              issues should go:
            </p>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <label className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name="rollover"
                  checked={rolloverAction === "BACKLOG"}
                  onChange={() => setRolloverAction("BACKLOG")}
                />
                Move incomplete issues to Product Backlog
              </label>
              {plannedSprints.length > 0 && (
                <label className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="rollover"
                    checked={rolloverAction === "MOVE_TO_SPRINT"}
                    onChange={() => {
                      setRolloverAction("MOVE_TO_SPRINT");
                      if (!rolloverSprintId) setRolloverSprintId(plannedSprints[0].id);
                    }}
                  />
                  Roll over to Planned Sprint:
                  <select
                    className="ml-1 rounded border border-input bg-card px-2 py-1 text-foreground"
                    value={rolloverSprintId}
                    onChange={(e) => setRolloverSprintId(e.target.value)}
                  >
                    {plannedSprints.map((ps) => (
                      <option key={ps.id} value={ps.id}>
                        {ps.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            <div className="flex gap-2">
              <Button
                size="sm"
                onClick={() => completeSprintMutation.mutate()}
                disabled={completeSprintMutation.isPending}
              >
                Confirm Complete Sprint
              </Button>
              <Button size="sm" variant="outline" onClick={() => setCompletingSprint(null)}>
                Cancel
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Active & Planned Sprints */}
      {overview.sprints.map((sp) => (
        <Card key={sp.id} data-testid={`sprint-card-${sp.name}`}>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
            <div>
              <div className="flex items-center gap-2">
                <CardTitle className="text-base">{sp.name}</CardTitle>
                <Badge variant={sp.status === "ACTIVE" ? "default" : "secondary"}>{sp.status}</Badge>
                <span className="text-xs text-muted-foreground">
                  {sp.issue_count} issues · {sp.completed_story_points}/{sp.total_story_points} pts
                </span>
              </div>
              {sp.goal && <p className="mt-1 text-xs text-muted-foreground">Goal: {sp.goal}</p>}
            </div>

            {canManageSprints && (
              <div className="flex flex-wrap gap-2">
                {sp.status === "PLANNED" && (
                  <Button
                    size="sm"
                    disabled={hasActiveSprint || startSprintMutation.isPending}
                    title={
                      hasActiveSprint
                        ? "Maximum one active sprint allowed per Scrum board"
                        : "Start Sprint"
                    }
                    onClick={() => startSprintMutation.mutate(sp.id)}
                  >
                    <Play className="mr-1 h-3.5 w-3.5" />
                    Start Sprint
                  </Button>
                )}
                {sp.status === "ACTIVE" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setRolloverAction("BACKLOG");
                      setRolloverSprintId(plannedSprints[0]?.id || "");
                      setCompletingSprint(sp);
                    }}
                  >
                    <CheckCircle2 className="mr-1 h-3.5 w-3.5" />
                    Complete Sprint
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => cancelSprintMutation.mutate(sp.id)}
                >
                  <XCircle className="mr-1 h-3.5 w-3.5 text-destructive" />
                  Cancel
                </Button>
              </div>
            )}
          </CardHeader>
          <CardContent className="space-y-2">
            {sp.issues.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border py-4 text-center text-xs text-muted-foreground">
                No issues in this sprint yet. Move issues from the Backlog below.
              </p>
            ) : (
              sp.issues.map((iss, idx) => (
                <div
                  key={iss.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 py-2 text-xs hover:bg-muted/35"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      to={`/projects/${projectId}/issues/${iss.id}?org=${encodeURIComponent(orgId)}`}
                      className="font-mono font-semibold text-primary hover:underline"
                    >
                      {iss.issue_key}
                    </Link>
                    <IssueTypeBadge type={iss.issue_type} />
                    <span className="font-medium text-foreground">{iss.summary}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <IssueStatusBadge status={iss.status} />
                    <IssuePriorityBadge priority={iss.priority} />
                    {iss.story_points != null && (
                      <Badge variant="outline">{iss.story_points} pt</Badge>
                    )}
                    {canMove && (
                      <div className="flex items-center gap-1">
                        <Button
                          size="sm"
                          variant="outline"
                          aria-label="Move up"
                          disabled={idx === 0}
                          onClick={() => nudgeIssue(sp.issues, idx, "up", sp.id)}
                        >
                          <ArrowUp className="h-3 w-3" />
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          aria-label="Move down"
                          disabled={idx === sp.issues.length - 1}
                          onClick={() => nudgeIssue(sp.issues, idx, "down", sp.id)}
                        >
                          <ArrowDown className="h-3 w-3" />
                        </Button>
                      </div>
                    )}
                    {canManageSprints && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() =>
                          allocateMutation.mutate({ sprintId: null, issueId: iss.id })
                        }
                      >
                        To Backlog
                      </Button>
                    )}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      ))}

      {/* Product Backlog */}
      <Card data-testid="backlog-section">
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <CardTitle className="text-base">
            Product Backlog ({overview.backlog_issues.length})
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {canCreate && (
            <form onSubmit={handleQuickCreate} className="grid gap-2 sm:grid-cols-6">
              <Input
                className="sm:col-span-2"
                placeholder="Quick add backlog item..."
                value={newSummary}
                onChange={(e) => setNewSummary(e.target.value)}
                required
              />
              <select
                className="h-9 rounded-md border border-input bg-card px-2 text-xs text-foreground"
                value={newType}
                onChange={(e) => setNewType(e.target.value as IssueType)}
              >
                <option value="STORY">STORY</option>
                <option value="TASK">TASK</option>
                <option value="BUG">BUG</option>
              </select>
              <select
                className="h-9 rounded-md border border-input bg-card px-2 text-xs text-foreground"
                value={newPriority}
                onChange={(e) => setNewPriority(e.target.value as IssuePriority)}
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
                value={newPoints}
                onChange={(e) => setNewPoints(e.target.value)}
              />
              <Button type="submit" size="sm" disabled={quickCreateMutation.isPending}>
                <Plus className="mr-1 h-3.5 w-3.5" />
                Add Item
              </Button>
            </form>
          )}

          {overview.backlog_issues.length === 0 ? (
            <p className="rounded border border-dashed py-6 text-center text-xs text-muted-foreground">
              Backlog is empty. Create issues above or move items back from a sprint.
            </p>
          ) : (
            <div className="space-y-2">
              {overview.backlog_issues.map((iss, idx) => (
                <div
                  key={iss.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 py-2 text-xs hover:bg-muted/35"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      to={`/projects/${projectId}/issues/${iss.id}?org=${encodeURIComponent(orgId)}`}
                      className="font-mono font-semibold text-primary hover:underline"
                    >
                      {iss.issue_key}
                    </Link>
                    <IssueTypeBadge type={iss.issue_type} />
                    <span className="font-medium text-foreground">{iss.summary}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <IssueStatusBadge status={iss.status} />
                    <IssuePriorityBadge priority={iss.priority} />
                    {iss.story_points != null && (
                      <Badge variant="outline">{iss.story_points} pt</Badge>
                    )}
                    {canMove && (
                      <div className="flex items-center gap-1">
                        <Button
                          size="sm"
                          variant="outline"
                          aria-label="Move backlog item up"
                          disabled={idx === 0}
                          onClick={() => nudgeIssue(overview.backlog_issues, idx, "up", null)}
                        >
                          <ArrowUp className="h-3 w-3" />
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          aria-label="Move backlog item down"
                          disabled={idx === overview.backlog_issues.length - 1}
                          onClick={() => nudgeIssue(overview.backlog_issues, idx, "down", null)}
                        >
                          <ArrowDown className="h-3 w-3" />
                        </Button>
                      </div>
                    )}
                    {canManageSprints && overview.sprints.length > 0 && (
                      <select
                        aria-label={`Assign ${iss.issue_key} to sprint`}
                        className="h-7 rounded border border-input bg-card px-2 text-xs text-foreground"
                        defaultValue=""
                        onChange={(e) => {
                          if (e.target.value) {
                            allocateMutation.mutate({
                              sprintId: e.target.value,
                              issueId: iss.id,
                            });
                            e.target.value = "";
                          }
                        }}
                      >
                        <option value="">Move to sprint...</option>
                        {overview.sprints.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name} ({s.status})
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Sprint History */}
      {overview.completed_sprints.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              Sprint History ({overview.completed_sprints.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {overview.completed_sprints.map((cs) => (
              <div
                key={cs.id}
                className="flex flex-wrap items-center justify-between rounded-md border px-3 py-2 text-xs"
              >
                <div className="flex items-center gap-2">
                  <span className="font-semibold">{cs.name}</span>
                  <Badge variant="outline">{cs.status}</Badge>
                </div>
                <span className="text-muted-foreground">
                  {cs.completed_story_points}/{cs.total_story_points} story points completed ({cs.issue_count} items)
                </span>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
