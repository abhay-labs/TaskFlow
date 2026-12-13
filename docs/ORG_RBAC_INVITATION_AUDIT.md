# TaskFlow — Enterprise Organization Ownership, RBAC & Invitation Management Audit (Phase 0)

**Audit Date:** 2026-12-14
**Repository:** `E:\taskflow\` (`main` @ `0aad9a8d81cfa71a701a73f11dd7d3722ead702b`)
**Alembic Head (Code & Live DB):** `0014_stage7d_automation`
**Audit Mode:** Strictly read-only inspection (no code changes, no database mutations, no migrations executed)

---

## 1. Current Role Architecture

### 1.1 Platform vs Organization vs Project Separation
TaskFlow enforces three identity/authorization layers in `backend/app/core/permissions.py` and `backend/app/modules/auth/models.py`:

| Layer | Identifier / Model | Current Values | Storage & Enforcement |
|---|---|---|---|
| **Platform** | `users.is_superadmin` (`BOOLEAN`) | `true` / `false` (`SUPER_ADMIN`) | `require_superadmin` in `auth/dependencies.py`; dedicated PostgreSQL role `taskflow_superadmin` & `tf_sa_*` SECURITY DEFINER routines |
| **Organization** | `organization_memberships.role` (`VARCHAR(20)`) | `ORG_OWNER`, `ORG_ADMIN`, `MEMBER`, `GUEST` | `OrgRoleLevel` (`OWNER=40`, `ADMIN=30`, `MEMBER=20`, `GUEST=10`); `require_org_access(permission)` in `organizations/dependencies.py` |
| **Project** | `project_memberships.role` (`VARCHAR(20)`) | `PROJECT_ADMIN`, `DEVELOPER`, `VIEWER`, `GUEST` | `ProjectRoleLevel` (`40/30/20/10`); `require_project_access(permission)` in `projects/dependencies.py` |

Note on role naming:
- The codebase currently uses **`MEMBER`** and **`GUEST`** (not `ORG_MEMBER` / `ORG_GUEST`) across PostgreSQL rows, SQLAlchemy defaults, Pydantic `Literal` schemas (`OrgRoleLiteral`, `OrgInviteRoleLiteral`), `DEFAULT_ORG_ROLE_PERMISSIONS`, frontend components, and existing Stage 2–7 test suites.
- PostgreSQL `organization_memberships`, `organization_invitations`, `project_memberships`, `project_invitations`, and `organizations` currently have **no database-level `CHECK` constraints** on `role` or `status`.

### 1.2 Current `DEFAULT_ORG_ROLE_PERMISSIONS` (`backend/app/core/permissions.py`)
- **`ORG_OWNER`**: All `OrgPermission` values: `MANAGE_ORG_SETTINGS`, `TRANSFER_OWNERSHIP`, `MANAGE_MEMBERS`, `MANAGE_TEAMS`, `CREATE_PROJECT`, `VIEW_AUDIT_LOGS`, `VIEW_DIRECTORY`, `VIEW_ORG_REPORTS`, `EXPORT_ORG_REPORTS`, `MANAGE_AUTOMATION`.
- **`ORG_ADMIN`**: All `OrgPermission` values **except** `TRANSFER_OWNERSHIP`. Currently includes `MANAGE_ORG_SETTINGS` (same scope as `ORG_OWNER`, including `require_mfa_oidc` and `allow_guest_invites`).
- **`MEMBER`**: `VIEW_DIRECTORY`, **`VIEW_ORG_REPORTS`**, **`EXPORT_ORG_REPORTS`**. Note: Stage 7A tests (`test_stage7a_reports_pg.py`, `test_stage7a_reports_unit.py`) explicitly rely on `MEMBER` holding `VIEW_ORG_REPORTS`.
- **`GUEST`**: Empty set (`frozenset()`) — scoped strictly to assigned projects; blocked from org directory, org reports, teams, audit logs, and org settings.
- **`SUPER_ADMIN` behavior in `get_permissions_summary` (`organizations/service.py`)**: Currently returns `ORG_OWNER`'s entire permission list as `my_permissions` when an active `SUPER_ADMIN` inspects org permissions without an org membership, blurring platform admin vs tenant `ORG_OWNER` boundaries.

---

## 2. Current Organization Creator & Owner Behavior

Inspecting `organizations/models.py`, `organizations/schemas.py`, `organizations/service.py`, `organizations/router.py`, and live PostgreSQL state:

1. **Creator vs Owner Schema Gap:**
   - `organizations` has `created_by_id` (FK to `users.id`) but **no `owner_user_id` column**.
   - Live PostgreSQL currently contains `1` active organization (`slug = eng`, `status = ACTIVE`, `active_owners = 1`, `total_members = 2`).
   - There is **no database partial unique index** enforcing at most one active `ORG_OWNER` per organization.
2. **Super Admin Auto-Assignment Bug:**
   - `OrganizationCreate` (`organizations/schemas.py`) defines `owner_user_id: Optional[uuid.UUID] = None`.
   - `OrganizationService.create_organization` (`organizations/service.py:77`) falls back to `owner_id = payload.owner_user_id or actor.id`.
   - When `owner_user_id` is omitted, the Platform `SUPER_ADMIN` automatically becomes the `ORG_OWNER` inside `organization_memberships`.
   - There is no option to specify an initial owner by email (`owner_email`) or issue an owner-setup invitation when the initial owner does not yet have an account.
3. **No Organization Deletion / Archive Protection:**
   - `organizations.deleted_at` column exists in PostgreSQL and is checked by `tf_list_my_memberships` and `tf_list_my_projects`, but there is no API endpoint, soft-delete audit workflow, confirmation guard, or Super Admin / Owner lifecycle control to deactivate/delete an organization safely.
4. **Ownership Transfer & Account Deactivation Risks:**
   - `OrganizationService.transfer_ownership` (`organizations/service.py:431-476`) does not acquire `SELECT ... FOR UPDATE` row locks, hardcodes demoting the previous owner to `"ORG_ADMIN"` (no selectable target role such as `MEMBER`), accepts no confirmation check, does not guard against selecting an inactive/guest/non-member user beyond active internal check, and omits structured `old_owner_user_id` details beyond simple target ID metadata.
   - `UserService.update_user_status` (`users/service.py:121-137`) can deactivate a user globally without checking whether they are the sole active `ORG_OWNER` of an active organization, which can strand an organization with zero active owners.

---

## 3. Current Invitation Flow

### 3.1 Organization Invitations (`organizations/models.py`, `service.py`, `router.py`)
- **Fields on `organization_invitations`:** `id`, `organization_id`, `email`, `role`, `team_id`, `token_hash` (unique 64-char SHA-256 hex), `invited_by_id`, `expires_at`, `accepted_at`, `revoked_at`, `created_at`.
- **Missing fields / constraints:**
  - No optional `project_id` or `project_role` to attach initial project assignment during org onboarding.
  - No optional personal `message` field.
  - No `resent_at` / `resend_count` tracking, and **no `POST /organizations/{org_id}/invitations/{invitation_id}/resend` endpoint** with token rotation.
  - **No partial unique index** preventing multiple simultaneous `PENDING` invitations to the same `(organization_id, lower(email))`.
- **Acceptance endpoints (`organizations/router.py`):**
  - Only `POST /invitations/organizations/{token}/accept` exists (requires authenticated `User`).
  - **Missing unauthenticated preview endpoint** (`GET /invitations/organizations/{token}/preview`) and **missing accept-and-register endpoint** (`POST /invitations/organizations/{token}/accept-register`), unlike `project_invitations` which already has both!
  - New employees without an existing TaskFlow account cannot accept an organization invitation directly from the link in `AcceptInvitationPage.tsx`.
  - Email delivery (`notifications/email_dispatch.py` & `integrations/email_templates.py`) routes org invites with `route_type = "org"`, sending users to `/invitations/accept?type=org&token=...` which fails to preview org details when unauthenticated.
  - In development/test environments, `create_invitation` returns `invitation_token` in the API response (`service.py:532-533`). In production it returns `None`.
  - `accept_invitation` (`service.py:633-634`) automatically flips `SUSPENDED` memberships back to `ACTIVE` (`if existing.status == "SUSPENDED": existing.status = "ACTIVE"`), allowing an old pending invite token to override an admin's suspension! Also lacks `FOR UPDATE` locking against concurrent acceptance races.

### 3.2 Project Invitations (`projects/models.py`, `service.py`, `router.py`)
- Has preview (`GET /invitations/projects/{token}/preview`), authenticated accept (`POST /invitations/projects/{token}/accept`), and new-account registration accept (`POST /invitations/projects/{token}/accept-register`).
- Also has the same `SUSPENDED` reactivation flaw (`projects/service.py:932-933`), lacks `FOR UPDATE` locking on `ProjectInvitation`, and lacks a resend flow.

---

## 4. Current Security Weaknesses & Gaps (Verified in Code)

1. **[HIGH] `ORG_ADMIN` Privilege Escalation & Lateral Admin Tampering (`organizations/service.py:327-388, 705-716`):**
   - `_assert_role_assignment_allowed` allows `ORG_ADMIN` to assign `"ORG_ADMIN"` (`if actor_role == "ORG_ADMIN" and target_role in ("MEMBER", "GUEST", "ORG_ADMIN"): return`).
   - Consequently, an `ORG_ADMIN` can invite new `ORG_ADMIN` users, add existing users as `ORG_ADMIN`, or promote any `MEMBER`/`GUEST` to `ORG_ADMIN`.
   - `update_member` only blocks `member.role == "ORG_OWNER"`. An `ORG_ADMIN` can demote, change role, or suspend **another `ORG_ADMIN`** (whereas `remove_member` explicitly blocks `ORG_ADMIN` from removing another `ORG_ADMIN`).
2. **[HIGH] Platform Super Admin Auto-Assigned as Tenant `ORG_OWNER` (`organizations/service.py:77`):**
   - Omitting `owner_user_id` silently attaches the `SUPER_ADMIN` as `ORG_OWNER`.
3. **[HIGH] Invitation Acceptance Can Bypass Suspension (`organizations/service.py:633-634`, `projects/service.py:932-933`):**
   - Accepting an existing invitation silently reactivates a `SUSPENDED` organization membership.
4. **[MEDIUM] Non-Atomic / Race-Prone Invitation & Ownership Mutations:**
   - Neither `accept_invitation` nor `transfer_ownership` locks the target rows with `FOR UPDATE`.
   - No DB constraint enforces single active `ORG_OWNER` per org or unique pending invitation per `(organization_id, lower(email))`.
5. **[MEDIUM] `ORG_ADMIN` Can Modify Owner-Level Security Policies (`core/permissions.py:92`, `organizations/router.py:92-111`):**
   - `ORG_ADMIN` can toggle `require_mfa_oidc` and `allow_guest_invites` alongside basic profile metadata (`name`, `description`).
6. **[MEDIUM] No Dedicated Auth Rate Limit / Protection on Unauthenticated Invite Preview/Accept-Register:**
   - `/invitations/organizations/{token}/accept` has no rate limit; future `preview` and `accept-register` endpoints must apply `enforce_rate_limit(...)` and validate strong passwords + matching `email` cleanly.
7. **[LOW/MEDIUM] `User.is_verified` Absent (`auth/models.py`):**
   - `users` table does not track `email_verified` / `is_verified`; accounts created via `/invitations/.../accept-register` prove email possession via the signed single-use token, which should be audited clearly.

---

## 5. Existing Reusable Components

### Backend
- `backend/app/core/permissions.py`: `OrgRoleLevel`, `ProjectRoleLevel`, `OrgPermission`, `ProjectPermission`, helper checks.
- `backend/app/modules/organizations/dependencies.py`: `OrganizationContext`, `require_org_access(...)`.
- `backend/app/database/session.py`: `set_tenant_context`, `superadmin_session_scope` (with `tf_sa_*` SECURITY DEFINER JWT validation).
- `backend/app/modules/notifications/audit.py`: `record_audit_event` with automatic redaction.
- `backend/app/modules/notifications/email_dispatch.py` & `backend/app/integrations/email_templates.py`: Celery-backed async SMTP dispatch & escaped HTML/text invitation templates (`build_invitation_accept_url`, `render_invitation_email`).
- `backend/app/modules/projects/service.py`: Reference pattern for `preview_invitation`, `accept_invitation_and_register`, and `tf_lookup_project_invite_by_token_hash`.

### Frontend (Including Recently Built UI Design System)
- **UI Primitives (`frontend/src/components/ui/`):** `dialog.tsx`, `drawer.tsx`, `tabs.tsx`, `table.tsx`, `select.tsx`, `badge.tsx`, `button.tsx`, `card.tsx`, `input.tsx`, `dropdown-menu.tsx`, `avatar.tsx`, `feedback.tsx` (`PageHeader`, `EmptyState`, `StatCard`, `Breadcrumbs`), `tooltip.tsx`.
- **Auth & Routing:** `AuthContext.tsx` (`hasOrgPermission`, `activeRole`, `isGuest`, `isSuperAdmin`, `refreshSessionData`), `ProtectedRoute.tsx`, `AppShell.tsx`.
- **Existing Pages to Upgrade:** `MembersPage.tsx`, `InvitationsPage.tsx`, `AcceptInvitationPage.tsx`, `OrganizationSettingsPage.tsx`, `RolesPermissionsPage.tsx`, `AdminUsersPage.tsx`, `OrganizationOverviewPage.tsx`.

---

## 6. Required Database Migrations & Non-Destructive Plan

Create **one additive, reversible Alembic migration**: `0015_stage8_org_rbac_invitations.py` (revises `0014_stage7d_automation`).

### Schema Changes (PostgreSQL + SQLAlchemy Models)
1. **`organizations`:**
   - Add nullable `owner_user_id UUID REFERENCES users(id) ON DELETE RESTRICT` (indexed).
   - Backfill `owner_user_id` cleanly using existing active `ORG_OWNER` membership (falling back to `ORG_OWNER` if any, or `created_by_id` only if no owner row exists — live DB currently has 1 org with 1 active `ORG_OWNER`).
   - Add `CHECK` constraint on `organizations.status IN ('ACTIVE', 'SUSPENDED')`.
2. **`organization_memberships`:**
   - Add `CHECK` constraint on `role IN ('ORG_OWNER', 'ORG_ADMIN', 'MEMBER', 'GUEST')` and `status IN ('ACTIVE', 'SUSPENDED')`.
   - Add partial unique index `uq_org_single_active_owner ON organization_memberships (organization_id) WHERE role = 'ORG_OWNER'` (prevents concurrent double-owner creation at DB level).
3. **`organization_invitations`:**
   - Add optional `project_id UUID REFERENCES projects(id) ON DELETE SET NULL`, `project_role VARCHAR(20) NULL`, `message TEXT NULL`, `resent_at TIMESTAMPTZ NULL`, `resend_count INTEGER NOT NULL DEFAULT 0`.
   - Add `CHECK` constraints on `role IN ('ORG_ADMIN', 'MEMBER', 'GUEST')` and `(project_role IS NULL OR project_role IN ('PROJECT_ADMIN', 'DEVELOPER', 'VIEWER', 'GUEST'))`.
   - Add partial unique index `uq_org_pending_invite_email ON organization_invitations (organization_id, lower(email)) WHERE accepted_at IS NULL AND revoked_at IS NULL`.
4. **PostgreSQL SECURITY DEFINER Functions:**
   - Extend `public.tf_lookup_org_invite_by_token_hash(VARCHAR)` (or add companion metadata) to safely return `inviter_name`, `team_name`, `project_id`, `project_name`, `project_role`, `org_slug` (no PII leaks beyond invited email preview needed for the token holder, preserving `OWNER TO taskflow_rls_fn` and `EXECUTE` grant only to `taskflow_app`).
   - Update `public.tf_sa_list_all_organizations(TEXT)` to include `owner_user_id` if helpful for Super Admin views while preserving strict JWT + `is_superadmin` verification.
5. **Rollback (`downgrade()`):**
   - Restore prior `tf_*` function signatures, drop partial unique indexes, drop `CHECK` constraints, drop added invitation columns, and drop `owner_user_id` column cleanly without touching existing organization, membership, team, or project data.

---

## 7. Proposed API Changes & Centralized Permission Matrix

### 7.1 Target Organization Role Permission Matrix

| Capability / Action | `SUPER_ADMIN` (Platform) | `ORG_OWNER` | `ORG_ADMIN` | `MEMBER` (internal) | `GUEST` (external) |
|---|---|---|---|---|---|
| Create Organization / Suspend Org / Global User Status | **YES** | No | No | No | No |
| Delete / Soft-Delete Organization | **YES** (platform) | **YES** (owned org, typed confirmation) | No | No | No |
| Transfer Ownership (`TRANSFER_OWNERSHIP`) | Optional support / recovery | **YES** | No | No | No |
| Security Settings (`require_mfa_oidc`, `allow_guest_invites`) | No (use org governance) | **YES** (`MANAGE_ORG_SECURITY_SETTINGS`) | **No** (view only) | No | No |
| General Org Settings (`name`, `description`) | No | **YES** (`MANAGE_ORG_SETTINGS`) | **YES** | No | No |
| Invite / Add / Promote / Suspend / Remove `ORG_ADMIN` | No (or explicit org-create owner only) | **YES** | **No** | No | No |
| Invite / Add / Manage `MEMBER` & `GUEST` (when allowed) | No | **YES** | **YES** | No | No |
| Create / Manage Teams & Projects | No | **YES** | **YES** | Project-scoped only | No |
| View Member Directory (`VIEW_DIRECTORY`) | No (global admin only) | **YES** | **YES** | **YES** | **No** |
| View Audit Logs (`VIEW_AUDIT_LOGS`) | Global audit access | **YES** | **YES** | **No** | **No** |
| Org Analytics Reports (`VIEW_ORG_REPORTS` / `EXPORT_ORG_REPORTS`) | No | **YES** | **YES** | See Section 9 risk note | **No** |
| Manage Automation Rules (`MANAGE_AUTOMATION`) | No | **YES** | **YES** | Project-scoped only | **No** |

*(Project-level permissions remain governed by `ProjectPermission`: `PROJECT_ADMIN`, `DEVELOPER`, `VIEWER`, `GUEST`, with `GUEST` org members capped at project `GUEST` role.)*

### 7.2 Backend API Endpoints to Add / Harden
- **`POST /api/v1/organizations`**: Require explicit initial owner (`owner_user_id` or `owner_email`) when creating an org unless an explicit self-assign flag or existing owner ID is supplied — never implicitly make `SUPER_ADMIN` the `ORG_OWNER` silently. Support creating an org with `owner_email`: if user exists, assign `ORG_OWNER` immediately; if not, create pending owner/org record or clear `400/404` guidance (prefer explicit `owner_user_id` OR `owner_email` lookup + optional invite-pending owner flow if approved).
- **`DELETE /api/v1/organizations/{org_id}`**: Soft-delete organization (allowed for `ORG_OWNER` with org slug confirmation or `SUPER_ADMIN`).
- **`PATCH /api/v1/organizations/{org_id}/settings`**: Split general settings (`name`, `description`, `default_member_role`) under `MANAGE_ORG_SETTINGS` from security policies (`allow_guest_invites`, `require_mfa_oidc`) under `MANAGE_ORG_SECURITY_SETTINGS` (`ORG_OWNER` only).
- **`PATCH /api/v1/organizations/{org_id}/members/{membership_id}` & `DELETE .../members/{membership_id}`**: Strictly forbid `ORG_ADMIN` from modifying, promoting to, suspending, or removing `ORG_OWNER` or another `ORG_ADMIN`.
- **`POST /api/v1/organizations/{org_id}/transfer-ownership`**: Require active non-guest target member, `FOR UPDATE` locks, selectable `previous_owner_role` (`"ORG_ADMIN"` default or `"MEMBER"`), confirmation field (`confirm_slug` or password when applicable), sync `organizations.owner_user_id`, emit detailed audit event (`old_owner_user_id`, `new_owner_user_id`, `previous_owner_role`).
- **`GET /api/v1/organizations/{org_id}/invitations`**: Support status filter (`PENDING`, `ACCEPTED`, `REVOKED`, `EXPIRED`), search query, inviter display name, team/project metadata.
- **`POST /api/v1/organizations/{org_id}/invitations`**: Support optional `project_id`, `project_role`, `message`; enforce `ORG_ADMIN` cannot invite `ORG_ADMIN`; reject duplicate active member or duplicate `PENDING` invite (`409 Conflict`).
- **`POST /api/v1/organizations/{org_id}/invitations/{invitation_id}/resend`**: Revoke old token / rotate `token_hash`, extend `expires_at`, increment `resend_count`, dispatch fresh email, audit `ORG_INVITATION_RESENT`.
- **`GET /api/v1/invitations/organizations/{token}/preview`**: Public rate-limited metadata preview (`organization_id`, `organization_name`, `organization_slug`, `invited_email`, `role`, `team_name`, `project_name`, `project_role`, `inviter_name`, `account_exists`, `expired`, `already_accepted`, `revoked`).
- **`POST /api/v1/invitations/organizations/{token}/accept`**: Authenticated accept with strict email match (`403` mismatch), `FOR UPDATE` lock, **reject `SUSPENDED` memberships with `403` (`membership_suspended`)**, attach team/project if configured.
- **`POST /api/v1/invitations/organizations/{token}/accept-register`**: Rate-limited new-user registration + atomic org/team/project membership acceptance + cookie/JWT session issuance + audit log.
- **`PATCH /api/v1/users/{user_id}/status`**: Block deactivating a user who is the sole active `ORG_OWNER` of any non-deleted `ACTIVE` organization until ownership is transferred (`409 Conflict`).

---

## 8. Frontend Architecture & UX Plan

1. **Super Admin Global Admin & Org Creation UX (`AdminUsersPage.tsx` / `OrganizationOverviewPage.tsx`):**
   - Replace plain inline Super Admin form with a clean **Create Organization** modal/panel requiring explicit Initial Owner selection (user search/email) instead of silently making Super Admin the owner; clearly show `Owner` vs `Super Admin (Platform)` distinction and allow org soft-delete/suspend confirmation.
2. **Organization Settings (`OrganizationSettingsPage.tsx`):**
   - Reorganize into clean enterprise tabs (`General`, `Security Policies`, `Ownership Transfer`, `Danger Zone`):
     - `ORG_ADMIN` sees General editable and Security Policies read-only/locked (`Owner Only`).
     - `ORG_OWNER` accesses Ownership Transfer with selectable target role (`ORG_ADMIN` or `MEMBER`) + confirmation modal (`ConfirmDialog`) and Danger Zone (Delete Organization requiring slug typing).
3. **Members Management (`MembersPage.tsx`):**
   - Display enterprise role badges (`Organization Owner`, `Organization Admin`, `Member`, `Guest`), status badges (`Active`, `Suspended`), invite/join date, and scoped actions:
     - `ORG_ADMIN` sees no edit/suspend/remove actions on `ORG_OWNER` or `ORG_ADMIN` rows (with tooltip explaining Owner-only control), and cannot select `ORG_ADMIN` in role dropdowns.
     - Add confirmation modal before suspending/removing members, plus an **"Invite Member"** primary CTA opening the unified invite modal.
4. **Unified Invite Modal + Invitations Management (`InvitationsPage.tsx`):**
   - Modal with Role explanation cards (`Organization Admin` — Owner only, `Member`, `Guest`), optional Team selector, optional Initial Project + Project Role selector, expiry selector, and optional custom welcome message.
   - Status filter tabs (`Pending`, `Accepted`, `Expired`, `Revoked`), search bar, **Resend** button (with token rotation feedback), **Revoke** confirmation, and dev/test copyable invite link.
5. **Roles & Permissions Matrix (`RolesPermissionsPage.tsx`):**
   - Structured comparison matrix table across Organization Roles (`ORG_OWNER`, `ORG_ADMIN`, `MEMBER`, `GUEST`) and Project Roles, plus clear Super Admin vs Organization Owner governance note.
6. **Accept Invitation UX (`AcceptInvitationPage.tsx`):**
   - Symmetric enterprise flow for both `type=org` and `type=project`:
     - Fetches `/preview` to show org/project details, role badge, inviter, and status (`expired` / `revoked` / `already accepted`).
     - If `account_exists === false` and logged out: inline **Create Account & Accept Invitation** form (locked invited email, full name, strong password).
     - If `account_exists === true` and logged out: prompt to sign in with `from` redirect preserving token.
     - If logged in as a *different* email than `invited_email`: explicit warning banner explaining mismatch and offering Sign Out & Switch Account instead of confusing `403` failure.

---

## 9. Backward-Compatibility Risks & Mitigations

| Risk Area | Exact Impact Found in Existing Codebase | Mitigation Strategy |
|---|---|---|
| **1. Role Codes (`MEMBER` / `GUEST` vs `ORG_MEMBER` / `ORG_GUEST`)** | ~100+ references across DB rows, `permissions.py`, routers/services, `stage2.ts`, and 18+ backend + 7 frontend test files use `"MEMBER"` and `"GUEST"`. | Keep canonical persisted role codes as `"ORG_OWNER"`, `"ORG_ADMIN"`, `"MEMBER"`, `"GUEST"` to preserve 100% Stage 1–7 compatibility; optionally accept `"ORG_MEMBER"` / `"ORG_GUEST"` as input aliases normalized to `"MEMBER"` / `"GUEST"` in Pydantic validators, and render human labels (`Member`, `Guest`) in UI. |
| **2. Super Admin Org Creation Omitting `owner_user_id`** | 3 existing integration test calls omit `owner_user_id`: `test_stage2_postgres_rls.py:473`, `test_stage3_security_and_rls.py:271,278`. (All other ~32 test calls already pass `owner_user_id` explicitly, and `:39` intentionally passes `sa.id`). | Require explicit `owner_user_id` or `owner_email` in `POST /api/v1/organizations` (returning `422` if both are omitted) and update those 3 test calls to pass explicit `owner_user_id` while adding new negative tests proving omitted owner is rejected and Super Admin is never auto-assigned. |
| **3. `MEMBER` Org Report Access (`VIEW_ORG_REPORTS` / `EXPORT_ORG_REPORTS`)** | `test_stage7a_reports_unit.py:22` asserts `org_role_has_permission("MEMBER", OrgPermission.VIEW_ORG_REPORTS) is True`, and `test_stage7a_reports_pg.py:247-285` tests `MEMBER` receiving `200` on `/organizations/{org_id}/reports/dashboard`. | Preserve `VIEW_ORG_REPORTS` (scoped by project/visibility RLS, which Stage 7A already enforces!) unless `restrict_org_reports_to_admins` setting is enabled in `OrganizationSettings` — or document explicitly before restricting `MEMBER` reports and updating Stage 7A tests. Defaulting org setting `allow_member_org_reports=True` (configurable by Owner/Admin) satisfies both Stage 7A and enterprise governance! |
| **4. `ORG_ADMIN` Modifying Settings / Inviting `ORG_ADMIN` in Stage 2–7 Tests** | Checked all `test_stage2_*.py` through `test_stage7d_*.py`: existing tests have `ORG_OWNER` add `ORG_ADMIN` (`test_stage2_orgs_rbac_teams.py:111-116`) and `ORG_ADMIN` add `MEMBER` (`:120-124`). Wait: verify whether any existing test has `ORG_ADMIN` modify `require_mfa_oidc` or `allow_guest_invites` before implementation. | Restrict `ORG_ADMIN` from adding/promoting/modifying/suspending `ORG_ADMIN` and from changing `require_mfa_oidc` / `allow_guest_invites`, and verify full pytest suite immediately after Phase 2. |

---

## 10. Authorization Gate

No application code, migrations, or database records were modified in Phase 0.
**Ready for explicit authorization to proceed with:**
- **Phase 1:** Additive Alembic migration `0015_stage8_org_rbac_invitations` (after backup confirmation).
- **Phase 2:** Backend RBAC, ownership, invitation lifecycle, email template & permission matrix hardening.
- **Phase 3–4:** Frontend enterprise admin, invitation, member, settings, and acceptance UX implementation.
- **Phase 5:** Complete backend + frontend + PostgreSQL RLS + Docker verification.
