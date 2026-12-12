import {
  AlertCircle,
  Bookmark,
  CheckSquare,
  GitBranch,
  Layers,
} from "lucide-react";
import type { IssuePriority, IssueStatus, IssueType } from "@/types/stage3";

const STATUS_STYLE: Record<IssueStatus, string> = {
  OPEN: "bg-slate-100 text-slate-700 border-slate-200",
  IN_PROGRESS: "bg-sky-50 text-sky-700 border-sky-200",
  RESOLVED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  CLOSED: "bg-indigo-50 text-indigo-700 border-indigo-200",
};

const PRIORITY_STYLE: Record<IssuePriority, string> = {
  HIGHEST: "bg-rose-50 text-rose-700 border-rose-200",
  HIGH: "bg-orange-50 text-orange-700 border-orange-200",
  MEDIUM: "bg-amber-50 text-amber-700 border-amber-200",
  LOW: "bg-slate-50 text-slate-700 border-slate-200",
  LOWEST: "bg-slate-50 text-slate-500 border-slate-200",
};

export function IssueTypeBadge({ type }: { type: IssueType | string }) {
  const icon =
    type === "EPIC" ? (
      <Layers className="h-3.5 w-3.5 text-purple-600" />
    ) : type === "STORY" ? (
      <Bookmark className="h-3.5 w-3.5 text-emerald-600" />
    ) : type === "BUG" ? (
      <AlertCircle className="h-3.5 w-3.5 text-rose-600" />
    ) : type === "SUBTASK" ? (
      <GitBranch className="h-3.5 w-3.5 text-sky-600" />
    ) : (
      <CheckSquare className="h-3.5 w-3.5 text-blue-600" />
    );

  return (
    <span className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
      {icon}
      {type}
    </span>
  );
}

export function IssueStatusBadge({ status }: { status: IssueStatus | string }) {
  const cls = STATUS_STYLE[status as IssueStatus] ?? "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold ${cls}`}>
      {status.replace("_", " ")}
    </span>
  );
}

export function IssuePriorityBadge({ priority }: { priority: IssuePriority | string }) {
  const cls =
    PRIORITY_STYLE[priority as IssuePriority] ?? "bg-slate-50 text-slate-600 border-slate-200";
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${cls}`}>
      {priority}
    </span>
  );
}
