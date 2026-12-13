import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/features/auth/AuthContext";
import { OrgAnalyticsDashboardPage } from "@/features/reports/OrgAnalyticsDashboardPage";
import { ProjectAnalyticsDashboardPage } from "@/features/reports/ProjectAnalyticsDashboardPage";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { stage7ReportsApi } from "@/services/stage7-api";
import { taskflowApi } from "@/services/taskflow-api";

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
    listOrgProjects: vi.fn(),
    getProject: vi.fn(),
  },
}));

vi.mock("@/services/stage4-api", () => ({
  stage4Api: {
    listBoards: vi.fn(),
  },
}));

vi.mock("@/services/taskflow-api", () => ({
  taskflowApi: {
    listTeams: vi.fn(),
  },
}));

vi.mock("@/services/stage7-api", () => ({
  stage7ReportsApi: {
    getOrgDashboard: vi.fn(),
    getOrgCycleLeadTime: vi.fn(),
    getTeamWorkload: vi.fn(),
    getOrgAssigneeWorkload: vi.fn(),
    getProjectDashboard: vi.fn(),
    getProjectCycleLeadTime: vi.fn(),
    getProjectAssigneeWorkload: vi.fn(),
    getBoardVelocity: vi.fn(),
    getSprintBurndown: vi.fn(),
    getSprintProgress: vi.fn(),
    downloadCsv: vi.fn(),
  },
}));

const mockedAuth = vi.mocked(useAuth);
const mockedStage3 = vi.mocked(stage3Api);
const mockedStage4 = vi.mocked(stage4Api);
const mockedTaskflow = vi.mocked(taskflowApi);
const mockedReports = vi.mocked(stage7ReportsApi);

function mockAuthState(role: "MEMBER" | "GUEST" | "ORG_ADMIN" = "MEMBER") {
  const perms =
    role === "GUEST"
      ? []
      : ["org:view", "org:view_directory", "org:view_reports", "org:export_reports"];
  return {
    user: {
      id: "u-1",
      email: "alex@acme.io",
      full_name: "Alex Dev",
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
    hasOrgPermission: (perm: string) => perms.includes(perm),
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

describe("Stage 7C Analytics Frontend", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedAuth.mockReturnValue(mockAuthState("MEMBER") as unknown as ReturnType<typeof useAuth>);
    mockedStage3.listOrgProjects.mockResolvedValue([
      {
        id: "proj-1",
        organization_id: "org-1",
        key: "CORE",
        name: "Core Platform",
        visibility: "ORGANIZATION",
        status: "ACTIVE",
        is_archived: false,
        next_issue_number: 10,
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      } as never,
    ]);
    mockedTaskflow.listTeams.mockResolvedValue([
      {
        id: "team-1",
        organization_id: "org-1",
        name: "Core Eng",
        is_archived: false,
        member_count: 3,
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      } as never,
    ]);
    mockedReports.getOrgDashboard.mockResolvedValue({
      organization_id: "org-1",
      date_from: "2026-11-14",
      date_to: "2026-12-13",
      total_projects: 1,
      active_sprints_count: 1,
      kpis: {
        total_issues: 12,
        todo_issues: 4,
        in_progress_issues: 3,
        done_issues: 5,
        completion_rate_percent: 41.67,
        unassigned_issues: 2,
        overdue_issues: 1,
        created_in_range: 10,
        resolved_in_range: 5,
        total_story_points: 34,
        completed_story_points: 18,
        avg_cycle_time_hours: 14.5,
        median_cycle_time_hours: 12.0,
        avg_lead_time_hours: 28.0,
        median_lead_time_hours: 24.0,
      },
      status_distribution: [
        {
          status_key: "OPEN",
          status_name: "Open",
          category: "TO_DO",
          color: "#64748b",
          count: 4,
          story_points: 10,
          percent: 33.33,
        },
      ],
      priority_distribution: [
        {
          priority: "HIGH",
          total_count: 5,
          open_count: 3,
          done_count: 2,
          story_points: 13,
          percent: 41.67,
        },
      ],
      created_vs_resolved: [
        {
          bucket_start: "2026-12-12",
          bucket_end: "2026-12-12",
          label: "2026-12-12",
          created_count: 3,
          resolved_count: 2,
          net_change: 1,
          cumulative_net: 1,
        },
      ],
      project_breakdown: [
        {
          project_id: "proj-1",
          project_key: "CORE",
          project_name: "Core Platform",
          visibility: "ORGANIZATION",
          total_issues: 12,
          open_issues: 7,
          done_issues: 5,
          overdue_issues: 1,
          completion_rate_percent: 41.67,
        },
      ],
    });
    mockedReports.downloadCsv.mockResolvedValue(undefined);
  });

  it("renders Organization Analytics dashboard and triggers CSV download", async () => {
    const user = userEvent.setup();
    renderWithQuery(<OrgAnalyticsDashboardPage />);

    expect(await screen.findByText("Organization Reports & Analytics")).toBeInTheDocument();
    expect((await screen.findAllByText("12")).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("41.67%").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("link", { name: /CORE · Core Platform/i })).toBeInTheDocument();

    const csvButton = screen.getByRole("button", { name: /^CSV$/i });
    await user.click(csvButton);
    expect(mockedReports.downloadCsv).toHaveBeenCalledWith(
      expect.objectContaining({ orgId: "org-1", reportType: "summary" }),
    );
  });

  it("hides org Reports nav item from Guests", () => {
    mockedAuth.mockReturnValue(mockAuthState("GUEST") as unknown as ReturnType<typeof useAuth>);
    renderWithQuery(
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/guest/projects" element={<div>Guest Home</div>} />
        </Route>
      </Routes>,
      ["/guest/projects"],
    );
    expect(screen.queryByRole("link", { name: /^Reports$/i })).not.toBeInTheDocument();
  });

  it("enforces Guest export restrictions on Project Analytics and renders Sprint Analytics", async () => {
    const user = userEvent.setup();
    mockedAuth.mockReturnValue(mockAuthState("GUEST") as unknown as ReturnType<typeof useAuth>);
    mockedStage3.getProject.mockResolvedValue({
      id: "proj-1",
      organization_id: "org-1",
      key: "CORE",
      name: "Core Platform",
      visibility: "PRIVATE",
      status: "ACTIVE",
      is_archived: false,
      my_project_role: "GUEST",
      my_permissions: ["project:view", "project:view_reports"],
    } as never);
    mockedReports.getProjectDashboard.mockResolvedValue({
      organization_id: "org-1",
      project_id: "proj-1",
      project_key: "CORE",
      project_name: "Core Platform",
      date_from: "2026-11-14",
      date_to: "2026-12-13",
      kpis: {
        total_issues: 5,
        todo_issues: 2,
        in_progress_issues: 1,
        done_issues: 2,
        completion_rate_percent: 40,
        unassigned_issues: 0,
        overdue_issues: 0,
        created_in_range: 5,
        resolved_in_range: 2,
        total_story_points: 13,
        completed_story_points: 5,
        avg_cycle_time_hours: 8,
        median_cycle_time_hours: 8,
        avg_lead_time_hours: 12,
        median_lead_time_hours: 12,
      },
      status_distribution: [],
      priority_distribution: [],
      created_vs_resolved: [],
      active_sprints: [],
    });
    mockedStage4.listBoards.mockResolvedValue([
      {
        id: "board-1",
        organization_id: "org-1",
        project_id: "proj-1",
        name: "Core Scrum",
        board_type: "SCRUM",
        visibility: "PROJECT",
        is_default: true,
        is_archived: false,
        columns: [],
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      } as never,
    ]);
    mockedReports.getBoardVelocity.mockResolvedValue({
      board_id: "board-1",
      board_name: "Core Scrum",
      project_id: "proj-1",
      completed_sprints_count: 1,
      average_velocity_points: 5,
      average_velocity_issues: 2,
      items: [
        {
          sprint_id: "sp-1",
          sprint_name: "Sprint 1",
          status: "ACTIVE",
          start_date: "2026-12-01",
          end_date: "2026-12-14",
          started_at: "2026-12-01T00:00:00Z",
          completed_at: null,
          committed_issues: 4,
          completed_issues: 2,
          planned_points: 10,
          committed_points: 10,
          completed_points: 5,
          unestimated_issues: 0,
          scope_added_issues: 0,
          scope_removed_issues: 0,
          completion_percent: 50,
        },
      ],
    });
    mockedReports.getSprintBurndown.mockResolvedValue({
      sprint_id: "sp-1",
      sprint_name: "Sprint 1",
      sprint_status: "ACTIVE",
      board_id: "board-1",
      board_name: "Core Scrum",
      start_date: "2026-12-01",
      end_date: "2026-12-14",
      is_started: true,
      initial_points: 10,
      initial_issues: 4,
      remaining_points: 5,
      remaining_issues: 2,
      series: [
        {
          day: "2026-12-01",
          ideal_remaining_points: 10,
          actual_remaining_points: 10,
          ideal_remaining_issues: 4,
          actual_remaining_issues: 4,
          scope_added_issues: 0,
          scope_removed_issues: 0,
          completed_on_day: 0,
        },
      ],
    });
    mockedReports.getSprintProgress.mockResolvedValue({
      sprint_id: "sp-1",
      sprint_name: "Sprint 1",
      sprint_status: "ACTIVE",
      board_id: "board-1",
      board_name: "Core Scrum",
      goal: "Ship Core",
      start_date: "2026-12-01",
      end_date: "2026-12-14",
      is_overdue: false,
      days_elapsed: 5,
      days_remaining: 9,
      total_issues: 4,
      todo_issues: 1,
      in_progress_issues: 1,
      done_issues: 2,
      blocked_issues: 0,
      total_story_points: 10,
      completed_story_points: 5,
      remaining_story_points: 5,
      completion_percent: 50,
      points_completion_percent: 50,
      priority_breakdown: [],
      scope_added_count: 0,
      scope_removed_count: 0,
    });

    renderWithQuery(
      <Routes>
        <Route path="/projects/:projectId/reports" element={<ProjectAnalyticsDashboardPage />} />
      </Routes>,
      ["/projects/proj-1/reports?org=org-1"],
    );

    expect(await screen.findByText(/CORE · Project Analytics/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^CSV$/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Sprint Analytics/i }));
    await waitFor(() => {
      expect(screen.getByText(/Sprint Velocity \(Core Scrum\)/i)).toBeInTheDocument();
      expect(screen.getByText(/Sprint Burndown \(Sprint 1\)/i)).toBeInTheDocument();
    });
  });

  it("propagates team_id across Organization Analytics tabs and API queries (F3)", async () => {
    const user = userEvent.setup();
    mockedReports.getOrgCycleLeadTime.mockResolvedValue({
      scope: "organization",
      date_from: "2026-11-14",
      date_to: "2026-12-13",
      resolved_issues_count: 4,
      skipped_in_progress_count: 0,
      lead_time: {
        sample_size: 4,
        avg_hours: 20,
        median_hours: 18,
        p75_hours: 24,
        p90_hours: 30,
        p95_hours: 32,
        min_hours: 10,
        max_hours: 34,
      },
      cycle_time: {
        sample_size: 4,
        avg_hours: 10,
        median_hours: 9,
        p75_hours: 12,
        p90_hours: 18,
        p95_hours: 20,
        min_hours: 4,
        max_hours: 22,
      },
      lead_histogram: [],
      cycle_histogram: [],
      recent_issues: [],
    });

    renderWithQuery(<OrgAnalyticsDashboardPage />);
    expect(await screen.findByText("Organization Reports & Analytics")).toBeInTheDocument();

    const teamSelect = await screen.findByLabelText("Filter team");
    await user.selectOptions(teamSelect, "team-1");

    await waitFor(() => {
      expect(mockedReports.getOrgDashboard).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ team_id: "team-1" }),
      );
    });

    await user.click(screen.getByRole("button", { name: /Cycle & Lead Time/i }));
    await waitFor(() => {
      expect(mockedReports.getOrgCycleLeadTime).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ team_id: "team-1" }),
      );
    });
  });
});
