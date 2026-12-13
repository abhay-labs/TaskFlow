import { AlertTriangle, CheckCircle2, Clock, FolderKanban, Layers } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import type { DashboardSummaryKpis } from "@/types/stage7";

interface SummaryKpiGridProps {
  kpis: DashboardSummaryKpis;
  extraLabel?: string;
  extraValue?: number | string;
}

function formatHours(val: number | null | undefined): string {
  if (val === null || val === undefined) return "—";
  if (val < 24) return `${val.toFixed(1)}h`;
  return `${(val / 24).toFixed(1)}d`;
}

export function SummaryKpiGrid({ kpis, extraLabel, extraValue }: SummaryKpiGridProps) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      <Card>
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <Layers className="h-3.5 w-3.5 text-muted-foreground" />
            Total Active Issues
          </p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">{kpis.total_issues}</p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {kpis.unassigned_issues} unassigned · {kpis.total_story_points} pts
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
            Completion Rate
          </p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
            {kpis.completion_rate_percent}%
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {kpis.done_issues} done · {kpis.in_progress_issues} in progress
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="pt-4">
          <p className="text-xs text-muted-foreground">Created vs Resolved</p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
            {kpis.created_in_range} / {kpis.resolved_in_range}
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Selected window</p>
        </CardContent>
      </Card>

      <Card
        className={
          kpis.overdue_issues > 0
            ? "border-rose-200 bg-rose-50/50 dark:border-rose-800/70 dark:bg-rose-950/35"
            : ""
        }
      >
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <AlertTriangle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
            Overdue Open
          </p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-rose-700 dark:text-rose-400">
            {kpis.overdue_issues}
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Past due date</p>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <Clock className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
            Median Cycle / Lead
          </p>
          <p className="mt-1 text-xl font-bold tabular-nums text-sky-700 dark:text-sky-400">
            {formatHours(kpis.median_cycle_time_hours)} / {formatHours(kpis.median_lead_time_hours)}
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Avg {formatHours(kpis.avg_cycle_time_hours)} cycle
          </p>
        </CardContent>
      </Card>

      {extraLabel !== undefined && extraValue !== undefined ? (
        <Card>
          <CardContent className="pt-4">
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <FolderKanban className="h-3.5 w-3.5 text-primary" />
              {extraLabel}
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-primary">{extraValue}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              {kpis.completed_story_points} pts done
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-muted-foreground">To Do Queue</p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">{kpis.todo_issues}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              {kpis.completed_story_points} pts completed
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
