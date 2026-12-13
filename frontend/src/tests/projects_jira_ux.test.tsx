import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { AppRoutesSwitch } from "@/routes/AppRoutes";
import * as apiClient from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { OrganizationMemberRead, OrganizationRead, ProjectMemberRead, UserOrgMembershipRead, UserRead } from "@/types/stage2";
import type { ComponentRead, IssueRead, ProjectReadExtended, ProjectStatisticsRead } from "@/types/stage3";
import type { BoardRead, SprintBacklogOverviewRead } from "@/types/stage4";

vi.mock("@/services/taskflow-api", () => ({
  taskflowApi: {
    getMe: vi.fn(),
    getMyMemberships: vi.fn(),
    listOrganizations: vi.fn(),
    listOrgMembers: vi.fn(),
    listProjectMembers: vi.fn(),
    addProjectMember: vi.fn(),
    listProjectInvitations: vi.fn(),
    createProjectInvitation: vi.fn(),
    getMyAssignedProjects: vi.fn(),
    logout: vi.fn(),
    oidcProviders: vi.fn(),
  },
}));

vi.mock("@/services/stage3-api", () => ({
  stage3Api: {
    listOrgProjects: vi.fn(),
    createProject: vi.fn(),
    getProject: vi.fn(),
    updateProject: vi.fn(),
    archiveProject: vi.fn(),
    restoreProject: vi.fn(),
    getProjectStatistics: vi.fn(),
    listLabels: vi.fn(),
    createLabel: vi.fn(),
    deleteLabel: vi.fn(),
    listComponents: vi.fn(),
    createComponent: vi.fn(),
    updateComponent: vi.fn(),
    deleteComponent: vi.fn(),
    listCustomFields: vi.fn(),
    createCustomField: vi.fn(),
    deleteCustomField: vi.fn(),
    searchProjectIssues: vi.fn(),
    createIssue: vi.fn(),
    getIssue: vi.fn(),
    updateIssue: vi.fn(),
    updateIssueStatus: vi.fn(),
    updateIssueAssignee: vi.fn(),
    listHistory: vi.fn(),
    listMyIssues: vi.fn(),
    updateProjectMember: vi.fn(),
    removeProjectMember: vi.fn(),
  },
}));

vi.mock("@/services/stage4-api", () => ({
  stage4Api: {
    listBoards: vi.fn(),
    createBoard: vi.fn(),
    getBacklog: vi.fn(),
    listWorkflows: vi.fn(),
    getBoardView: vi.fn(),
  },
}));

const mockedStage2 = vi.mocked(taskflowApi);
const mockedStage3 = vi.mocked(stage3Api);
const mockedStage4 = vi.mocked(stage4Api);

function renderApp(initialPath: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <AuthProvider>
          <AppRoutesSwitch />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const ORG: OrganizationRead = {
  id: "org-1",
  name: "Acme Corp",
  slug: "acme",
  status: "ACTIVE",
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

const OWNER_USER: UserRead = {
  id: "u-owner",
  email: "owner@acme.io",
  full_name: "Alice Owner",
  is_active: true,
  is_superadmin: false,
  auth_provider: "local",
  created_at: "2026-12-12T00:00:00Z",
};

const OWNER_MEM: UserOrgMembershipRead = {
  id: "m-owner",
  organization_id: "org-1",
  organization_name: "Acme Corp",
  organization_slug: "acme",
  organization_status: "ACTIVE",
  role: "ORG_OWNER",
  status: "ACTIVE",
  permissions: ["org:create_project", "org:view_directory", "org:view"],
  joined_at: "2026-12-12T00:00:00Z",
};

const ORG_MEMBERS: OrganizationMemberRead[] = [
  {
    id: "om-1",
    organization_id: "org-1",
    user_id: "u-owner",
    email: "owner@acme.io",
    full_name: "Alice Owner",
    is_active: true,
    role: "ORG_OWNER",
    status: "ACTIVE",
    joined_at: "2026-12-12T00:00:00Z",
  },
  {
    id: "om-2",
    organization_id: "org-1",
    user_id: "u-dev",
    email: "dev@acme.io",
    full_name: "Bob Developer",
    is_active: true,
    role: "MEMBER",
    status: "ACTIVE",
    joined_at: "2026-12-12T00:00:00Z",
  },
];

const PROJECT_1: ProjectReadExtended = {
  id: "proj-1",
  organization_id: "org-1",
  key: "CORE",
  name: "Core Platform",
  description: "Enterprise microservices & security",
  lead_id: "u-owner",
  lead_name: "Alice Owner",
  category: "SOFTWARE",
  visibility: "PRIVATE",
  status: "ACTIVE",
  next_issue_number: 12,
  is_archived: false,
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-14T00:00:00Z",
  my_project_role: "PROJECT_ADMIN",
  my_permissions: [
    "project:view",
    "project:create_issue",
    "project:edit_issue",
    "project:move_issue",
    "project:assign_issue",
    "project:archive_issue",
    "project:add_comment",
    "project:view_internal_comments",
    "project:manage_labels",
    "project:manage_components",
    "project:manage_custom_fields",
    "project:edit_settings",
    "project:manage_members",
    "project:manage_boards",
    "project:manage_sprints",
    "project:manage_workflows",
    "project:view_reports",
    "project:invite_guests",
    "project:administer",
    "project:archive",
  ],
};

const PROJECT_2: ProjectReadExtended = {
  ...PROJECT_1,
  id: "proj-2",
  key: "OPS",
  name: "Cloud Operations",
  category: "OPERATIONS",
  is_archived: true,
  my_project_role: "DEVELOPER",
};

const STATS: ProjectStatisticsRead = {
  project_id: "proj-1",
  total_issues: 10,
  open_issues: 3,
  in_progress_issues: 2,
  resolved_issues: 4,
  closed_issues: 1,
  archived_issues: 0,
  overdue_issues: 1,
  member_count: 3,
  by_type: { EPIC: 1, STORY: 4, TASK: 3, BUG: 2 },
  by_priority: { HIGHEST: 2, HIGH: 3, MEDIUM: 4, LOW: 1 },
};

const SCRUM_BOARD: BoardRead = {
  id: "board-1",
  organization_id: "org-1",
  project_id: "proj-1",
  name: "CORE Scrum Board",
  board_type: "SCRUM",
  visibility: "PROJECT",
  filter_config: {},
  is_default: true,
  is_archived: false,
  columns: [],
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

const BACKLOG: SprintBacklogOverviewRead = {
  board_id: "board-1",
  project_id: "proj-1",
  sprints: [
    {
      id: "sp-1",
      organization_id: "org-1",
      project_id: "proj-1",
      board_id: "board-1",
      name: "Sprint 14",
      goal: "Ship Jira-inspired Workspace",
      status: "ACTIVE",
      issue_count: 4,
      total_story_points: 13,
      completed_story_points: 8,
      issues: [],
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    },
  ],
  backlog_issues: [],
  completed_sprints: [],
};

const SAMPLE_ISSUE: IssueRead = {
  id: "iss-1",
  organization_id: "org-1",
  project_id: "proj-1",
  project_key: "CORE",
  issue_number: 1,
  issue_key: "CORE-1",
  issue_type: "STORY",
  status: "OPEN",
  priority: "HIGHEST",
  summary: "Design dedicated project sidebar",
  description: "Ensure left nav routes work across viewports.",
  reporter_id: "u-owner",
  reporter: { id: "u-owner", full_name: "Alice Owner" },
  assignee_id: null,
  assignee: null,
  parent_id: null,
  parent: null,
  children: [],
  time_spent_minutes: 0,
  is_archived: false,
  labels: [],
  components: [],
  custom_fields: [],
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-14T00:00:00Z",
};

const PROJECT_MEMBERS: ProjectMemberRead[] = [
  {
    id: "pm-1",
    project_id: "proj-1",
    user_id: "u-owner",
    email: "owner@acme.io",
    full_name: "Alice Owner",
    role: "PROJECT_ADMIN",
    joined_at: "2026-12-12T00:00:00Z",
  },
  {
    id: "pm-2",
    project_id: "proj-1",
    user_id: "u-dev",
    email: "dev@acme.io",
    full_name: "Bob Developer",
    role: "DEVELOPER",
    joined_at: "2026-12-13T00:00:00Z",
  },
];

const COMPONENTS: ComponentRead[] = [
  {
    id: "comp-1",
    organization_id: "org-1",
    project_id: "proj-1",
    name: "Auth & RBAC",
    description: "JWT and PostgreSQL RLS boundary",
    lead_id: "u-owner",
    lead_name: "Alice Owner",
    is_archived: false,
    created_at: "2026-12-12T00:00:00Z",
    updated_at: "2026-12-12T00:00:00Z",
  },
];

describe("TaskFlow Jira-Inspired Enterprise Projects UX", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue("tok-jira");
    apiClient.setAccessToken("tok-jira");
    mockedStage2.getMe.mockResolvedValue(OWNER_USER);
    mockedStage2.getMyMemberships.mockResolvedValue([OWNER_MEM]);
    mockedStage2.listOrganizations.mockResolvedValue([ORG]);
    mockedStage2.listOrgMembers.mockResolvedValue({
      items: ORG_MEMBERS,
      total: ORG_MEMBERS.length,
      page: 1,
      page_size: 20,
    });
    mockedStage2.listProjectMembers.mockResolvedValue(PROJECT_MEMBERS);
    mockedStage2.listProjectInvitations.mockResolvedValue([]);
    mockedStage2.oidcProviders.mockResolvedValue({
      local_password_enabled: true,
      oidc_ready: true,
      oidc_enabled: false,
      provider_name: null,
    });
    mockedStage3.listOrgProjects.mockResolvedValue([PROJECT_1, PROJECT_2]);
    mockedStage3.getProject.mockResolvedValue(PROJECT_1);
    mockedStage3.getProjectStatistics.mockResolvedValue(STATS);
    mockedStage3.listLabels.mockResolvedValue([]);
    mockedStage3.listComponents.mockResolvedValue(COMPONENTS);
    mockedStage3.listCustomFields.mockResolvedValue([]);
    mockedStage3.searchProjectIssues.mockResolvedValue({
      items: [SAMPLE_ISSUE],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
    });
    mockedStage3.listHistory.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
      total_pages: 1,
    });
    mockedStage4.listBoards.mockResolvedValue([SCRUM_BOARD]);
    mockedStage4.getBacklog.mockResolvedValue(BACKLOG);
  });

  it("renders Project Directory filters, Grid/List toggle, and completes 4-step Create Project Wizard", async () => {
    const user = userEvent.setup();
    const createdProj: ProjectReadExtended = {
      ...PROJECT_1,
      id: "proj-3",
      key: "BILL",
      name: "Billing Engine",
      visibility: "PRIVATE",
    };
    mockedStage3.createProject.mockResolvedValue(createdProj);
    mockedStage4.createBoard.mockResolvedValue({ ...SCRUM_BOARD, id: "board-new", project_id: "proj-3" });
    mockedStage2.addProjectMember.mockResolvedValue(PROJECT_MEMBERS[1]);

    renderApp("/projects");

    expect(await screen.findByText("Core Platform")).toBeInTheDocument();
    expect(screen.getByText("Cloud Operations")).toBeInTheDocument();

    // Filter to Archived projects
    await user.click(screen.getByRole("button", { name: /Archived/i }));
    expect(screen.queryByText("Core Platform")).not.toBeInTheDocument();
    expect(screen.getByText("Cloud Operations")).toBeInTheDocument();

    // Switch back to All Projects & toggle List view
    await user.click(screen.getByRole("button", { name: /All Projects/i }));
    await user.click(screen.getByRole("button", { name: /^List$/i }));
    expect(screen.getByRole("table")).toBeInTheDocument();

    // Open 4-step Create Project Wizard
    await user.click(screen.getByRole("button", { name: /New Project/i }));
    await user.type(screen.getByPlaceholderText("Core Platform Engineering"), "Billing Engine");
    await user.clear(screen.getByPlaceholderText("ENG"));
    await user.type(screen.getByPlaceholderText("ENG"), "BILL");

    // Step 1 -> Step 2 (Methodology)
    await user.click(screen.getByRole("button", { name: /Next: Methodology/i }));
    expect(screen.getByText(/Continuous flow & WIP warnings/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Sprint planning & velocity/i }));

    // Step 2 -> Step 3 (Access)
    await user.click(screen.getByRole("button", { name: /Next: Access/i }));
    await user.selectOptions(screen.getByLabelText("Select member to add"), "u-dev");
    await user.click(screen.getByRole("button", { name: /^Add$/i }));
    expect(screen.getByText("Bob Developer")).toBeInTheDocument();

    // Step 3 -> Step 4 (Review & Create)
    await user.click(screen.getByRole("button", { name: /Next: Review/i }));
    expect(screen.getByText(/Zero-Trust|validated and enforced by backend RBAC/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Create Project$/i }));

    await waitFor(() => {
      expect(mockedStage3.createProject).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ key: "BILL", name: "Billing Engine", visibility: "PRIVATE" }),
      );
      expect(mockedStage4.createBoard).toHaveBeenCalledWith(
        "org-1",
        "proj-3",
        expect.objectContaining({ board_type: "SCRUM", is_default: true }),
      );
      expect(mockedStage2.addProjectMember).toHaveBeenCalledWith("org-1", "proj-3", {
        user_id: "u-dev",
        role: "DEVELOPER",
      });
    });
  });

  it("renders Dedicated Project Workspace sidebar, Overview Sprint Summary, and Summary charts", async () => {
    renderApp("/projects/proj-1?org=org-1");

    expect(await screen.findByText("Sprint 14")).toBeInTheDocument();
    expect(screen.getAllByText(/50%/i).length).toBeGreaterThan(0);
    const sidebar = screen.getByRole("navigation", { name: "Project Workspace Navigation" });
    expect(sidebar).toHaveTextContent("Overview");
    expect(sidebar).toHaveTextContent("Summary");
    expect(sidebar).toHaveTextContent("Backlog");
    expect(sidebar).toHaveTextContent("Active Sprints");
    expect(sidebar).toHaveTextContent("Components");
    expect(sidebar).toHaveTextContent("People");
    expect(sidebar).toHaveTextContent("Project Settings");

    cleanup();
    renderApp("/projects/proj-1/summary?org=org-1");
    expect(await screen.findByText("Status Overview")).toBeInTheDocument();
    expect(screen.getByText("Priority Breakdown")).toBeInTheDocument();
    expect(screen.getByText("Types of Work")).toBeInTheDocument();
  });

  it("supports Issues Split Detail View and Bulk Status update", async () => {
    const user = userEvent.setup();
    mockedStage3.updateIssueStatus.mockResolvedValue({ ...SAMPLE_ISSUE, status: "IN_PROGRESS" });

    renderApp("/projects/proj-1/issues?org=org-1");
    expect(await screen.findByText("Design dedicated project sidebar")).toBeInTheDocument();

    // Select row and apply bulk status update
    await user.click(screen.getByLabelText("Select CORE-1"));
    expect(screen.getByText("1 issue selected")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Bulk status update"), "IN_PROGRESS");

    await waitFor(() => {
      expect(mockedStage3.updateIssueStatus).toHaveBeenCalledWith("org-1", "iss-1", "IN_PROGRESS");
    });

    // Switch to Detail View
    await user.click(screen.getByRole("button", { name: /Detail View/i }));
    expect(await screen.findByRole("link", { name: /Open Full View/i })).toBeInTheDocument();
  });

  it("renders Project People, left-nav Settings, and Components CRUD with honest Releases notice", async () => {
    const user = userEvent.setup();
    mockedStage3.updateComponent.mockResolvedValue({ ...COMPONENTS[0], name: "Auth v2" });

    renderApp("/projects/proj-1/people?org=org-1");
    expect(await screen.findByText("Project-Scoped RBAC Boundary:")).toBeInTheDocument();
    expect(screen.getByText("Bob Developer")).toBeInTheDocument();

    cleanup();
    renderApp("/projects/proj-1/settings?org=org-1");
    expect(await screen.findByText("CORE Project Settings")).toBeInTheDocument();
    const settingsNav = screen.getByRole("navigation", { name: "Project settings sections" });
    await user.click(within(settingsNav).getByRole("button", { name: /^Permissions$/i }));
    expect(await screen.findByText("Project Permissions Scheme")).toBeInTheDocument();
    await user.click(within(settingsNav).getByRole("button", { name: /^Notifications$/i }));
    expect(await screen.findByText("Notifications Governance")).toBeInTheDocument();

    cleanup();
    renderApp("/projects/proj-1/components?org=org-1");
    expect(await screen.findByText("Auth & RBAC")).toBeInTheDocument();
    expect(screen.getByText(/Release version tracking is not yet exposed/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Edit Auth & RBAC" }));
    const compInput = screen.getByDisplayValue("Auth & RBAC");
    await user.clear(compInput);
    await user.type(compInput, "Auth v2");
    await user.click(screen.getByRole("button", { name: /Save Component/i }));

    await waitFor(() => {
      expect(mockedStage3.updateComponent).toHaveBeenCalledWith(
        "org-1",
        "proj-1",
        "comp-1",
        expect.objectContaining({ name: "Auth v2" }),
      );
    });
  });
});
