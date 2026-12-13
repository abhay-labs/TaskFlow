import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Download, Flame, Gauge } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  SprintBurndownChartCard,
  SprintVelocityChartCard,
} from "@/features/reports/components/TrendCharts";
import { stage4Api } from "@/services/stage4-api";
import { stage7ReportsApi } from "@/services/stage7-api";
import type { CsvReportType, ReportFilterParams } from "@/types/stage7";

interface SprintAnalyticsViewProps {
  orgId: string;
  projectId: string;
  initialBoardId?: string;
  initialSprintId?: string;
  canExport?: boolean;
  filters: ReportFilterParams;
  onExport?: (
    reportType: CsvReportType,
    extra?: { boardId?: string; sprintId?: string },
  ) => void;
  isExporting?: boolean;
}

export function SprintAnalyticsView({
  orgId,
  projectId,
  initialBoardId,
  initialSprintId,
  canExport = false,
  onExport,
  isExporting = false,
}: SprintAnalyticsViewProps) {
  const { data: boards = [], isLoading: boardsLoading } = useQuery({
    queryKey: ["project-boards", orgId, projectId],
    queryFn: () => stage4Api.listBoards(orgId, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const scrumBoards = boards.filter((b) => b.board_type === "SCRUM");
  const candidateBoards = scrumBoards.length > 0 ? scrumBoards : boards;

  const [selectedBoardId, setSelectedBoardId] = useState<string>(initialBoardId || "");
  useEffect(() => {
    if (initialBoardId && candidateBoards.some((b) => b.id === initialBoardId)) {
      setSelectedBoardId(initialBoardId);
      return;
    }
    if (!selectedBoardId && candidateBoards.length > 0) {
      setSelectedBoardId(candidateBoards[0].id);
    }
  }, [candidateBoards, initialBoardId, selectedBoardId]);

  const {
    data: velocity,
    isLoading: velLoading,
    isError: velError,
    error: velErrObj,
  } = useQuery({
    queryKey: ["report-velocity", orgId, selectedBoardId],
    queryFn: () => stage7ReportsApi.getBoardVelocity(orgId, selectedBoardId, 10, true),
    enabled: Boolean(orgId && selectedBoardId),
  });

  const sprintOptions = velocity?.items || [];
  const [selectedSprintId, setSelectedSprintId] = useState<string>(initialSprintId || "");
  useEffect(() => {
    if (initialSprintId && sprintOptions.some((s) => s.sprint_id === initialSprintId)) {
      setSelectedSprintId(initialSprintId);
      return;
    }
    if (sprintOptions.length > 0 && !sprintOptions.some((s) => s.sprint_id === selectedSprintId)) {
      const active = sprintOptions.find((s) => s.status === "ACTIVE");
      setSelectedSprintId((active || sprintOptions[sprintOptions.length - 1]).sprint_id);
    }
  }, [initialSprintId, selectedSprintId, sprintOptions]);

  const { data: burndown, isLoading: burnLoading } = useQuery({
    queryKey: ["report-burndown", orgId, selectedSprintId],
    queryFn: () => stage7ReportsApi.getSprintBurndown(orgId, selectedSprintId),
    enabled: Boolean(orgId && selectedSprintId),
  });

  const { data: progress, isLoading: progLoading } = useQuery({
    queryKey: ["report-sprint-progress", orgId, selectedSprintId],
    queryFn: () => stage7ReportsApi.getSprintProgress(orgId, selectedSprintId),
    enabled: Boolean(orgId && selectedSprintId),
  });

  if (boardsLoading) {
    return <p className="py-6 text-sm text-muted-foreground">Loading project boards...</p>;
  }

  if (candidateBoards.length === 0) {
    return (
      <Card>
        <CardContent className="py-10 text-center text-sm text-muted-foreground">
          No accessible boards found in this project.
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-xs">
            <span className="font-medium text-muted-foreground">Board</span>
            <select
              aria-label="Select board"
              className="h-8 rounded-md border border-input bg-card px-2.5 text-xs text-foreground"
              value={selectedBoardId}
              onChange={(e) => {
                setSelectedBoardId(e.target.value);
                setSelectedSprintId("");
              }}
            >
              {candidateBoards.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name} ({b.board_type})
                </option>
              ))}
            </select>
          </div>

          {sprintOptions.length > 0 && (
            <div className="flex items-center gap-2 text-xs">
              <span className="font-medium text-muted-foreground">Sprint</span>
              <select
                aria-label="Select sprint"
                className="h-8 rounded-md border border-input bg-card px-2.5 text-xs text-foreground"
                value={selectedSprintId}
                onChange={(e) => setSelectedSprintId(e.target.value)}
              >
                {sprintOptions.map((s) => (
                  <option key={s.sprint_id} value={s.sprint_id}>
                    {s.sprint_name} ({s.status})
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {canExport && onExport && selectedBoardId && (
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={isExporting}
              onClick={() => onExport("sprint_velocity", { boardId: selectedBoardId })}
            >
              <Download className="h-3.5 w-3.5" />
              Velocity CSV
            </Button>
            {selectedSprintId && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={isExporting}
                onClick={() => onExport("sprint_burndown", { sprintId: selectedSprintId })}
              >
                <Download className="h-3.5 w-3.5" />
                Burndown CSV
              </Button>
            )}
          </div>
        )}
      </div>

      {velError && (
        <Card className="border-destructive/30 bg-destructive/10">
          <CardContent className="py-4 text-sm text-destructive">
            {velErrObj instanceof Error ? velErrObj.message : "Failed to load sprint velocity report."}
          </CardContent>
        </Card>
      )}

      {progress && !progLoading && (
        <Card>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-2">
            <div>
              <div className="flex items-center gap-2">
                <CardTitle className="flex items-center gap-1.5 text-base">
                  <Gauge className="h-4 w-4 text-primary" />
                  Sprint Progress — {progress.sprint_name}
                </CardTitle>
                <Badge variant={progress.sprint_status === "ACTIVE" ? "default" : "secondary"}>
                  {progress.sprint_status}
                </Badge>
                {progress.is_overdue && <Badge variant="destructive">OVERDUE</Badge>}
              </div>
              {progress.goal && (
                <p className="mt-1 text-xs text-muted-foreground">Goal: {progress.goal}</p>
              )}
            </div>
            <div className="text-right text-xs text-muted-foreground">
              <p>{progress.days_elapsed}d elapsed · {progress.days_remaining}d remaining</p>
              <p>Scope +{progress.scope_added_count} / -{progress.scope_removed_count}</p>
            </div>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-5">
              <div className="rounded-lg border border-border bg-muted/40 p-2.5">
                <p className="text-muted-foreground">Done / Total Issues</p>
                <p className="mt-0.5 text-lg font-bold tabular-nums text-foreground">
                  {progress.done_issues} / {progress.total_issues}
                </p>
                <p className="text-[11px] text-emerald-700 dark:text-emerald-400">
                  {progress.completion_percent}% issues
                </p>
              </div>
              <div className="rounded-lg border border-border bg-muted/40 p-2.5">
                <p className="text-muted-foreground">Story Points</p>
                <p className="mt-0.5 text-lg font-bold tabular-nums text-primary">
                  {progress.completed_story_points} / {progress.total_story_points}
                </p>
                <p className="text-[11px] text-muted-foreground">{progress.points_completion_percent}% pts</p>
              </div>
              <div className="rounded-lg border border-border bg-muted/40 p-2.5">
                <p className="text-muted-foreground">In Progress</p>
                <p className="mt-0.5 text-lg font-bold tabular-nums text-sky-700 dark:text-sky-400">
                  {progress.in_progress_issues}
                </p>
                <p className="text-[11px] text-muted-foreground">{progress.todo_issues} to do</p>
              </div>
              <div className="rounded-lg border border-border bg-muted/40 p-2.5">
                <p className="text-muted-foreground">Remaining Points</p>
                <p className="mt-0.5 text-lg font-bold tabular-nums text-foreground">
                  {progress.remaining_story_points}
                </p>
              </div>
              <div
                className={`rounded-lg border p-2.5 ${
                  progress.blocked_issues > 0
                    ? "border-rose-200 bg-rose-50/70 dark:border-rose-800/70 dark:bg-rose-950/35"
                    : "border-border bg-muted/40"
                }`}
              >
                <p className="flex items-center gap-1 text-muted-foreground">
                  <AlertTriangle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
                  Blocked
                </p>
                <p className="mt-0.5 text-lg font-bold tabular-nums text-rose-700 dark:text-rose-400">
                  {progress.blocked_issues}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {velLoading ? (
          <Card>
            <CardContent className="py-10 text-center text-sm text-muted-foreground">
              Loading velocity report...
            </CardContent>
          </Card>
        ) : (
          velocity && <SprintVelocityChartCard report={velocity} />
        )}

        {burnLoading ? (
          <Card>
            <CardContent className="py-10 text-center text-sm text-muted-foreground">
              Loading burndown curve...
            </CardContent>
          </Card>
        ) : burndown ? (
          <SprintBurndownChartCard report={burndown} />
        ) : (
          <Card>
            <CardContent className="flex flex-col items-center justify-center py-10 text-center text-sm text-muted-foreground">
              <Flame className="mb-2 h-5 w-5 text-muted-foreground" />
              Select a sprint to inspect its burndown chart.
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
