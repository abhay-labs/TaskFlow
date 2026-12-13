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
    badgeTone:
      "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-800/70 dark:bg-blue-950/60 dark:text-blue-300",
    icon: UserCheck,
  },
  ISSUE_MENTIONED: {
    label: "Issue mentioned",
    description: "When you are referenced directly on an issue.",
    badgeTone:
      "border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800/70 dark:bg-indigo-950/60 dark:text-indigo-300",
    icon: AtSign,
  },
  COMMENT_MENTIONED: {
    label: "Comment mention",
    description: "When someone @mentions you in a comment.",
    badgeTone:
      "border-purple-200 bg-purple-50 text-purple-700 dark:border-purple-800/70 dark:bg-purple-950/60 dark:text-purple-300",
    icon: AtSign,
  },
  COMMENT_REPLIED: {
    label: "Comment reply",
    description: "When someone replies to your comment or active thread.",
    badgeTone:
      "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800/70 dark:bg-emerald-950/60 dark:text-emerald-300",
    icon: MessageSquareReply,
  },
  COMMENT_CREATED: {
    label: "New comment",
    description: "When a relevant new comment is added to your issue.",
    badgeTone: "border-border bg-muted text-muted-foreground",
    icon: MessageSquare,
  },
  ISSUE_STATUS_CHANGED: {
    label: "Status changed",
    description: "When an issue assigned or reported by you changes status.",
    badgeTone:
      "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/70 dark:bg-amber-950/60 dark:text-amber-300",
    icon: GitCommitHorizontal,
  },
  ISSUE_PRIORITY_CHANGED: {
    label: "Priority changed",
    description: "When issue priority changes on an assigned or reported item.",
    badgeTone:
      "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/70 dark:bg-rose-950/60 dark:text-rose-300",
    icon: AlertTriangle,
  },
  ISSUE_DUE_DATE_CHANGED: {
    label: "Due date changed",
    description: "When an issue due date is updated or cleared.",
    badgeTone:
      "border-cyan-200 bg-cyan-50 text-cyan-800 dark:border-cyan-800/70 dark:bg-cyan-950/60 dark:text-cyan-300",
    icon: CalendarClock,
  },
};

export function getNotificationMeta(eventType: string): NotificationEventMeta {
  return (
    NOTIFICATION_EVENT_META[eventType as NotificationEventType] ?? {
      label: eventType.replace(/_/g, " "),
      description: "Workspace notification update.",
      badgeTone: "border-border bg-muted text-muted-foreground",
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
