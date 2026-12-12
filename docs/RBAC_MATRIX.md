# TaskFlow — RBAC Permission Matrix (Including External Guests)

TaskFlow enforces **two-tier authorization** in backend FastAPI dependencies (`app/core/permissions.py`), evaluated on every HTTP and WebSocket request.

## 1. Organization-Level Roles
| Capability | `ORG_OWNER` | `ORG_ADMIN` | `MEMBER` (Internal) | `GUEST` (External Client) |
| :--- | :---: | :---: | :---: | :---: |
| View active organization metadata | Yes | Yes | Yes | Project-scoped only |
| View full employee directory & teams | Yes | Yes | Yes | **No** (Co-project members only) |
| Invite / remove organization members | Yes | Yes | No | No |
| Invite / restrict `GUEST` external clients | Yes | Yes | No | No |
| Manage Teams & Departments | Yes | Yes | No | No |
| Create Projects (ADR-008 extensible) | Yes | Yes | Configurable (No by default) | **Never** |
| View Organization Audit Logs | Yes | Yes | No | No |
| Manage Global Custom Fields & Workflows | Yes | Yes | No | No |
| Create Organizations | **Super Admin Only** (ADR-003) | No | No | No |

*Note:* **Global Super Admin** (`users.is_superadmin = true`, bootstrapped securely via `TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL`) is a platform-wide role separate from `ORG_OWNER`, `ORG_ADMIN`, and `PROJECT_ADMIN`; it does not grant silent organization ownership or bypass PostgreSQL tenant RLS on user tables.

## 2. Project-Level Roles
| Capability | `PROJECT_ADMIN` | `PROJECT_LEAD` | `DEVELOPER` | `VIEWER` | `GUEST` (Max Effective Role) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| View explicitly assigned project & issues | Yes | Yes | Yes | Yes | Yes (Assigned project only) |
| Create / edit issues & subtasks | Yes | Yes | Yes | No | Configurable (`CLIENT_COLLABORATOR` vs Read-only) |
| Move issues (subject to transition rules) | Yes | Yes | Yes | No | Only allowed transitions |
| Post comments & upload private attachments | Yes | Yes | Yes | No | Yes (within assigned project) |
| Download private attachments | Yes | Yes | Yes | Yes | Yes (within assigned project) |
| View internal-only comments (if enabled) | Yes | Yes | Yes | Yes | **No** (Public/Client-visible only) |
| Create, start & complete Sprints | Yes | Yes | No | No | **No** |
| Configure Board columns, WIP, Swimlanes | Yes | Yes | No | No | **No** |
| Manage Workflows, Transition Permissions | Yes | No | No | No | **No** |
| Manage Project Members & Automation Rules | Yes | Limited (Stage 3: non-`PROJECT_ADMIN` members) | No | No | **No** |
| Manage Labels, Components & Custom Fields (Stage 3) | Yes | Yes | No | No | **No** |
| Assign & Transition Basic Issues (Stage 3) | Yes | Yes | Yes | No | **No** |
| Archive Issues (Stage 3) | Yes | Limited (non-`EPIC` w/o active children) | No | No | **No** |

## 3. External Guest Hard Guardrails (Implemented & Tested in Stage 2)
1. **Explicit Project Allowlist:** A `GUEST` user cannot see or access any project in the organization unless explicitly added to `project_memberships` (`GET /organizations/{org_id}/projects`, `GET /organizations/{org_id}/projects/{project_id}`, `GET /users/me/projects`).
2. **Privilege Cap & Escalation Prevention:** A `GUEST` user can only hold project role `GUEST` (`guest_role_cap`), cannot own an organization (`guest_cannot_own_org`), cannot join internal teams (`guest_team_forbidden`), and `GUEST` organization role holds zero org-directory/settings/audit permissions.
3. **Internal Comment & Private Attachment Boundaries:** Backend rejects `GUEST` access to `ProjectPermission.VIEW_INTERNAL_COMMENTS` (`403 guest_internal_comments_denied`) while permitting `ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS` strictly on explicitly assigned projects (`403` on unrelated projects).
4. **WebSocket Room Authorization (Stage 4):** `WSS /api/v1/ws/subscribe` rejects `GUEST` subscriptions to `directory`, `audit`, unassigned `project:<uuid>`, `INTERNAL_ONLY` boards, and non-member `PRIVATE` boards (`4403`), and filters all `visibility == "INTERNAL"` frames server-side from `GUEST` sockets.
5. **No Cross-Project Search Leakage:** Global search, board views, and backlog views enforce project and board membership server-side (`VIEWER` blocked from issue movement and sprint actions).
