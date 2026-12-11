export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id?: string | null;
    details?: unknown;
  };
}

export interface UserRead {
  id: string;
  email: string;
  full_name: string;
  job_title?: string | null;
  avatar_url?: string | null;
  is_active: boolean;
  is_superadmin: boolean;
  auth_provider: string;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserRead;
}

export interface UserSessionRead {
  id: string;
  user_agent?: string | null;
  ip_address?: string | null;
  expires_at: string;
  revoked_at?: string | null;
  last_seen_at: string;
}

export interface UserOrgMembershipRead {
  id: string;
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  organization_status: string;
  role: "ORG_OWNER" | "ORG_ADMIN" | "MEMBER" | "GUEST" | string;
  status: string;
  permissions: string[];
  joined_at: string;
}

export interface OrganizationRead {
  id: string;
  name: string;
  slug: string;
  description?: string | null;
  status: "ACTIVE" | "SUSPENDED" | string;
  created_by_id?: string | null;
  created_at: string;
  updated_at: string;
  my_role?: string | null;
}

export interface OrganizationSettingsRead {
  organization_id: string;
  allow_guest_invites: boolean;
  require_mfa_oidc: boolean;
  default_member_role: string;
  settings_json: Record<string, unknown>;
  updated_at: string;
}

export interface OrganizationMemberRead {
  id: string;
  organization_id: string;
  user_id: string;
  email: string;
  full_name: string;
  job_title?: string | null;
  is_active: boolean;
  role: string;
  status: string;
  joined_at: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface OrganizationInviteRead {
  id: string;
  organization_id: string;
  email: string;
  role: string;
  team_id?: string | null;
  expires_at: string;
  accepted_at?: string | null;
  revoked_at?: string | null;
  created_at: string;
  invitation_token?: string | null;
}

export interface RoleMatrixEntry {
  role: string;
  permissions: string[];
}

export interface OrganizationPermissionsResponse {
  organization_id: string;
  my_role?: string | null;
  my_permissions: string[];
  org_roles: RoleMatrixEntry[];
  project_roles: RoleMatrixEntry[];
}

export interface TeamMemberRead {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  job_title?: string | null;
  role: string;
  joined_at: string;
}

export interface TeamRead {
  id: string;
  organization_id: string;
  name: string;
  department?: string | null;
  description?: string | null;
  lead_id?: string | null;
  is_archived: boolean;
  member_count: number;
  created_at: string;
  updated_at: string;
}

export interface TeamDetailRead extends TeamRead {
  members: TeamMemberRead[];
}

export interface ProjectRead {
  id: string;
  organization_id: string;
  key: string;
  name: string;
  description?: string | null;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
  my_project_role?: string | null;
  my_permissions: string[];
}

export interface AssignedProjectRead extends ProjectRead {
  organization_name: string;
  organization_slug: string;
  org_role: string;
}

export interface ProjectMemberRead {
  id: string;
  project_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  joined_at: string;
}

export interface ProjectInviteRead {
  id: string;
  organization_id: string;
  project_id: string;
  email: string;
  role: string;
  expires_at: string;
  accepted_at?: string | null;
  revoked_at?: string | null;
  created_at: string;
  invitation_token?: string | null;
}

export interface ProjectInvitePreviewResponse {
  project_id: string;
  project_name: string;
  project_key: string;
  organization_id: string;
  organization_name: string;
  invited_email: string;
  role: string;
  account_exists: boolean;
  expired: boolean;
  already_accepted: boolean;
  revoked: boolean;
}

export interface AuditEventRead {
  id: string;
  organization_id?: string | null;
  actor_id?: string | null;
  actor_email?: string | null;
  action: string;
  resource_type: string;
  resource_id?: string | null;
  outcome: string;
  ip_address?: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
}
