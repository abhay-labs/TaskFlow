import { apiRequest } from "@/services/api-client";
import type {
  BatchReadNotificationsRequest,
  BatchReadNotificationsResponse,
  NotificationEventType,
  NotificationItem,
  NotificationPreferences,
  NotificationPreferencesUpdate,
  NotificationUnreadCount,
  PaginatedNotifications,
} from "@/types/stage5d";

export interface ListNotificationsParams {
  is_read?: boolean;
  event_type?: NotificationEventType | "";
  page?: number;
  page_size?: number;
}

export const stage5dApi = {
  listNotifications: (orgId: string, params: ListNotificationsParams = {}) => {
    const sp = new URLSearchParams();
    if (params.is_read !== undefined) sp.set("is_read", String(params.is_read));
    if (params.event_type) sp.set("event_type", params.event_type);
    if (params.page !== undefined) sp.set("page", String(params.page));
    if (params.page_size !== undefined) sp.set("page_size", String(params.page_size));
    const qs = sp.toString();
    return apiRequest<PaginatedNotifications>(
      `/organizations/${orgId}/notifications${qs ? `?${qs}` : ""}`,
    );
  },

  getUnreadCount: (orgId: string) =>
    apiRequest<NotificationUnreadCount>(`/organizations/${orgId}/notifications/unread-count`),

  markNotificationRead: (orgId: string, notificationId: string) =>
    apiRequest<NotificationItem>(
      `/organizations/${orgId}/notifications/${notificationId}/read`,
      { method: "PATCH" },
    ),

  markNotificationsReadBatch: (orgId: string, payload: BatchReadNotificationsRequest) =>
    apiRequest<BatchReadNotificationsResponse>(`/organizations/${orgId}/notifications/read-batch`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getNotificationPreferences: (orgId: string) =>
    apiRequest<NotificationPreferences>(`/organizations/${orgId}/notification-preferences`),

  updateNotificationPreferences: (orgId: string, payload: NotificationPreferencesUpdate) =>
    apiRequest<NotificationPreferences>(`/organizations/${orgId}/notification-preferences`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
};
