import {
  AlertCircle,
  Bookmark,
  CheckSquare,
  GitBranch,
  Layers,
} from "lucide-react";
import type { IssuePriority, IssueStatus, IssueType } from "@/types/stage3";

const STATUS_STYLE: Record<IssueStatus, string> = {
  OPEN: "border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200",
  IN_PROGRESS:
    "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-800/70 dark:bg-sky-950/60 dark:text-sky-300",
  RESOLVED:
    "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800/70 dark:bg-emerald-950/60 dark:text-emerald-300",
  CLOSED:
    "border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800/70 dark:bg-indigo-950/60 dark:text-indigo-300",
};

const PRIORITY_STYLE: Record<IssuePriority, string> = {
  HIGHEST:
    "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/70 dark:bg-rose-950/60 dark:text-rose-300",
  HIGH:
    "border-orange-200 bg-orange-50 text-orange-700 dark:border-orange-800/70 dark:bg-orange-950/60 dark:text-orange-300",
  MEDIUM:
    "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-800/70 dark:bg-amber-950/60 dark:text-amber-300",
  LOW: "border-border bg-muted text-muted-foreground",
  LOWEST: "border-border bg-muted/60 text-muted-foreground",
};

export function IssueTypeBadge({ type }: { type: IssueType | string }) {
  const icon =
    type === "EPIC" ? (
      <Layers className="h-3.5 w-3.5 text-purple-600 dark:text-purple-400" />
    ) : type === "STORY" ? (
      <Bookmark className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
    ) : type === "BUG" ? (
      <AlertCircle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
    ) : type === "SUBTASK" ? (
      <GitBranch className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
    ) : (
      <CheckSquare className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
    );

  return (
    <span className="inline-flex items-center gap-1 rounded border border-border bg-card px-1.5 py-0.5 text-[11px] font-medium text-foreground">
      {icon}
      {type}
    </span>
  );
}

export function IssueStatusBadge({ status }: { status: IssueStatus | string }) {
  const cls =
    STATUS_STYLE[status as IssueStatus] ??
    "border-border bg-muted text-muted-foreground";
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold ${cls}`}>
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function IssuePriorityBadge({ priority }: { priority: IssuePriority | string }) {
  const cls =
    PRIORITY_STYLE[priority as IssuePriority] ??
    "border-border bg-muted text-muted-foreground";
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${cls}`}>
      {priority}
    </span>
  );
}
