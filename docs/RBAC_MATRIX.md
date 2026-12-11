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
| Manage Project Members & Automation Rules | Yes | No | No | No | **No** |

## 3. External Guest Hard Guardrails
1. **Explicit Project Allowlist:** A `GUEST` user cannot see any project in the organization unless explicitly added to `project_members`.
2. **Privilege Cap:** A `GUEST` user can never hold `ORG_ADMIN`, `ORG_OWNER`, `PROJECT_ADMIN`, or `PROJECT_LEAD`.
3. **No Cross-Project Search Leakage:** Global search (`Ctrl+K`) and `@mention` autocomplete for a `GUEST` are strictly filtered to members of their assigned project(s).
