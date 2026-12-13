import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/features/auth/AuthContext";
import { AutomationRulesPage } from "@/features/automation/AutomationRulesPage";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { stage7AutomationApi } from "@/services/stage7-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { AutomationRule } from "@/types/stage7";

vi.mock("@/features/auth/AuthContext", () => ({
  useAuth: vi.fn(),
}));

vi.mock("@/features/notifications/NotificationCenterContext", () => ({
  NotificationCenterProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useNotificationCenter: () => ({ unreadCount: 0, status: "connected" }),
}));

vi.mock("@/components/layout/NotificationBell", () => ({
  NotificationBell: () => <div data-testid="notif-bell" />,
}));

vi.mock("@/services/stage3-api", () => ({
  stage3Api: {
    getProject: vi.fn(),
    listLabels: vi.fn(),
  },
}));

vi.mock("@/services/stage4-api", () => ({
  stage4Api: {
    listWorkflows: vi.fn(),
  },
}));

vi.mock("@/services/taskflow-api", () => ({
  taskflowApi: {
    listProjectMembers: vi.fn(),
    listOrgMembers: vi.fn(),
  },
}));

vi.mock("@/services/stage7-api", () => ({
  stage7AutomationApi: {
    listRules: vi.fn(),
    createRule: vi.fn(),
    updateRule: vi.fn(),
    toggleRule: vi.fn(),
    deleteRule: vi.fn(),
    listExecutions: vi.fn(),
    retryExecution: vi.fn(),
  },
}));

const mockedAuth = vi.mocked(useAuth);
const mockedStage3 = vi.mocked(stage3Api);
const mockedStage4 = vi.mocked(stage4Api);
const mockedTaskflow = vi.mocked(taskflowApi);
const mockedAuto = vi.mocked(stage7AutomationApi);

function authState(role: "ORG_ADMIN" | "MEMBER" | "GUEST") {
  const perms =
    role === "ORG_ADMIN"
      ? ["org:view", "org:view_directory", "org:view_reports", "org:manage_automation"]
      : role === "MEMBER"
        ? ["org:view", "org:view_directory", "org:view_reports"]
        : [];
  return {
    user: {
      id: "u-1",
      email: "admin@acme.io",
      full_name: "Admin User",
      is_active: true,
      is_superadmin: false,
      timezone: "UTC",
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
    },
    isLoading: false,
    isAuthenticated: true,
    memberships: [],
    organizations: [
      {
        id: "org-1",
        name: "Acme",
        slug: "acme",
        status: "ACTIVE",
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      },
    ],
    activeOrgId: "org-1",
    activeMembership: null,
    activeRole: role,
    isGuest: role === "GUEST",
    isSuperAdmin: false,
    hasOrgPermission: (p: string) => perms.includes(p),
    switchOrganization: vi.fn(),
    setSessionFromToken: vi.fn(),
    refreshSessionData: vi.fn(),
    logout: vi.fn(),
  };
}

function renderWithQuery(ui: React.ReactElement, initialEntries = ["/"]) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const SAMPLE_RULE: AutomationRule = {
  id: "rule-1",
  organization_id: "org-1",
  project_id: "proj-1",
  name: "Auto Triage Bugs",
  description: "Escalate bugs automatically",
  is_enabled: true,
  priority_order: 100,
  trigger_event: "ISSUE_CREATED",
  condition_json: {
    kind: "group",
    op: "AND",
    rules: [{ kind: "predicate", field: "issue_type", op: "eq", value: "BUG" }],
  },
  actions_json: [{ type: "UPDATE_FIELDS", priority: "HIGHEST" }],
  execution_scope: "ALL_ISSUES",
  consecutive_failures: 0,
  disabled_reason: null,
  last_triggered_at: null,
  created_by_id: "u-1",
  updated_by_id: "u-1",
  created_at: "2026-12-13T10:00:00Z",
  updated_at: "2026-12-13T10:00:00Z",
};

describe("Stage 7E Automation Console UI", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedAuth.mockReturnValue(authState("ORG_ADMIN") as unknown as ReturnType<typeof useAuth>);
    mockedStage3.getProject.mockResolvedValue({
      id: "proj-1",
      organization_id: "org-1",
      key: "AUT",
      name: "Automation Proj",
      my_project_role: "PROJECT_ADMIN",
      my_permissions: ["project:view", "project:manage_automation"],
    } as never);
    mockedStage3.listLabels.mockResolvedValue([]);
    mockedTaskflow.listProjectMembers.mockResolvedValue([]);
    mockedStage4.listWorkflows.mockResolvedValue([]);
    mockedAuto.listRules.mockResolvedValue([SAMPLE_RULE]);
    mockedAuto.toggleRule.mockResolvedValue({ ...SAMPLE_RULE, is_enabled: false });
    mockedAuto.listExecutions.mockResolvedValue({
      items: [
        {
          id: "exec-1",
          organization_id: "org-1",
          project_id: "proj-1",
          rule_id: "rule-1",
          outbox_event_id: "ob-1",
          issue_id: "iss-1",
          correlation_id: "corr-1",
          depth: 0,
          status: "FAILED",
          attempt_count: 1,
          duration_ms: 14,
          actions_summary_json: [],
          error_code: "workflow_transition_denied",
          error_message: "Transition OPEN -> CLOSED denied",
          created_at: "2026-12-13T11:00:00Z",
        },
      ],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
    });
    mockedAuto.retryExecution.mockResolvedValue({
      queued: true,
      outbox_id: "ob-2",
      execution_id: "exec-1",
    });
  });

  it("hides Automation nav item and restricts unauthorized users", async () => {
    mockedAuth.mockReturnValue(authState("MEMBER") as unknown as ReturnType<typeof useAuth>);
    renderWithQuery(
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/overview" element={<AutomationRulesPage />} />
        </Route>
      </Routes>,
      ["/overview"],
    );
    expect(screen.queryByRole("link", { name: /^Automation$/i })).not.toBeInTheDocument();
    expect(await screen.findByText("Access Restricted")).toBeInTheDocument();
  });

  it("renders rules, creates structured rule, toggles rule, and retries failed execution", async () => {
    const user = userEvent.setup();
    mockedAuto.createRule.mockResolvedValue({ ...SAMPLE_RULE, id: "rule-2", name: "Notify Leads" });

    renderWithQuery(
      <Routes>
        <Route path="/projects/:projectId/automation" element={<AutomationRulesPage />} />
      </Routes>,
      ["/projects/proj-1/automation?org=org-1"],
    );

    expect(await screen.findByText("Auto Triage Bugs")).toBeInTheDocument();

    // Open New Rule builder modal and create a rule
    await user.click(screen.getByRole("button", { name: /New Rule/i }));
    await user.type(screen.getByPlaceholderText(/Escalate High Priority Bugs/i), "Notify Leads");
    await user.click(screen.getByRole("button", { name: /Create Rule/i }));

    await waitFor(() => {
      expect(mockedAuto.createRule).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({
          name: "Notify Leads",
          trigger_event: "ISSUE_CREATED",
          condition: expect.objectContaining({ kind: "group", op: "AND" }),
        }),
        "proj-1",
      );
    });

    // Toggle rule
    await user.click(screen.getByRole("button", { name: /Disable/i }));
    await waitFor(() => {
      expect(mockedAuto.toggleRule).toHaveBeenCalledWith("org-1", "rule-1", false, "proj-1");
    });

    // Switch to Execution History and retry failed execution
    await user.click(await screen.findByRole("button", { name: /Execution History/i }));
    expect(await screen.findByText("workflow_transition_denied", { exact: false })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Retry/i }));
    await waitFor(() => {
      expect(mockedAuto.retryExecution).toHaveBeenCalledWith("org-1", "exec-1", "proj-1");
    });
  });

  it("displays clear backend validation errors inside Rule Builder", async () => {
    const user = userEvent.setup();
    mockedAuto.createRule.mockRejectedValue(
      new ApiRequestError(422, "workflow_invalid_status", "Status key 'BAD' not defined in project workflows"),
    );

    renderWithQuery(
      <Routes>
        <Route path="/projects/:projectId/automation" element={<AutomationRulesPage />} />
      </Routes>,
      ["/projects/proj-1/automation?org=org-1"],
    );

    await user.click(await screen.findByRole("button", { name: /New Rule/i }));
    await user.type(screen.getByPlaceholderText(/Escalate High Priority Bugs/i), "Invalid Status Rule");
    await user.click(screen.getByRole("button", { name: /Create Rule/i }));

    expect(
      await screen.findByText(/Status key 'BAD' not defined in project workflows/i),
    ).toBeInTheDocument();
  });

  it("supports org member selectors, nested AND/OR groups, and org-wide history guards (F4 & F5)", async () => {
    const user = userEvent.setup();
    mockedTaskflow.listOrgMembers.mockResolvedValue({
      items: [
        {
          id: "mem-1",
          organization_id: "org-1",
          user_id: "u-org-2",
          role: "MEMBER",
          status: "ACTIVE",
          created_at: "2026-12-01T00:00:00Z",
          updated_at: "2026-12-01T00:00:00Z",
          user: { id: "u-org-2", email: "priya@acme.io", full_name: "Priya Lead" },
        },
        {
          id: "mem-g",
          organization_id: "org-1",
          user_id: "u-guest",
          role: "GUEST",
          status: "ACTIVE",
          created_at: "2026-12-01T00:00:00Z",
          updated_at: "2026-12-01T00:00:00Z",
          user: { id: "u-guest", email: "guest@client.io", full_name: "External Guest" },
        },
      ],
      total: 2,
      page: 1,
      page_size: 20,
    } as never);

    const NESTED_ORG_RULE: AutomationRule = {
      ...SAMPLE_RULE,
      id: "rule-org-1",
      project_id: null,
      name: "Nested Org Alert Rule",
      condition_json: {
        kind: "group",
        op: "AND",
        rules: [
          { kind: "predicate", field: "issue_type", op: "eq", value: "BUG" },
          {
            kind: "group",
            op: "OR",
            rules: [
              { kind: "predicate", field: "priority", op: "eq", value: "HIGH" },
              { kind: "predicate", field: "priority", op: "eq", value: "HIGHEST" },
            ],
          },
        ],
      },
      actions_json: [
        {
          type: "SEND_NOTIFICATION",
          recipient_mode: "USER",
          user_id: "u-org-2",
          message: "Alert {{issue.key}}",
          visibility: "INTERNAL",
        },
      ],
    };
    mockedAuto.listRules.mockResolvedValue([NESTED_ORG_RULE]);
    mockedAuto.updateRule.mockResolvedValue(NESTED_ORG_RULE);
    mockedAuto.createRule.mockResolvedValue(NESTED_ORG_RULE);

    // 1. Org-wide rules scope: Edit preserves nested AST + populates org members (excluding GUEST)
    const { unmount } = renderWithQuery(
      <Routes>
        <Route path="/automation" element={<AutomationRulesPage />} />
      </Routes>,
      ["/automation?org=org-1"],
    );
    expect(await screen.findByText("Nested Org Alert Rule")).toBeInTheDocument();
    await waitFor(() => {
      expect(mockedTaskflow.listOrgMembers).toHaveBeenCalledWith("org-1", { page: 1 });
    });

    await user.click(screen.getByRole("button", { name: /Edit/i }));
    expect(await screen.findByText("Nested Group (Depth 2)")).toBeInTheDocument();
    // Guest user is excluded from org automation member dropdown; Priya Lead is present
    const notifSelect = screen.getByLabelText("Notification user 1") as HTMLSelectElement;
    expect(Array.from(notifSelect.options).some((o) => o.value === "u-org-2")).toBe(true);
    expect(Array.from(notifSelect.options).some((o) => o.value === "u-guest")).toBe(false);

    await user.click(screen.getByRole("button", { name: /Update Rule/i }));
    await waitFor(() => {
      expect(mockedAuto.updateRule).toHaveBeenCalledWith(
        "org-1",
        "rule-org-1",
        expect.objectContaining({
          condition: expect.objectContaining({
            kind: "group",
            op: "AND",
            rules: expect.arrayContaining([
              expect.objectContaining({ kind: "group", op: "OR" }),
            ]),
          }),
          actions: [
            expect.objectContaining({
              type: "SEND_NOTIFICATION",
              recipient_mode: "USER",
              user_id: "u-org-2",
            }),
          ],
        }),
        undefined,
      );
    });
    unmount();

    // 2. Project-scoped Execution History shows Org-Wide Rule badge + disables retry button (F5)
    mockedAuto.listExecutions.mockResolvedValue({
      items: [
        {
          id: "exec-org-1",
          organization_id: "org-1",
          project_id: "proj-1",
          rule_id: "rule-org-1",
          rule_name: "Nested Org Alert Rule",
          rule_scope: "ORGANIZATION",
          outbox_event_id: "ob-9",
          issue_id: "iss-9",
          correlation_id: "corr-9",
          depth: 0,
          status: "FAILED",
          attempt_count: 1,
          duration_ms: 9,
          actions_summary_json: [],
          error_code: "unexpected_integrity_error",
          error_message: "Constraint check failed",
          created_at: "2026-12-13T12:00:00Z",
        },
      ],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
    });

    renderWithQuery(
      <Routes>
        <Route path="/projects/:projectId/automation" element={<AutomationRulesPage />} />
      </Routes>,
      ["/projects/proj-1/automation?org=org-1"],
    );
    await user.click(await screen.findByRole("button", { name: /Execution History/i }));
    expect(await screen.findByText("Org-Wide Rule")).toBeInTheDocument();
    expect(screen.getByText("Nested Org Alert Rule")).toBeInTheDocument();
    const orgRetryBtn = screen.getByRole("button", { name: /Retry \(Org Only\)/i });
    expect(orgRetryBtn).toBeDisabled();
  });
});
