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
            <Layers className="h-3.5 w-3.5 text-slate-500" />
            Total Active Issues
          </p>
          <p className="mt-1 text-2xl font-bold text-slate-900">{kpis.total_issues}</p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {kpis.unassigned_issues} unassigned · {kpis.total_story_points} pts
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
            Completion Rate
          </p>
          <p className="mt-1 text-2xl font-bold text-emerald-700">{kpis.completion_rate_percent}%</p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {kpis.done_issues} done · {kpis.in_progress_issues} in progress
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="pt-4">
          <p className="text-xs text-muted-foreground">Created vs Resolved</p>
          <p className="mt-1 text-2xl font-bold text-slate-900">
            {kpis.created_in_range} / {kpis.resolved_in_range}
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Selected window</p>
        </CardContent>
      </Card>

      <Card className={kpis.overdue_issues > 0 ? "border-rose-200 bg-rose-50/40" : ""}>
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <AlertTriangle className="h-3.5 w-3.5 text-rose-600" />
            Overdue Open
          </p>
          <p className="mt-1 text-2xl font-bold text-rose-700">{kpis.overdue_issues}</p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Past due date</p>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="pt-4">
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <Clock className="h-3.5 w-3.5 text-sky-600" />
            Median Cycle / Lead
          </p>
          <p className="mt-1 text-xl font-bold text-sky-700">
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
              <FolderKanban className="h-3.5 w-3.5 text-indigo-600" />
              {extraLabel}
            </p>
            <p className="mt-1 text-2xl font-bold text-indigo-700">{extraValue}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              {kpis.completed_story_points} pts done
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-muted-foreground">To Do Queue</p>
            <p className="mt-1 text-2xl font-bold text-slate-700">{kpis.todo_issues}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              {kpis.completed_story_points} pts completed
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
