import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { AppRoutesSwitch } from "@/routes/AppRoutes";
import * as apiClient from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { OrganizationRead, UserOrgMembershipRead, UserRead } from "@/types/stage2";
import type { IssueRead, ProjectReadExtended } from "@/types/stage3";

vi.mock("@/services/taskflow-api", () => ({
  taskflowApi: {
    getMe: vi.fn(),
    getMyMemberships: vi.fn(),
    listOrganizations: vi.fn(),
    listOrgMembers: vi.fn(),
    listProjectMembers: vi.fn(),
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
    archiveIssue: vi.fn(),
    restoreIssue: vi.fn(),
    putIssueCustomFields: vi.fn(),
    listLinks: vi.fn(),
    addLink: vi.fn(),
    removeLink: vi.fn(),
    listComments: vi.fn(),
    createComment: vi.fn(),
    updateComment: vi.fn(),
    deleteComment: vi.fn(),
    listHistory: vi.fn(),
    listMyIssues: vi.fn(),
    updateProjectMember: vi.fn(),
    removeProjectMember: vi.fn(),
  },
}));

const mockedStage2 = vi.mocked(taskflowApi);
const mockedStage3 = vi.mocked(stage3Api);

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

const GUEST_USER: UserRead = {
  id: "u-guest",
  email: "guest@client.io",
  full_name: "External Guest",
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

const MEMBER_MEM: UserOrgMembershipRead = {
  ...OWNER_MEM,
  id: "m-member",
  role: "MEMBER",
  permissions: ["org:view_directory", "org:view"],
};

const GUEST_MEM: UserOrgMembershipRead = {
  ...OWNER_MEM,
  id: "m-guest",
  role: "GUEST",
  permissions: [],
};

const SAMPLE_PROJECT: ProjectReadExtended = {
  id: "proj-1",
  organization_id: "org-1",
  key: "CORE",
  name: "Core Platform",
  description: "Backend platform",
  lead_name: "Alice Owner",
  category: "SOFTWARE",
  visibility: "PRIVATE",
  status: "ACTIVE",
  next_issue_number: 1,
  is_archived: false,
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
  my_project_role: "PROJECT_ADMIN",
  my_permissions: [
    "project:view",
    "project:create_issue",
    "project:edit_issue",
    "project:move_issue",
    "project:assign_issue",
    "project:archive_issue",
    "project:add_comment",
    "project:moderate_comments",
    "project:view_internal_comments",
    "project:manage_labels",
    "project:manage_components",
    "project:manage_custom_fields",
    "project:edit_settings",
    "project:manage_members",
    "project:archive",
  ],
};

const SAMPLE_ISSUE: IssueRead = {
  id: "iss-1",
  organization_id: "org-1",
  project_id: "proj-1",
  project_key: "CORE",
  issue_number: 1,
  issue_key: "CORE-1",
  issue_type: "BUG",
  status: "OPEN",
  priority: "HIGHEST",
  summary: "Harden PostgreSQL RLS policies",
  description: "Verify all tenant tables fail closed",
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
  custom_fields: [
    {
      field_id: "cf-1",
      field_key: "env",
      field_name: "Environment",
      field_type: "SINGLE_SELECT",
      is_required: true,
      value: "prod",
    },
  ],
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

describe("TaskFlow Stage 3 Frontend Flows", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue("tok-s3");
    mockedStage2.oidcProviders.mockResolvedValue({
      local_password_enabled: true,
      oidc_ready: true,
      oidc_enabled: false,
      provider_name: null,
    });
    mockedStage2.listOrganizations.mockResolvedValue([ORG]);
    mockedStage2.listOrgMembers.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });
    mockedStage2.listProjectMembers.mockResolvedValue([]);
    mockedStage3.listLabels.mockResolvedValue([]);
    mockedStage3.listComponents.mockResolvedValue([]);
    mockedStage3.listCustomFields.mockResolvedValue([]);
  });

  it("shows New Project button for ORG_OWNER and creates a project", async () => {
    mockedStage2.getMe.mockResolvedValue(OWNER_USER);
    mockedStage2.getMyMemberships.mockResolvedValue([OWNER_MEM]);
    mockedStage3.listOrgProjects.mockResolvedValue([SAMPLE_PROJECT]);
    mockedStage3.createProject.mockResolvedValue({
      ...SAMPLE_PROJECT,
      id: "proj-2",
      key: "SEC",
      name: "Security Vault",
    });

    const user = userEvent.setup();
    renderApp("/projects");

    const createBtn = await screen.findByRole("button", { name: /new project/i });
    await user.click(createBtn);

    await user.type(screen.getByPlaceholderText("ENG"), "SEC");
    await user.type(screen.getByPlaceholderText("Core Platform Engineering"), "Security Vault");
    await user.click(screen.getByRole("button", { name: /create project/i }));

    await waitFor(() => {
      expect(mockedStage3.createProject).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ key: "SEC", name: "Security Vault" }),
      );
    });
  });

  it("hides New Project button for plain MEMBER without org:create_project", async () => {
    mockedStage2.getMe.mockResolvedValue(OWNER_USER);
    mockedStage2.getMyMemberships.mockResolvedValue([MEMBER_MEM]);
    mockedStage3.listOrgProjects.mockResolvedValue([SAMPLE_PROJECT]);
    renderApp("/projects");
    const matches = await screen.findAllByText(/core platform/i);
    expect(matches.length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /new project/i })).not.toBeInTheDocument();
  });

  it("renders Project Overview statistics from real API endpoint", async () => {
    mockedStage2.getMe.mockResolvedValue(OWNER_USER);
    mockedStage2.getMyMemberships.mockResolvedValue([OWNER_MEM]);
    mockedStage3.getProject.mockResolvedValue(SAMPLE_PROJECT);
    mockedStage3.getProjectStatistics.mockResolvedValue({
      project_id: "proj-1",
      total_issues: 14,
      open_issues: 5,
      in_progress_issues: 4,
      resolved_issues: 3,
      closed_issues: 2,
      archived_issues: 1,
      overdue_issues: 2,
      member_count: 6,
      by_type: { BUG: 4, TASK: 10 },
      by_priority: { HIGHEST: 2, MEDIUM: 12 },
    });
    mockedStage3.searchProjectIssues.mockResolvedValue({
      items: [SAMPLE_ISSUE],
      total: 1,
      page: 1,
      page_size: 6,
      total_pages: 1,
    });

    renderApp("/projects/proj-1");

    expect(await screen.findByText("14")).toBeInTheDocument();
    expect(screen.getByText(/CORE-1/)).toBeInTheDocument();
    expect(screen.getByText(/Harden PostgreSQL RLS policies/)).toBeInTheDocument();
  });

  it("supports Issue List search, filtering, and Issue Creation modal with custom fields", async () => {
    mockedStage2.getMe.mockResolvedValue(OWNER_USER);
    mockedStage2.getMyMemberships.mockResolvedValue([OWNER_MEM]);
    mockedStage3.getProject.mockResolvedValue(SAMPLE_PROJECT);
    mockedStage3.listCustomFields.mockResolvedValue([
      {
        id: "cf-1",
        organization_id: "org-1",
        project_id: "proj-1",
        name: "Environment",
        field_key: "env",
        field_type: "SINGLE_SELECT",
        is_required: true,
        options: ["prod", "staging"],
        is_archived: false,
        created_at: "2026-12-12T00:00:00Z",
        updated_at: "2026-12-12T00:00:00Z",
      },
    ]);
    mockedStage3.searchProjectIssues.mockResolvedValue({
      items: [SAMPLE_ISSUE],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
    });
    mockedStage3.createIssue.mockResolvedValue({ ...SAMPLE_ISSUE, id: "iss-2", issue_key: "CORE-2" });

    const user = userEvent.setup();
    renderApp("/projects/proj-1/issues");

    expect(await screen.findByText(/Harden PostgreSQL RLS policies/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /create issue/i }));

    await user.type(screen.getByPlaceholderText(/concise action-oriented title/i), "Fix FTS ranking");
    await user.selectOptions(screen.getByLabelText(/environment/i), "prod");
    const submitBtns = screen.getAllByRole("button", { name: /create issue/i });
    await user.click(submitBtns[submitBtns.length - 1]);

    await waitFor(() => {
      expect(mockedStage3.createIssue).toHaveBeenCalledWith(
        "org-1",
        "proj-1",
        expect.objectContaining({
          summary: "Fix FTS ranking",
          custom_fields: { env: "prod" },
        }),
      );
    });
  });

  it("renders Issue Detail comments, Activity Timeline, and enforces GUEST / VIEWER UI restrictions", async () => {
    mockedStage2.getMe.mockResolvedValue(GUEST_USER);
    mockedStage2.getMyMemberships.mockResolvedValue([GUEST_MEM]);
    mockedStage3.getProject.mockResolvedValue({
      ...SAMPLE_PROJECT,
      my_project_role: "GUEST",
      my_permissions: ["project:view", "project:create_issue", "project:add_comment"],
    });
    mockedStage3.getIssue.mockResolvedValue(SAMPLE_ISSUE);
    mockedStage3.listLinks.mockResolvedValue([]);
    mockedStage3.listComments.mockResolvedValue({
      items: [
        {
          id: "c-1",
          organization_id: "org-1",
          project_id: "proj-1",
          issue_id: "iss-1",
          author_id: "u-owner",
          author: { id: "u-owner", full_name: "Alice Owner" },
          content: "Public update for client review",
          visibility: "EXTERNAL",
          is_edited: false,
          created_at: "2026-12-12T00:00:00Z",
          updated_at: "2026-12-12T00:00:00Z",
        },
      ],
      total: 1,
      page: 1,
      page_size: 25,
      total_pages: 1,
    });
    mockedStage3.listHistory.mockResolvedValue({
      items: [
        {
          id: "h-1",
          issue_id: "iss-1",
          actor_id: "u-owner",
          actor_name: "Alice Owner",
          event_type: "ISSUE_CREATED",
          new_value: "CORE-1",
          visibility: "EXTERNAL",
          metadata_json: {},
          created_at: "2026-12-12T00:00:00Z",
        },
      ],
      total: 1,
      page: 1,
      page_size: 30,
      total_pages: 1,
    });
    mockedStage3.createComment.mockResolvedValue({
      id: "c-2",
      organization_id: "org-1",
      project_id: "proj-1",
      issue_id: "iss-1",
      author_id: "u-guest",
      author: { id: "u-guest", full_name: "External Guest" },
      content: "Confirmed on staging",
      visibility: "EXTERNAL",
      is_edited: false,
      created_at: "2026-12-12T01:00:00Z",
      updated_at: "2026-12-12T01:00:00Z",
    });

    const user = userEvent.setup();
    renderApp("/projects/proj-1/issues/iss-1?org=org-1");

    expect(await screen.findByText(/Public update for client review/)).toBeInTheDocument();
    // Guest sees EXTERNAL Only badge (no INTERNAL visibility dropdown) and no Archive/Save edit buttons
    expect(screen.getByText(/EXTERNAL Only/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /archive issue/i })).not.toBeInTheDocument();

    await user.type(screen.getByPlaceholderText(/external comment/i), "Confirmed on staging");
    await user.click(screen.getByRole("button", { name: /post comment/i }));

    await waitFor(() => {
      expect(mockedStage3.createComment).toHaveBeenCalledWith("org-1", "iss-1", {
        content: "Confirmed on staging",
        visibility: "EXTERNAL",
      });
    });

    // Switch to Activity History tab
    await user.click(screen.getByRole("button", { name: /activity history/i }));
    expect(await screen.findByText("ISSUE_CREATED")).toBeInTheDocument();
  });
});
