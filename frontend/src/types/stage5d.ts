export type NotificationEventType =
  | "ISSUE_ASSIGNED"
  | "ISSUE_MENTIONED"
  | "COMMENT_MENTIONED"
  | "COMMENT_REPLIED"
  | "COMMENT_CREATED"
  | "ISSUE_STATUS_CHANGED"
  | "ISSUE_PRIORITY_CHANGED"
  | "ISSUE_DUE_DATE_CHANGED";

export const NOTIFICATION_EVENT_TYPE_LIST: NotificationEventType[] = [
  "ISSUE_ASSIGNED",
  "ISSUE_MENTIONED",
  "COMMENT_MENTIONED",
  "COMMENT_REPLIED",
  "COMMENT_CREATED",
  "ISSUE_STATUS_CHANGED",
  "ISSUE_PRIORITY_CHANGED",
  "ISSUE_DUE_DATE_CHANGED",
];

export interface NotificationItem {
  id: string;
  organization_id: string;
  recipient_user_id: string;
  actor_user_id?: string | null;
  event_type: NotificationEventType | string;
  title: string;
  body: string;
  resource_type: string;
  resource_id: string;
  project_id: string;
  issue_id: string;
  comment_id?: string | null;
  visibility: "INTERNAL" | "EXTERNAL" | string;
  is_read: boolean;
  read_at?: string | null;
  created_at: string;
}

export interface PaginatedNotifications {
  items: NotificationItem[];
  total: number;
  unread_count: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface NotificationUnreadCount {
  unread_count: number;
}

export interface BatchReadNotificationsRequest {
  notification_ids?: string[];
  mark_all?: boolean;
}

export interface BatchReadNotificationsResponse {
  updated_count: number;
  unread_count: number;
}

export interface EventChannelPreference {
  in_app: boolean;
  email: boolean;
}

export type NotificationEventsMap = Record<NotificationEventType, EventChannelPreference>;

export interface NotificationPreferences {
  organization_id: string;
  user_id: string;
  in_app_enabled: boolean;
  email_enabled: boolean;
  events: NotificationEventsMap;
  updated_at?: string | null;
}

export interface NotificationPreferencesUpdate {
  in_app_enabled: boolean;
  email_enabled: boolean;
  events: Partial<NotificationEventsMap>;
}
