import {
  AlertTriangle,
  AtSign,
  Bell,
  CalendarClock,
  GitCommitHorizontal,
  MessageSquare,
  MessageSquareReply,
  UserCheck,
} from "lucide-react";
import type { NotificationEventType } from "@/types/stage5d";

export interface NotificationEventMeta {
  label: string;
  description: string;
  badgeTone: string;
  icon: React.ComponentType<{ className?: string }>;
}

export const NOTIFICATION_EVENT_META: Record<NotificationEventType, NotificationEventMeta> = {
  ISSUE_ASSIGNED: {
    label: "Issue assigned",
    description: "When an issue is assigned to you.",
    badgeTone: "bg-blue-50 text-blue-700 border-blue-200",
    icon: UserCheck,
  },
  ISSUE_MENTIONED: {
    label: "Issue mentioned",
    description: "When you are referenced directly on an issue.",
    badgeTone: "bg-indigo-50 text-indigo-700 border-indigo-200",
    icon: AtSign,
  },
  COMMENT_MENTIONED: {
    label: "Comment mention",
    description: "When someone @mentions you in a comment.",
    badgeTone: "bg-purple-50 text-purple-700 border-purple-200",
    icon: AtSign,
  },
  COMMENT_REPLIED: {
    label: "Comment reply",
    description: "When someone replies to your comment or active thread.",
    badgeTone: "bg-emerald-50 text-emerald-700 border-emerald-200",
    icon: MessageSquareReply,
  },
  COMMENT_CREATED: {
    label: "New comment",
    description: "When a relevant new comment is added to your issue.",
    badgeTone: "bg-slate-100 text-slate-700 border-slate-200",
    icon: MessageSquare,
  },
  ISSUE_STATUS_CHANGED: {
    label: "Status changed",
    description: "When an issue assigned or reported by you changes status.",
    badgeTone: "bg-amber-50 text-amber-800 border-amber-200",
    icon: GitCommitHorizontal,
  },
  ISSUE_PRIORITY_CHANGED: {
    label: "Priority changed",
    description: "When issue priority changes on an assigned or reported item.",
    badgeTone: "bg-rose-50 text-rose-700 border-rose-200",
    icon: AlertTriangle,
  },
  ISSUE_DUE_DATE_CHANGED: {
    label: "Due date changed",
    description: "When an issue due date is updated or cleared.",
    badgeTone: "bg-cyan-50 text-cyan-800 border-cyan-200",
    icon: CalendarClock,
  },
};

export function getNotificationMeta(eventType: string): NotificationEventMeta {
  return (
    NOTIFICATION_EVENT_META[eventType as NotificationEventType] ?? {
      label: eventType.replace(/_/g, " "),
      description: "Workspace notification update.",
      badgeTone: "bg-slate-100 text-slate-700 border-slate-200",
      icon: Bell,
    }
  );
}

export function formatNotificationTime(isoTimestamp: string): string {
  const date = new Date(isoTimestamp);
  if (Number.isNaN(date.getTime())) return isoTimestamp;
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 60 && diffSec >= 0) return "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60 && diffMin > 0) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24 && diffHr > 0) return `${diffHr}h ago`;
  const diffDays = Math.floor(diffHr / 24);
  if (diffDays < 7 && diffDays > 0) return `${diffDays}d ago`;
  return date.toLocaleString();
}
