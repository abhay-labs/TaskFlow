import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthContext";
import { useProjectWebSocket } from "@/hooks/useProjectWebSocket";
import { ApiRequestError } from "@/services/api-client";
import { stage5dApi } from "@/services/stage5d-api";
import type { RealtimeEventEnvelope } from "@/types/stage4";
import type { NotificationItem, PaginatedNotifications } from "@/types/stage5d";

interface LiveNotificationToast {
  notification_id: string;
  title: string;
  body: string;
  project_id: string;
  issue_id: string;
}

interface NotificationCenterContextValue {
  unreadCount: number;
  unreadLoading: boolean;
  unreadError: string | null;
  recentNotifications: NotificationItem[];
  recentLoading: boolean;
  recentError: string | null;
  wsStatus: "disconnected" | "connecting" | "connected";
  liveToast: LiveNotificationToast | null;
  dismissLiveToast: () => void;
  markAsRead: (notificationId: string) => Promise<void>;
  markAllAsRead: () => Promise<void>;
  isMarkingAll: boolean;
  refreshNotifications: () => Promise<void>;
}

const NotificationCenterContext = createContext<NotificationCenterContextValue | undefined>(
  undefined,
);

export function NotificationCenterProvider({ children }: { children: React.ReactNode }) {
  const { activeOrgId, isAuthenticated } = useAuth();
  const queryClient = useQueryClient();
  const [liveToast, setLiveToast] = useState<LiveNotificationToast | null>(null);
  const seenNotifIdsRef = useRef<Set<string>>(new Set());
  const prevWsStatusRef = useRef<string>("disconnected");

  const enabled = Boolean(isAuthenticated && activeOrgId);

  const unreadQuery = useQuery({
    queryKey: ["notifications", "unread-count", activeOrgId],
    queryFn: () => stage5dApi.getUnreadCount(activeOrgId!),
    enabled,
    retry: false,
  });

  const recentQuery = useQuery({
    queryKey: ["notifications", "recent", activeOrgId],
    queryFn: () => stage5dApi.listNotifications(activeOrgId!, { page: 1, page_size: 8 }),
    enabled,
    retry: false,
  });

  useEffect(() => {
    seenNotifIdsRef.current.clear();
    setLiveToast(null);
  }, [activeOrgId]);

  const refreshNotifications = useCallback(async () => {
    if (!activeOrgId) return;
    await queryClient.invalidateQueries({ queryKey: ["notifications"] });
  }, [activeOrgId, queryClient]);

  const handleRealtimeEvent = useCallback(
    (event: RealtimeEventEnvelope) => {
      if (!activeOrgId || event.event_type !== "NOTIFICATION_CREATED") return;
      const p = event.payload as Record<string, unknown>;
      const notifId = String(p.notification_id ?? "");
      if (!notifId || seenNotifIdsRef.current.has(notifId)) {
        return;
      }
      seenNotifIdsRef.current.add(notifId);
      if (seenNotifIdsRef.current.size > 300) {
        const oldest = seenNotifIdsRef.current.values().next().value;
        if (oldest) seenNotifIdsRef.current.delete(oldest);
      }

      const incoming: NotificationItem = {
        id: notifId,
        organization_id: event.organization_id,
        recipient_user_id: String(event.recipient_user_id ?? ""),
        event_type: String(p.event_type ?? "ISSUE_UPDATED"),
        title: String(p.title ?? "Workspace notification"),
        body: String(p.body ?? ""),
        resource_type: String(p.resource_type ?? "issue"),
        resource_id: String(p.resource_id ?? ""),
        project_id: String(p.project_id ?? ""),
        issue_id: String(p.issue_id ?? ""),
        comment_id: p.comment_id ? String(p.comment_id) : null,
        visibility: String(p.visibility ?? event.visibility ?? "EXTERNAL"),
        is_read: false,
        read_at: null,
        created_at: String(p.created_at ?? event.occurred_at ?? new Date().toISOString()),
      };

      let incremented = false;
      queryClient.setQueryData<PaginatedNotifications>(
        ["notifications", "recent", activeOrgId],
        (prev) => {
          if (!prev) {
            incremented = true;
            return {
              items: [incoming],
              total: 1,
              unread_count: 1,
              page: 1,
              page_size: 8,
              total_pages: 1,
            };
          }
          if (prev.items.some((item) => item.id === incoming.id)) {
            return prev;
          }
          incremented = true;
          return {
            ...prev,
            items: [incoming, ...prev.items].slice(0, 8),
            total: prev.total + 1,
            unread_count: prev.unread_count + 1,
          };
        },
      );

      queryClient.setQueryData<{ unread_count: number }>(
        ["notifications", "unread-count", activeOrgId],
        (prev) => ({
          unread_count: (prev?.unread_count ?? 0) + (incremented ? 1 : 0),
        }),
      );

      setLiveToast({
        notification_id: incoming.id,
        title: incoming.title,
        body: incoming.body,
        project_id: incoming.project_id,
        issue_id: incoming.issue_id,
      });

      queryClient.invalidateQueries({ queryKey: ["notifications", "list", activeOrgId] });
    },
    [activeOrgId, queryClient],
  );

  const { status: wsStatus } = useProjectWebSocket({
    orgId: activeOrgId,
    channel: "user:me",
    enabled,
    onEvent: handleRealtimeEvent,
  });

  // Reconcile notification state whenever the WebSocket reconnects after disconnection
  useEffect(() => {
    const prev = prevWsStatusRef.current;
    prevWsStatusRef.current = wsStatus;
    if (enabled && wsStatus === "connected" && prev !== "connected") {
      queryClient.invalidateQueries({ queryKey: ["notifications", "unread-count", activeOrgId] });
      queryClient.invalidateQueries({ queryKey: ["notifications", "recent", activeOrgId] });
      queryClient.invalidateQueries({ queryKey: ["notifications", "list", activeOrgId] });
    }
  }, [activeOrgId, enabled, queryClient, wsStatus]);

  const markReadMutation = useMutation({
    mutationFn: (notificationId: string) =>
      stage5dApi.markNotificationRead(activeOrgId!, notificationId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });

  const markAllMutation = useMutation({
    mutationFn: () => stage5dApi.markNotificationsReadBatch(activeOrgId!, { mark_all: true }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });

  const markAsRead = useCallback(
    async (notificationId: string) => {
      if (!activeOrgId) return;
      await markReadMutation.mutateAsync(notificationId);
    },
    [activeOrgId, markReadMutation],
  );

  const markAllAsRead = useCallback(async () => {
    if (!activeOrgId) return;
    await markAllMutation.mutateAsync();
  }, [activeOrgId, markAllMutation]);

  const unreadCount = unreadQuery.data?.unread_count ?? recentQuery.data?.unread_count ?? 0;

  return (
    <NotificationCenterContext.Provider
      value={{
        unreadCount,
        unreadLoading: unreadQuery.isLoading,
        unreadError: unreadQuery.error
          ? unreadQuery.error instanceof ApiRequestError
            ? unreadQuery.error.message
            : "Failed to load notifications."
          : null,
        recentNotifications: recentQuery.data?.items ?? [],
        recentLoading: recentQuery.isLoading,
        recentError: recentQuery.error
          ? recentQuery.error instanceof ApiRequestError
            ? recentQuery.error.message
            : "Failed to load recent notifications."
          : null,
        wsStatus,
        liveToast,
        dismissLiveToast: () => setLiveToast(null),
        markAsRead,
        markAllAsRead,
        isMarkingAll: markAllMutation.isPending,
        refreshNotifications,
      }}
    >
      {children}
    </NotificationCenterContext.Provider>
  );
}

export function useNotificationCenter() {
  const ctx = useContext(NotificationCenterContext);
  if (!ctx) {
    throw new Error("useNotificationCenter must be used inside NotificationCenterProvider");
  }
  return ctx;
}
