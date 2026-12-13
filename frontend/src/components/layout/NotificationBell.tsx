import { useEffect, useRef, useState } from "react";
import { Bell, CheckCheck, ExternalLink, Settings, X } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { useNotificationCenter } from "@/features/notifications/NotificationCenterContext";
import {
  formatNotificationTime,
  getNotificationMeta,
} from "@/features/notifications/notificationMeta";
import type { NotificationItem } from "@/types/stage5d";

export function formatUnreadBadge(count: number): string {
  return count > 99 ? "99+" : String(count);
}

export function NotificationBell() {
  const {
    unreadCount,
    recentNotifications,
    recentLoading,
    recentError,
    unreadError,
    wsStatus,
    liveToast,
    dismissLiveToast,
    markAsRead,
    markAllAsRead,
    isMarkingAll,
    refreshNotifications,
  } = useNotificationCenter();

  const [open, setOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    function handleOutside(evt: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(evt.target as Node)) {
        setOpen(false);
      }
    }
    function handleKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape") setOpen(false);
    }
    if (open) {
      document.addEventListener("mousedown", handleOutside);
      document.addEventListener("keydown", handleKeyDown);
    }
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  async function handleItemClick(item: NotificationItem) {
    setActionError(null);
    if (!item.is_read) {
      try {
        await markAsRead(item.id);
      } catch {
        setActionError("Unable to mark notification as read.");
        return;
      }
    }
    setOpen(false);
    if (item.project_id && item.issue_id) {
      navigate(`/projects/${item.project_id}/issues/${item.issue_id}`);
    } else {
      navigate("/notifications");
    }
  }

  async function handleMarkAll() {
    setActionError(null);
    try {
      await markAllAsRead();
    } catch {
      setActionError("Unable to mark all notifications as read.");
    }
  }

  return (
    <div ref={containerRef} className="relative flex items-center gap-2">
      {liveToast && (
        <div
          role="status"
          className="hidden items-center gap-2 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs text-indigo-900 shadow-xs dark:border-indigo-800/70 dark:bg-indigo-950/60 dark:text-indigo-200 xl:flex"
        >
          <span className="max-w-[200px] truncate font-medium">{liveToast.title}</span>
          <button
            type="button"
            aria-label="Dismiss notification alert"
            onClick={dismissLiveToast}
            className="text-indigo-700 hover:text-indigo-950 dark:text-indigo-300 dark:hover:text-white"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={
          unreadCount > 0 ? `Notifications (${unreadCount} unread)` : "Notifications"
        }
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((v) => !v)}
        className="relative h-8 w-8 rounded-md border border-border bg-card p-0 hover:bg-muted"
      >
        <Bell className="h-4 w-4 text-foreground" />
        {unreadCount > 0 && (
          <span
            data-testid="notification-unread-badge"
            className="absolute -right-1.5 -top-1.5 flex min-w-[18px] items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-bold leading-4 text-destructive-foreground shadow-xs"
          >
            {formatUnreadBadge(unreadCount)}
          </span>
        )}
      </Button>

      {open && (
        <div
          role="dialog"
          aria-label="Notification inbox panel"
          className="absolute right-0 top-10 z-50 w-80 rounded-xl border border-border bg-popover text-popover-foreground shadow-xl sm:w-96"
        >
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold text-foreground">Notifications</h2>
              <p className="text-[11px] text-muted-foreground">
                {wsStatus === "connected" ? "Live updates active" : "Synced via inbox API"}
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="xs"
              disabled={unreadCount === 0 || isMarkingAll}
              onClick={handleMarkAll}
            >
              <CheckCheck className="h-3.5 w-3.5" />
              Mark all read
            </Button>
          </div>

          {(recentError || unreadError || actionError) && (
            <div className="flex items-center justify-between border-b border-destructive/20 bg-destructive/10 px-4 py-2 text-xs text-destructive">
              <span>{actionError || recentError || unreadError}</span>
              <button
                type="button"
                onClick={() => void refreshNotifications()}
                className="font-medium underline"
              >
                Retry
              </button>
            </div>
          )}

          <div className="max-h-96 divide-y divide-border overflow-y-auto">
            {recentLoading ? (
              <div className="p-6 text-center text-xs text-muted-foreground">
                Loading notifications...
              </div>
            ) : recentNotifications.length === 0 ? (
              <div className="p-6 text-center text-xs text-muted-foreground">
                No notifications yet.
              </div>
            ) : (
              recentNotifications.map((item) => {
                const meta = getNotificationMeta(item.event_type);
                const Icon = meta.icon;
                return (
                  <div
                    key={item.id}
                    className={`flex items-start gap-3 px-4 py-3 transition-colors hover:bg-muted/40 ${
                      item.is_read ? "bg-card" : "bg-primary/5"
                    }`}
                  >
                    <div
                      className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md border ${meta.badgeTone}`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleItemClick(item)}
                      className="min-w-0 flex-1 text-left hover:underline"
                    >
                      <div className="flex items-center gap-1.5">
                        {!item.is_read && (
                          <span
                            aria-label="Unread"
                            className="h-2 w-2 shrink-0 rounded-full bg-primary"
                          />
                        )}
                        <p className="truncate text-xs font-semibold text-foreground">
                          {item.title}
                        </p>
                      </div>
                      <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{item.body}</p>
                      <p className="mt-1 text-[11px] text-muted-foreground/80">
                        {meta.label} · {formatNotificationTime(item.created_at)}
                      </p>
                    </button>
                    {!item.is_read && (
                      <button
                        type="button"
                        aria-label={`Mark ${item.title} as read`}
                        onClick={async (e) => {
                          e.stopPropagation();
                          try {
                            await markAsRead(item.id);
                          } catch {
                            setActionError("Unable to mark notification as read.");
                          }
                        }}
                        className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-primary hover:bg-primary/10"
                      >
                        Read
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>

          <div className="flex items-center justify-between border-t border-border bg-muted/40 px-4 py-2.5 text-xs">
            <Link
              to="/notifications"
              onClick={() => setOpen(false)}
              className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
            >
              View all notifications
              <ExternalLink className="h-3 w-3" />
            </Link>
            <Link
              to="/settings/notifications"
              onClick={() => setOpen(false)}
              className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground hover:underline"
            >
              <Settings className="h-3.5 w-3.5" />
              Settings
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
