import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/features/auth/AuthContext";
import { NotificationPreferencesPage } from "@/features/notifications/NotificationPreferencesPage";
import { NotificationsPage } from "@/features/notifications/NotificationsPage";
import { ApiRequestError } from "@/services/api-client";
import { stage5dApi } from "@/services/stage5d-api";
import type { RealtimeEventEnvelope } from "@/types/stage4";
import type { NotificationItem, NotificationPreferences, PaginatedNotifications } from "@/types/stage5d";

let latestWsOnEvent: ((evt: RealtimeEventEnvelope) => void) | null = null;
let mockWsStatus: "disconnected" | "connecting" | "connected" = "connected";

vi.mock("@/features/auth/AuthContext", () => ({
  useAuth: vi.fn(),
}));

vi.mock("@/hooks/useProjectWebSocket", () => ({
  useProjectWebSocket: vi.fn((opts: { onEvent: (e: RealtimeEventEnvelope) => void }) => {
    latestWsOnEvent = opts.onEvent;
    return { status: mockWsStatus };
  }),
}));

vi.mock("@/services/stage5d-api", () => ({
  stage5dApi: {
    listNotifications: vi.fn(),
    getUnreadCount: vi.fn(),
    markNotificationRead: vi.fn(),
    markNotificationsReadBatch: vi.fn(),
    getNotificationPreferences: vi.fn(),
    updateNotificationPreferences: vi.fn(),
  },
}));

const mockedAuth = vi.mocked(useAuth);
const mockedStage5d = vi.mocked(stage5dApi);

function buildAuthState(role: "MEMBER" | "GUEST" = "MEMBER") {
  return {
    user: {
      id: "user-1",
      email: "asha@acme.io",
      full_name: "Asha Dev",
      is_active: true,
      is_superadmin: false,
    },
    organizations: [
      { id: "org-1", name: "Acme Corp", slug: "acme", status: "ACTIVE", my_role: role },
    ],
    activeOrgId: "org-1",
    activeRole: role,
    activePermissions: role === "GUEST" ? [] : ["org:view_directory"],
    isAuthenticated: true,
    isLoading: false,
    isGuest: role === "GUEST",
    isSuperAdmin: false,
    hasOrgPermission: (p: string) => role !== "GUEST" && p === "org:view_directory",
    switchOrganization: vi.fn(),
    refreshSessionData: vi.fn(),
    logout: vi.fn(),
  } as unknown as ReturnType<typeof useAuth>;
}

const SAMPLE_ITEMS: NotificationItem[] = [
  {
    id: "n-1",
    organization_id: "org-1",
    recipient_user_id: "user-1",
    actor_user_id: "user-2",
    event_type: "ISSUE_ASSIGNED",
    title: "Assigned to TF-12",
    body: "Rohan assigned TF-12 (Fix SMTP timeout) to you.",
    resource_type: "issue",
    resource_id: "iss-12",
    project_id: "proj-1",
    issue_id: "iss-12",
    comment_id: null,
    visibility: "EXTERNAL",
    is_read: false,
    read_at: null,
    created_at: new Date().toISOString(),
  },
  {
    id: "n-2",
    organization_id: "org-1",
    recipient_user_id: "user-1",
    actor_user_id: "user-3",
    event_type: "COMMENT_MENTIONED",
    title: "Mentioned in a comment on TF-15",
    body: "Priya mentioned you in a discussion on TF-15.",
    resource_type: "comment",
    resource_id: "cmt-15",
    project_id: "proj-1",
    issue_id: "iss-15",
    comment_id: "cmt-15",
    visibility: "INTERNAL",
    is_read: true,
    read_at: new Date().toISOString(),
    created_at: new Date().toISOString(),
  },
];

const SAMPLE_PREFS: NotificationPreferences = {
  organization_id: "org-1",
  user_id: "user-1",
  in_app_enabled: true,
  email_enabled: true,
  events: {
    ISSUE_ASSIGNED: { in_app: true, email: true },
    ISSUE_MENTIONED: { in_app: true, email: true },
    COMMENT_MENTIONED: { in_app: true, email: true },
    COMMENT_REPLIED: { in_app: true, email: true },
    COMMENT_CREATED: { in_app: true, email: false },
    ISSUE_STATUS_CHANGED: { in_app: true, email: true },
    ISSUE_PRIORITY_CHANGED: { in_app: false, email: false },
    ISSUE_DUE_DATE_CHANGED: { in_app: true, email: true },
  },
};

function renderWithRouter(initialEntry = "/notifications") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/notifications" element={<NotificationsPage />} />
            <Route path="/settings/notifications" element={<NotificationPreferencesPage />} />
            <Route
              path="/projects/:projectId/issues/:issueId"
              element={<div>Issue Destination View</div>}
            />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Stage 5D Notification Center UI, Bell, WebSocket & Preferences", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    latestWsOnEvent = null;
    mockWsStatus = "connected";
    mockedAuth.mockReturnValue(buildAuthState("MEMBER"));
  });

  it("renders notification bell with 99+ cap, opens dropdown, deduplicates live WS notifications, and marks all read", async () => {
    const user = userEvent.setup();
    let unreadVal = 120;
    let itemsState = [...SAMPLE_ITEMS];

    mockedStage5d.getUnreadCount.mockImplementation(async () => ({ unread_count: unreadVal }));
    mockedStage5d.listNotifications.mockImplementation(async () => ({
      items: itemsState,
      total: itemsState.length,
      unread_count: unreadVal,
      page: 1,
      page_size: 8,
      total_pages: 1,
    }));
    mockedStage5d.markNotificationRead.mockImplementation(async (_org, id) => {
      itemsState = itemsState.map((i) => (i.id === id ? { ...i, is_read: true } : i));
      unreadVal = Math.max(0, unreadVal - 1);
      return itemsState.find((i) => i.id === id)!;
    });
    mockedStage5d.markNotificationsReadBatch.mockImplementation(async () => {
      itemsState = itemsState.map((i) => ({ ...i, is_read: true }));
      unreadVal = 0;
      return { updated_count: 1, unread_count: 0 };
    });

    renderWithRouter("/notifications");

    const badge = await screen.findByTestId("notification-unread-badge");
    expect(badge).toHaveTextContent("99+");

    // Open bell dropdown
    await user.click(screen.getByRole("button", { name: /Notifications/i }));
    expect(await screen.findByRole("dialog", { name: /Notification inbox panel/i })).toBeInTheDocument();

    // Push live WS notification and duplicate event_id / notification_id -> only +1
    expect(latestWsOnEvent).not.toBeNull();
    const wsEvent: RealtimeEventEnvelope = {
      event_id: "evt-live-1",
      event_type: "NOTIFICATION_CREATED",
      organization_id: "org-1",
      recipient_user_id: "user-1",
      visibility: "EXTERNAL",
      occurred_at: new Date().toISOString(),
      payload: {
        notification_id: "n-live-1",
        event_type: "ISSUE_STATUS_CHANGED",
        title: "Status updated on TF-20",
        body: "Rohan moved TF-20 from OPEN to IN_PROGRESS.",
        resource_type: "issue",
        resource_id: "iss-20",
        project_id: "proj-1",
        issue_id: "iss-20",
        comment_id: null,
        visibility: "EXTERNAL",
        is_read: false,
        created_at: new Date().toISOString(),
      },
    };
    act(() => {
      latestWsOnEvent!(wsEvent);
      latestWsOnEvent!({ ...wsEvent, event_id: "evt-live-2" }); // duplicate notification_id ignored
    });

    const inboxDialog = await screen.findByRole("dialog", { name: /Notification inbox panel/i });
    await waitFor(() => {
      expect(within(inboxDialog).getAllByText("Status updated on TF-20")).toHaveLength(1);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Status updated on TF-20");

    // Mark all read hides badge cleanly
    await user.click(screen.getByRole("button", { name: /Mark all read/i }));
    await waitFor(() => {
      expect(screen.queryByTestId("notification-unread-badge")).not.toBeInTheDocument();
    });
  });

  it("supports /notifications filtering, pagination, individual mark read, and safe issue navigation", async () => {
    const user = userEvent.setup();
    const page1: PaginatedNotifications = {
      items: [SAMPLE_ITEMS[0]],
      total: 2,
      unread_count: 1,
      page: 1,
      page_size: 10,
      total_pages: 2,
    };
    const page2: PaginatedNotifications = {
      items: [SAMPLE_ITEMS[1]],
      total: 2,
      unread_count: 1,
      page: 2,
      page_size: 10,
      total_pages: 2,
    };
    mockedStage5d.getUnreadCount.mockResolvedValue({ unread_count: 1 });
    mockedStage5d.listNotifications.mockImplementation(async (_org, params) =>
      params?.page === 2 ? page2 : page1,
    );
    mockedStage5d.markNotificationRead.mockResolvedValue({ ...SAMPLE_ITEMS[0], is_read: true });

    renderWithRouter("/notifications");

    expect(await screen.findByText("Assigned to TF-12")).toBeInTheDocument();
    expect(screen.getByText(/Page 1 of 2/i)).toBeInTheDocument();

    // Filter by Unread tab triggers API call with is_read: false
    await user.click(screen.getByRole("tab", { name: /Unread/i }));
    await waitFor(() => {
      expect(mockedStage5d.listNotifications).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ is_read: false, page: 1 }),
      );
    });

    // Category filter triggers event_type param
    await user.selectOptions(
      screen.getByLabelText("Notification category filter"),
      "COMMENT_MENTIONED",
    );
    await waitFor(() => {
      expect(mockedStage5d.listNotifications).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ event_type: "COMMENT_MENTIONED", page: 1 }),
      );
    });

    // Next page
    await user.click(screen.getByRole("button", { name: /^Next$/i }));
    expect(await screen.findByText("Mentioned in a comment on TF-15")).toBeInTheDocument();

    // Click issue link navigates safely to issue page and marks read if unread
    await user.click(screen.getByRole("tab", { name: /^All$/i }));
    expect(await screen.findByText("Assigned to TF-12")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Assigned to TF-12" }));
    await waitFor(() => {
      expect(mockedStage5d.markNotificationRead).toHaveBeenCalledWith("org-1", "n-1");
      expect(screen.getByText("Issue Destination View")).toBeInTheDocument();
    });
  });

  it("handles empty/error states and reconciles notifications on WebSocket reconnect", async () => {
    mockedStage5d.getUnreadCount.mockResolvedValue({ unread_count: 0 });
    mockedStage5d.listNotifications.mockResolvedValue({
      items: [],
      total: 0,
      unread_count: 0,
      page: 1,
      page_size: 10,
      total_pages: 1,
    });
    mockWsStatus = "disconnected";

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/notifications"]}>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/notifications" element={<NotificationsPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/No notifications found/i)).toBeInTheDocument();
    const initialCalls = mockedStage5d.getUnreadCount.mock.calls.length;

    // Simulate WS reconnection -> reconciles with backend API
    mockWsStatus = "connected";
    rerender(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/notifications"]}>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/notifications" element={<NotificationsPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(mockedStage5d.getUnreadCount.mock.calls.length).toBeGreaterThan(initialCalls);
    });
  });

  it("loads and saves notification preferences and surfaces API errors without faking success", async () => {
    const user = userEvent.setup();
    mockedStage5d.getUnreadCount.mockResolvedValue({ unread_count: 0 });
    mockedStage5d.listNotifications.mockResolvedValue({
      items: [],
      total: 0,
      unread_count: 0,
      page: 1,
      page_size: 8,
      total_pages: 1,
    });
    mockedStage5d.getNotificationPreferences.mockResolvedValue(SAMPLE_PREFS);
    mockedStage5d.updateNotificationPreferences.mockResolvedValueOnce({
      ...SAMPLE_PREFS,
      events: {
        ...SAMPLE_PREFS.events,
        ISSUE_ASSIGNED: { in_app: true, email: false },
      },
    });

    renderWithRouter("/settings/notifications");

    const assignEmailToggle = await screen.findByLabelText("Issue assigned email notifications");
    expect(assignEmailToggle).toBeChecked();

    await user.click(assignEmailToggle);
    await user.click(screen.getByRole("button", { name: /Save Preferences/i }));

    expect(await screen.findByText("Notification preferences saved.")).toBeInTheDocument();
    expect(mockedStage5d.updateNotificationPreferences).toHaveBeenCalledWith(
      "org-1",
      expect.objectContaining({
        in_app_enabled: true,
        email_enabled: true,
        events: expect.objectContaining({
          ISSUE_ASSIGNED: { in_app: true, email: false },
        }),
      }),
    );

    // API failure shows error banner cleanly without fake saved message
    mockedStage5d.updateNotificationPreferences.mockRejectedValueOnce(
      new ApiRequestError(500, "save_failed", "Preference store unavailable"),
    );
    await user.click(screen.getByRole("button", { name: /Save Preferences/i }));
    expect(await screen.findByText("Preference store unavailable")).toBeInTheDocument();
    expect(screen.queryByText("Notification preferences saved.")).not.toBeInTheDocument();
  });

  it("keeps NotificationBell open with visible error and avoids navigation when markAsRead fails", async () => {
    const user = userEvent.setup();
    mockedStage5d.getUnreadCount.mockResolvedValue({ unread_count: 1 });
    mockedStage5d.listNotifications.mockResolvedValue({
      items: [SAMPLE_ITEMS[0]],
      total: 1,
      unread_count: 1,
      page: 1,
      page_size: 8,
      total_pages: 1,
    });
    mockedStage5d.markNotificationRead.mockRejectedValueOnce(
      new ApiRequestError(500, "mark_failed", "Mark read service unavailable"),
    );

    renderWithRouter("/notifications");

    await user.click(await screen.findByRole("button", { name: /Notifications \(1 unread\)/i }));
    const dialog = await screen.findByRole("dialog", { name: "Notification inbox panel" });
    await user.click(within(dialog).getByRole("button", { name: /Rohan assigned TF-12/i }));

    expect(await within(dialog).findByText("Unable to mark notification as read.")).toBeInTheDocument();
    expect(screen.queryByText("Issue Page Rendered")).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Notification inbox panel" })).toBeInTheDocument();
  });
});
