import { apiRequest } from "@/services/api-client";
import type {
  AssignedProjectRead,
  AuditEventRead,
  OrganizationInviteRead,
  OrganizationMemberRead,
  OrganizationPermissionsResponse,
  OrganizationRead,
  OrganizationSettingsRead,
  PaginatedResponse,
  ProjectInvitePreviewResponse,
  ProjectInviteRead,
  ProjectMemberRead,
  ProjectRead,
  TeamDetailRead,
  TeamRead,
  TokenResponse,
  UserOrgMembershipRead,
  UserRead,
  UserSessionRead,
} from "@/types/stage2";

export const taskflowApi = {
  // Authentication
  register(payload: { email: string; full_name: string; password: string; job_title?: string }) {
    return apiRequest<TokenResponse>("/auth/register", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify(payload),
    });
  },
  login(payload: { email: string; password: string }) {
    return apiRequest<TokenResponse>("/auth/login", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify(payload),
    });
  },
  logout() {
    return apiRequest<{ message: string }>("/auth/logout", { method: "POST" });
  },
  forgotPassword(email: string) {
    return apiRequest<{ message: string; reset_token?: string | null }>("/auth/forgot-password", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify({ email }),
    });
  },
  resetPassword(token: string, new_password: string) {
    return apiRequest<{ message: string }>("/auth/reset-password", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify({ token, new_password }),
    });
  },
  changePassword(current_password: string, new_password: string) {
    return apiRequest<{ message: string }>("/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    });
  },
  listSessions() {
    return apiRequest<UserSessionRead[]>("/auth/sessions");
  },
  revokeSession(sessionId: string) {
    return apiRequest<{ message: string }>(`/auth/sessions/${sessionId}`, { method: "DELETE" });
  },
  oidcProviders() {
    return apiRequest<{
      local_password_enabled: boolean;
      oidc_ready: boolean;
      oidc_enabled: boolean;
      provider_name?: string | null;
    }>("/auth/oidc/providers", { skipAuth: true });
  },

  // Users
  getMe() {
    return apiRequest<UserRead>("/users/me");
  },
  updateMe(payload: { full_name?: string; job_title?: string; avatar_url?: string }) {
    return apiRequest<UserRead>("/users/me", { method: "PATCH", body: JSON.stringify(payload) });
  },
  getMyMemberships() {
    return apiRequest<UserOrgMembershipRead[]>("/users/me/memberships");
  },
  getMyAssignedProjects() {
    return apiRequest<AssignedProjectRead[]>("/users/me/projects");
  },
  listGlobalUsers(params: { q?: string; page?: number; page_size?: number } = {}) {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    if (params.page) sp.set("page", String(params.page));
    if (params.page_size) sp.set("page_size", String(params.page_size));
    const qs = sp.toString();
    return apiRequest<PaginatedResponse<UserRead>>(`/users${qs ? `?${qs}` : ""}`);
  },
  updateUserStatus(userId: string, is_active: boolean) {
    return apiRequest<UserRead>(`/users/${userId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ is_active }),
    });
  },

  // Organizations
  listOrganizations() {
    return apiRequest<OrganizationRead[]>("/organizations");
  },
  createOrganization(payload: {
    name: string;
    slug: string;
    description?: string;
    owner_user_id?: string;
  }) {
    return apiRequest<OrganizationRead>("/organizations", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateOrganization(orgId: string, payload: { name?: string; description?: string }) {
    return apiRequest<OrganizationRead>(`/organizations/${orgId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  updateOrganizationStatus(orgId: string, status: "ACTIVE" | "SUSPENDED") {
    return apiRequest<OrganizationRead>(`/organizations/${orgId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },
  getOrgSettings(orgId: string) {
    return apiRequest<OrganizationSettingsRead>(`/organizations/${orgId}/settings`);
  },
  updateOrgSettings(
    orgId: string,
    payload: { allow_guest_invites?: boolean; require_mfa_oidc?: boolean; default_member_role?: string },
  ) {
    return apiRequest<OrganizationSettingsRead>(`/organizations/${orgId}/settings`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  getOrgPermissions(orgId: string) {
    return apiRequest<OrganizationPermissionsResponse>(`/organizations/${orgId}/permissions`);
  },
  listOrgMembers(orgId: string, params: { q?: string; role?: string; page?: number } = {}) {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    if (params.role) sp.set("role", params.role);
    if (params.page) sp.set("page", String(params.page));
    const qs = sp.toString();
    return apiRequest<PaginatedResponse<OrganizationMemberRead>>(
      `/organizations/${orgId}/members${qs ? `?${qs}` : ""}`,
    );
  },
  updateOrgMember(orgId: string, membershipId: string, payload: { role?: string; status?: string }) {
    return apiRequest<OrganizationMemberRead>(`/organizations/${orgId}/members/${membershipId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  removeOrgMember(orgId: string, membershipId: string) {
    return apiRequest<{ message: string }>(`/organizations/${orgId}/members/${membershipId}`, {
      method: "DELETE",
    });
  },
  transferOwnership(orgId: string, new_owner_user_id: string) {
    return apiRequest<{ message: string }>(`/organizations/${orgId}/transfer-ownership`, {
      method: "POST",
      body: JSON.stringify({ new_owner_user_id }),
    });
  },
  listOrgInvitations(orgId: string) {
    return apiRequest<OrganizationInviteRead[]>(`/organizations/${orgId}/invitations`);
  },
  createOrgInvitation(
    orgId: string,
    payload: { email: string; role: string; team_id?: string | null },
  ) {
    return apiRequest<OrganizationInviteRead>(`/organizations/${orgId}/invitations`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  revokeOrgInvitation(orgId: string, invitationId: string) {
    return apiRequest<{ message: string }>(`/organizations/${orgId}/invitations/${invitationId}`, {
      method: "DELETE",
    });
  },
  acceptOrgInvitation(token: string) {
    return apiRequest<{
      message: string;
      organization_id: string;
      organization_name: string;
      role: string;
    }>(`/invitations/organizations/${encodeURIComponent(token)}/accept`, { method: "POST" });
  },

  // Teams
  listTeams(orgId: string, includeArchived = false) {
    return apiRequest<TeamRead[]>(
      `/organizations/${orgId}/teams?include_archived=${includeArchived}`,
    );
  },
  createTeam(
    orgId: string,
    payload: { name: string; department?: string; description?: string; lead_id?: string | null },
  ) {
    return apiRequest<TeamDetailRead>(`/organizations/${orgId}/teams`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  getTeam(orgId: string, teamId: string) {
    return apiRequest<TeamDetailRead>(`/organizations/${orgId}/teams/${teamId}`);
  },
  updateTeam(
    orgId: string,
    teamId: string,
    payload: { name?: string; department?: string; description?: string; lead_id?: string | null; is_archived?: boolean },
  ) {
    return apiRequest<TeamDetailRead>(`/organizations/${orgId}/teams/${teamId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  deleteTeam(orgId: string, teamId: string) {
    return apiRequest<{ message: string }>(`/organizations/${orgId}/teams/${teamId}`, {
      method: "DELETE",
    });
  },
  addTeamMember(orgId: string, teamId: string, payload: { user_id: string; role: string }) {
    return apiRequest<TeamDetailRead>(`/organizations/${orgId}/teams/${teamId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  removeTeamMember(orgId: string, teamId: string, userId: string) {
    return apiRequest<{ message: string }>(
      `/organizations/${orgId}/teams/${teamId}/members/${userId}`,
      { method: "DELETE" },
    );
  },

  // Projects & Guest Invitations
  listOrgProjects(orgId: string) {
    return apiRequest<ProjectRead[]>(`/organizations/${orgId}/projects`);
  },
  createProject(orgId: string, payload: { key: string; name: string; description?: string }) {
    return apiRequest<ProjectRead>(`/organizations/${orgId}/projects`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  listProjectMembers(orgId: string, projectId: string) {
    return apiRequest<ProjectMemberRead[]>(`/organizations/${orgId}/projects/${projectId}/members`);
  },
  addProjectMember(orgId: string, projectId: string, payload: { user_id: string; role: string }) {
    return apiRequest<ProjectMemberRead>(`/organizations/${orgId}/projects/${projectId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  listProjectInvitations(orgId: string, projectId: string) {
    return apiRequest<ProjectInviteRead[]>(
      `/organizations/${orgId}/projects/${projectId}/invitations`,
    );
  },
  createProjectInvitation(orgId: string, projectId: string, payload: { email: string; role: string }) {
    return apiRequest<ProjectInviteRead>(
      `/organizations/${orgId}/projects/${projectId}/invitations`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  previewProjectInvitation(token: string) {
    return apiRequest<ProjectInvitePreviewResponse>(
      `/invitations/projects/${encodeURIComponent(token)}/preview`,
      { skipAuth: true },
    );
  },
  acceptProjectInvitation(token: string) {
    return apiRequest<{
      message: string;
      organization_id: string;
      project_id: string;
      project_name: string;
      role: string;
    }>(`/invitations/projects/${encodeURIComponent(token)}/accept`, { method: "POST" });
  },
  acceptAndRegisterProjectInvitation(
    token: string,
    payload: { full_name: string; password: string; job_title?: string },
  ) {
    return apiRequest<TokenResponse>(
      `/invitations/projects/${encodeURIComponent(token)}/accept-register`,
      { method: "POST", skipAuth: true, body: JSON.stringify(payload) },
    );
  },

  // Audit Logs
  listAuditLogs(orgId: string, params: { action?: string; page?: number } = {}) {
    const sp = new URLSearchParams();
    if (params.action) sp.set("action", params.action);
    if (params.page) sp.set("page", String(params.page));
    const qs = sp.toString();
    return apiRequest<PaginatedResponse<AuditEventRead>>(
      `/organizations/${orgId}/audit-logs${qs ? `?${qs}` : ""}`,
    );
  },
};
