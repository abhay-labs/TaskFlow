import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, Settings } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import {
  formatNotificationTime,
  getNotificationMeta,
} from "@/features/notifications/notificationMeta";
import { ApiRequestError } from "@/services/api-client";
import { stage5dApi } from "@/services/stage5d-api";
import {
  NOTIFICATION_EVENT_TYPE_LIST,
  type NotificationEventType,
  type NotificationItem,
} from "@/types/stage5d";

type ReadFilter = "all" | "unread" | "read";

export function NotificationsPage() {
  const { activeOrgId } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const [readFilter, setReadFilter] = useState<ReadFilter>("all");
  const [eventType, setEventType] = useState<NotificationEventType | "">("");
  const [page, setPage] = useState(1);
  const [actionError, setActionError] = useState<string | null>(null);
  const pageSize = 10;

  const isReadParam = readFilter === "all" ? undefined : readFilter === "read";

  const listQuery = useQuery({
    queryKey: ["notifications", "list", activeOrgId, readFilter, eventType, page],
    queryFn: () =>
      stage5dApi.listNotifications(activeOrgId!, {
        is_read: isReadParam,
        event_type: eventType,
        page,
        page_size: pageSize,
      }),
    enabled: Boolean(activeOrgId),
  });

  const markReadMutation = useMutation({
    mutationFn: (notificationId: string) =>
      stage5dApi.markNotificationRead(activeOrgId!, notificationId),
    onSuccess: async () => {
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
    onError: (err) =>
      setActionError(err instanceof ApiRequestError ? err.message : "Failed to mark as read."),
  });

  const markAllMutation = useMutation({
    mutationFn: () => stage5dApi.markNotificationsReadBatch(activeOrgId!, { mark_all: true }),
    onSuccess: async () => {
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
    onError: (err) =>
      setActionError(err instanceof ApiRequestError ? err.message : "Failed to mark all read."),
  });

  async function handleOpenNotification(item: NotificationItem) {
    if (!item.is_read) {
      try {
        await markReadMutation.mutateAsync(item.id);
      } catch {
        // Error banner already displayed via onError
      }
    }
    if (item.project_id && item.issue_id) {
      navigate(`/projects/${item.project_id}/issues/${item.issue_id}`);
    }
  }

  const data = listQuery.data;
  const items = data?.items ?? [];
  const totalPages = data?.total_pages ?? 1;
  const unreadCount = data?.unread_count ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Notification Center</h1>
          <p className="text-sm text-muted-foreground">
            Track workspace assignments, mentions, replies, and workflow activity.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={unreadCount === 0 || markAllMutation.isPending}
            onClick={() => markAllMutation.mutate()}
          >
            <CheckCheck className="mr-1.5 h-4 w-4" />
            Mark all as read
          </Button>
          <Link to="/settings/notifications">
            <Button type="button" variant="outline" size="sm">
              <Settings className="mr-1.5 h-4 w-4" />
              Preferences
            </Button>
          </Link>
        </div>
      </div>

      <Card>
        <CardHeader className="border-b border-border pb-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-1.5" role="tablist" aria-label="Read state filter">
              {(
                [
                  { id: "all", label: "All" },
                  { id: "unread", label: `Unread (${unreadCount})` },
                  { id: "read", label: "Read" },
                ] as const
              ).map((tab) => (
                <Button
                  key={tab.id}
                  type="button"
                  size="sm"
                  role="tab"
                  aria-selected={readFilter === tab.id}
                  variant={readFilter === tab.id ? "default" : "outline"}
                  onClick={() => {
                    setReadFilter(tab.id);
                    setPage(1);
                  }}
                >
                  {tab.label}
                </Button>
              ))}
            </div>

            <div className="flex items-center gap-2">
              <label htmlFor="notif-category-filter" className="text-xs font-medium text-muted-foreground">
                Category
              </label>
              <select
                id="notif-category-filter"
                aria-label="Notification category filter"
                value={eventType}
                onChange={(e) => {
                  setEventType(e.target.value as NotificationEventType | "");
                  setPage(1);
                }}
                className="rounded-md border border-input bg-card px-2.5 py-1.5 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              >
                <option value="">All Categories</option>
                {NOTIFICATION_EVENT_TYPE_LIST.map((evt) => (
                  <option key={evt} value={evt}>
                    {getNotificationMeta(evt).label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </CardHeader>

        <CardContent className="p-0">
          {(listQuery.error || actionError) && (
            <div className="border-b border-destructive/20 bg-destructive/10 px-4 py-3 text-sm text-destructive">
              {actionError ||
                (listQuery.error instanceof ApiRequestError
                  ? listQuery.error.message
                  : "Failed to load notifications.")}
            </div>
          )}

          {listQuery.isLoading ? (
            <div className="p-8 text-center text-sm text-muted-foreground">
              Loading notifications...
            </div>
          ) : items.length === 0 ? (
            <div className="p-10 text-center">
              <CardTitle className="text-base text-foreground">No notifications found</CardTitle>
              <p className="mt-1 text-sm text-muted-foreground">
                You&apos;re all caught up for the selected filters.
              </p>
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {items.map((item) => {
                const meta = getNotificationMeta(item.event_type);
                const Icon = meta.icon;
                return (
                  <li
                    key={item.id}
                    className={`flex flex-wrap items-start justify-between gap-3 px-4 py-3.5 transition-colors hover:bg-muted/35 ${
                      item.is_read ? "bg-card" : "bg-primary/5"
                    }`}
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <div
                        className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border ${meta.badgeTone}`}
                      >
                        <Icon className="h-4 w-4" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {!item.is_read && (
                            <Badge variant="default" className="text-[10px]">
                              Unread
                            </Badge>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleOpenNotification(item)}
                            className="text-left text-sm font-semibold text-foreground hover:underline"
                          >
                            {item.title}
                          </button>
                          {item.visibility === "INTERNAL" && (
                            <Badge variant="secondary" className="text-[10px]">
                              Internal
                            </Badge>
                          )}
                        </div>
                        <p className="mt-1 text-sm text-muted-foreground">{item.body}</p>
                        <p className="mt-1 text-xs text-muted-foreground/80">
                          {meta.label} · {formatNotificationTime(item.created_at)}
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {!item.is_read && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={markReadMutation.isPending}
                          onClick={() => markReadMutation.mutate(item.id)}
                        >
                          Mark read
                        </Button>
                      )}
                      {item.project_id && item.issue_id && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => void handleOpenNotification(item)}
                        >
                          Open issue
                        </Button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {data && data.total > 0 && (
            <div className="flex items-center justify-between border-t border-border px-4 py-3 text-xs text-muted-foreground">
              <span>
                Page {data.page} of {totalPages} ({data.total} total)
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
