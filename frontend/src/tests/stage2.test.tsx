import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { AppRoutesSwitch } from "@/routes/AppRoutes";
import * as apiClient from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";
import type {
  AssignedProjectRead,
  OrganizationRead,
  TeamRead,
  TokenResponse,
  UserOrgMembershipRead,
  UserRead,
} from "@/types/stage2";

vi.mock("@/services/taskflow-api", () => ({
  taskflowApi: {
    register: vi.fn(),
    login: vi.fn(),
    logout: vi.fn(),
    forgotPassword: vi.fn(),
    resetPassword: vi.fn(),
    changePassword: vi.fn(),
    listSessions: vi.fn(),
    revokeSession: vi.fn(),
    oidcProviders: vi.fn(),
    getMe: vi.fn(),
    updateMe: vi.fn(),
    getMyMemberships: vi.fn(),
    getMyAssignedProjects: vi.fn(),
    listGlobalUsers: vi.fn(),
    updateUserStatus: vi.fn(),
    listOrganizations: vi.fn(),
    createOrganization: vi.fn(),
    updateOrganization: vi.fn(),
    updateOrganizationStatus: vi.fn(),
    getOrgSettings: vi.fn(),
    updateOrgSettings: vi.fn(),
    getOrgPermissions: vi.fn(),
    listOrgMembers: vi.fn(),
    updateOrgMember: vi.fn(),
    removeOrgMember: vi.fn(),
    transferOwnership: vi.fn(),
    listOrgInvitations: vi.fn(),
    createOrgInvitation: vi.fn(),
    revokeOrgInvitation: vi.fn(),
    acceptOrgInvitation: vi.fn(),
    listTeams: vi.fn(),
    createTeam: vi.fn(),
    getTeam: vi.fn(),
    updateTeam: vi.fn(),
    deleteTeam: vi.fn(),
    addTeamMember: vi.fn(),
    removeTeamMember: vi.fn(),
    listOrgProjects: vi.fn(),
    createProject: vi.fn(),
    listProjectMembers: vi.fn(),
    addProjectMember: vi.fn(),
    listProjectInvitations: vi.fn(),
    createProjectInvitation: vi.fn(),
    previewProjectInvitation: vi.fn(),
    acceptProjectInvitation: vi.fn(),
    acceptAndRegisterProjectInvitation: vi.fn(),
    listAuditLogs: vi.fn(),
  },
}));

const mockedApi = vi.mocked(taskflowApi);

function renderApp(initialPath = "/") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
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

const ADMIN_USER: UserRead = {
  id: "u-admin",
  email: "admin@acme.io",
  full_name: "Alice Admin",
  is_active: true,
  is_superadmin: false,
  auth_provider: "local",
  created_at: "2026-12-11T00:00:00Z",
};

const GUEST_USER: UserRead = {
  id: "u-guest",
  email: "client@external.io",
  full_name: "External Client",
  is_active: true,
  is_superadmin: false,
  auth_provider: "local",
  created_at: "2026-12-11T00:00:00Z",
};

const ORGS: OrganizationRead[] = [
  {
    id: "org-1",
    name: "Acme Corp",
    slug: "acme-corp",
    status: "ACTIVE",
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
    my_role: "ORG_ADMIN",
  },
  {
    id: "org-2",
    name: "Beta Labs",
    slug: "beta-labs",
    status: "ACTIVE",
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
    my_role: "MEMBER",
  },
];

const MEMBERSHIPS: UserOrgMembershipRead[] = [
  {
    id: "mem-1",
    organization_id: "org-1",
    organization_name: "Acme Corp",
    organization_slug: "acme-corp",
    organization_status: "ACTIVE",
    role: "ORG_ADMIN",
    status: "ACTIVE",
    permissions: [
      "org:create_project",
      "org:manage_members",
      "org:manage_settings",
      "org:manage_teams",
      "org:view",
      "org:view_audit_logs",
      "org:view_directory",
    ],
    joined_at: "2026-12-11T00:00:00Z",
  },
  {
    id: "mem-2",
    organization_id: "org-2",
    organization_name: "Beta Labs",
    organization_slug: "beta-labs",
    organization_status: "ACTIVE",
    role: "MEMBER",
    status: "ACTIVE",
    permissions: ["org:view", "org:view_directory"],
    joined_at: "2026-12-11T00:00:00Z",
  },
];

describe("TaskFlow Stage 2 Frontend Flows", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue(null);
    mockedApi.oidcProviders.mockResolvedValue({
      local_password_enabled: true,
      oidc_ready: true,
      oidc_enabled: false,
      provider_name: null,
    });
    mockedApi.listOrgProjects.mockResolvedValue([]);
  });

  it("handles login and permission-based navigation + organization switching", async () => {
    const tokenRes: TokenResponse = {
      access_token: "tok-123",
      token_type: "bearer",
      expires_in: 900,
      user: ADMIN_USER,
    };
    mockedApi.login.mockResolvedValue(tokenRes);
    mockedApi.getMyMemberships.mockResolvedValue(MEMBERSHIPS);
    mockedApi.listOrganizations.mockResolvedValue(ORGS);

    const user = userEvent.setup();
    renderApp("/login");

    await user.type(await screen.findByLabelText(/work email/i), "admin@acme.io");
    await user.type(screen.getByLabelText(/password/i), "StrongPass123");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(screen.getByText(/organization overview/i)).toBeInTheDocument();
    });

    // ORG_ADMIN sees Invitations and Audit Logs links
    expect(screen.getByRole("link", { name: /invitations/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /audit logs/i })).toBeInTheDocument();

    // Switch organization to Beta Labs (where role is MEMBER)
    const switcher = screen.getByLabelText(/organization switcher/i);
    await user.selectOptions(switcher, "org-2");

    // Admin links disappear cleanly for MEMBER role
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: /invitations/i })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: /audit logs/i })).not.toBeInTheDocument();
    });
  });

  it("supports registration flow", async () => {
    mockedApi.register.mockResolvedValue({
      access_token: "reg-tok",
      token_type: "bearer",
      expires_in: 900,
      user: ADMIN_USER,
    });
    mockedApi.getMyMemberships.mockResolvedValue([]);
    mockedApi.listOrganizations.mockResolvedValue([]);

    const user = userEvent.setup();
    renderApp("/register");

    await user.type(await screen.findByLabelText(/full name/i), "Alice Admin");
    await user.type(screen.getByLabelText(/work email/i), "alice@acme.io");
    await user.type(screen.getByLabelText(/password/i), "Enterprise123");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    await waitFor(() => {
      expect(mockedApi.register).toHaveBeenCalledWith(
        expect.objectContaining({ email: "alice@acme.io", full_name: "Alice Admin" }),
      );
    });
  });

  it("supports team creation & listing for org admins", async () => {
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue("tok-active");
    mockedApi.getMe.mockResolvedValue(ADMIN_USER);
    mockedApi.getMyMemberships.mockResolvedValue([MEMBERSHIPS[0]]);
    mockedApi.listOrganizations.mockResolvedValue([ORGS[0]]);
    mockedApi.listOrgMembers.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 });
    const initialTeams: TeamRead[] = [];
    const createdTeam: TeamRead = {
      id: "team-1",
      organization_id: "org-1",
      name: "Platform Core",
      department: "Engineering",
      description: "Infra",
      is_archived: false,
      member_count: 1,
      created_at: "2026-12-11T00:00:00Z",
      updated_at: "2026-12-11T00:00:00Z",
    };
    mockedApi.listTeams.mockResolvedValueOnce(initialTeams).mockResolvedValue([createdTeam]);
    mockedApi.createTeam.mockResolvedValue({ ...createdTeam, members: [] });

    const user = userEvent.setup();
    renderApp("/teams");

    await user.type(await screen.findByPlaceholderText(/team name/i), "Platform Core");
    await user.type(screen.getByPlaceholderText(/department/i), "Engineering");
    await user.click(screen.getByRole("button", { name: /create team/i }));

    await waitFor(() => {
      expect(mockedApi.createTeam).toHaveBeenCalledWith(
        "org-1",
        expect.objectContaining({ name: "Platform Core", department: "Engineering" }),
      );
      expect(screen.getByText("Platform Core")).toBeInTheDocument();
    });
  });

  it("enforces guest restrictions in navigation and route guards", async () => {
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue("tok-guest");
    mockedApi.getMe.mockResolvedValue(GUEST_USER);
    mockedApi.getMyMemberships.mockResolvedValue([
      {
        id: "mem-guest",
        organization_id: "org-1",
        organization_name: "Acme Corp",
        organization_slug: "acme-corp",
        organization_status: "ACTIVE",
        role: "GUEST",
        status: "ACTIVE",
        permissions: [],
        joined_at: "2026-12-11T00:00:00Z",
      },
    ]);
    mockedApi.listOrganizations.mockResolvedValue([{ ...ORGS[0], my_role: "GUEST" }]);
    const assignedProjects: AssignedProjectRead[] = [
      {
        id: "proj-1",
        organization_id: "org-1",
        key: "ALPHA",
        name: "Client Portal",
        is_archived: false,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
        my_project_role: "GUEST",
        my_permissions: ["project:view", "project:create_issue"],
        organization_name: "Acme Corp",
        organization_slug: "acme-corp",
        org_role: "GUEST",
      },
    ];
    mockedApi.getMyAssignedProjects.mockResolvedValue(assignedProjects);

    // Attempting to deep-link directly to /members redirects Guest to /guest/projects
    renderApp("/members");

    await waitFor(() => {
      expect(screen.getByText(/external guest scope/i)).toBeInTheDocument();
      expect(screen.getByText(/client portal/i)).toBeInTheDocument();
    });

    expect(screen.queryByRole("link", { name: /^members$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^teams$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /audit logs/i })).not.toBeInTheDocument();
  });

  it("supports external guest registration and acceptance on project invitation", async () => {
    mockedApi.previewProjectInvitation.mockResolvedValue({
      project_id: "proj-1",
      project_name: "Client Alpha",
      project_key: "ALPHA",
      organization_id: "org-1",
      organization_name: "Acme Corp",
      invited_email: "client@external.io",
      role: "GUEST",
      account_exists: false,
      expired: false,
      already_accepted: false,
      revoked: false,
    });
    mockedApi.acceptAndRegisterProjectInvitation.mockResolvedValue({
      access_token: "guest-tok",
      token_type: "bearer",
      expires_in: 900,
      user: GUEST_USER,
    });
    mockedApi.getMyMemberships.mockResolvedValue([
      {
        id: "mem-guest",
        organization_id: "org-1",
        organization_name: "Acme Corp",
        organization_slug: "acme-corp",
        organization_status: "ACTIVE",
        role: "GUEST",
        status: "ACTIVE",
        permissions: [],
        joined_at: "2026-12-11T00:00:00Z",
      },
    ]);
    mockedApi.listOrganizations.mockResolvedValue([{ ...ORGS[0], my_role: "GUEST" }]);
    mockedApi.getMyAssignedProjects.mockResolvedValue([]);

    const user = userEvent.setup();
    renderApp("/invitations/accept?type=project&token=raw-guest-token");

    await user.type(await screen.findByPlaceholderText(/your full name/i), "External Client");
    await user.type(screen.getByPlaceholderText(/create password/i), "GuestPass123");
    await user.click(screen.getByRole("button", { name: /create account & accept/i }));

    await waitFor(() => {
      expect(mockedApi.acceptAndRegisterProjectInvitation).toHaveBeenCalledWith(
        "raw-guest-token",
        { full_name: "External Client", password: "GuestPass123" },
      );
      expect(screen.getByText(/external guest scope/i)).toBeInTheDocument();
    });
  });
});
