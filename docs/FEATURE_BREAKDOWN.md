# TaskFlow — Feature Breakdown

Each module below lists functional scope, business rules, permissions, and edge cases.

---

## 1. Auth, Users & Sessions (`auth`, `users`)
- **Functional Scope:** Register, Login, Logout, Refresh Token rotation, Forgot/Reset Password, Profile Edit, Active Session list & Remote Revoke.
- **Business Rules:**
  - Passwords hashed with Argon2id; minimum 8 chars (configurable complexity).
  - Refresh tokens stored hashed in PostgreSQL (`user_sessions` / `refresh_tokens`) with token-family reuse detection.
  - Access JWT includes `sub`, `jti`, `exp`; logout/session-revoke writes `jti` to Redis blocklist.
- **Permissions:** Public for register/login/reset; authenticated user for `/users/me` and own sessions.
- **Edge Cases:** Replayed rotated refresh token revokes entire session family; deactivated user is rejected immediately on next access/refresh.

## 2. Organizations, Teams & Audit (`organizations`, `teams`)
- **Functional Scope:** Organization CRUD, Organization Membership & Roles (`ORG_OWNER`, `ORG_ADMIN`, `MEMBER`, `GUEST`), Email Invitations, Teams/Departments (`Team` + `TeamMember`), Organization Audit Log.
- **Business Rules:**
  - Every organization retains at least one `ORG_OWNER`.
  - Invitations expire in 7 days and require email match on acceptance.
  - Teams belong to a single organization and can be assigned to projects or referenced in reports/permissions.
- **Permissions:** `ORG_ADMIN`+ manages members, teams, invitations, and views org audit logs.
- **Edge Cases:** Cross-organization queries strictly return `403` / `404`; inviting an already-active member returns `409 Conflict`.

## 3. Projects & Templates (`projects`)
- **Functional Scope:** Project CRUD, Archive/Restore, Templates (`SCRUM`, `KANBAN`, `BUSINESS_OPS`), Project Members & Roles (`PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`, `VIEWER`), Components, Labels, Project Settings.
- **Business Rules:**
  - Project `key` (`^[A-Z][A-Z0-9]{1,9}$`) is immutable after creation and unique per organization.
  - Creating a project provisions a `ProjectCounter`, default `Workflow` + statuses + transitions, and default `Board` + columns from the chosen template.
  - Archived projects reject write mutations (`409 Conflict`) except unarchiving by `PROJECT_ADMIN`.
- **Edge Cases:** Non-project workspace `MEMBER` cannot access private/non-joined projects unless explicitly added via `ProjectMember` (or granted access via `ORG_ADMIN` override, subject to RBAC Matrix approval).

## 4. Issues, Hierarchy, Custom Fields & Dependencies (`issues`)
- **Functional Scope:** `EPIC`, `STORY`, `TASK`, `BUG`, `SUBTASK`; atomic `KEY-N` keys; Priority, Status, Assignee, Reporter, Due Date, Story Points, Labels, Components, Parent/Epic links, Issue Dependencies (`BLOCKS`, `IS_BLOCKED_BY`, `RELATES_TO`, `DUPLICATES`), Custom Fields (`TEXT`, `NUMBER`, `DATE`, `SELECT`, `MULTI_SELECT`), Activity History.
- **Business Rules:**
  - `SUBTASK` requires `parent_id` pointing to a Level-0 issue (`STORY`/`TASK`/`BUG`) in the same project.
  - `EPIC` cannot have `epic_id` or `parent_id`; Level-0 issues may link to an `EPIC` via `epic_id`.
  - Moving an issue to a `DONE` category status populates `resolved_at`; reopening clears `resolved_at`.
  - Optimistic concurrency (`version` field) rejects stale updates with `409 Conflict`.
- **Edge Cases:** Circular parent/dependency links (`A blocks A`, or cycle in parent chain) rejected with `422`.

## 5. Workflows & Boards (`workflows`, `boards`)
- **Functional Scope:** Project Workflows, `WorkflowStatus` (`TODO`/`IN_PROGRESS`/`DONE`), directional `WorkflowTransition` with allowed roles (`transition_permissions`), Kanban & Scrum Boards, `BoardColumn` mapping, WIP limits, Swimlanes (`NONE`, `ASSIGNEE`, `EPIC`, `PRIORITY`), Quick Filters, Drag-and-Drop (`PATCH /issues/{id}/move`).
- **Business Rules:**
  - Status transitions are validated against `WorkflowTransition` (unless workflow allows unrestricted transitions).
  - Transition permission check verifies actor's `ProjectRole` is permitted for that transition.
  - Moving a card updates `status_id`, `rank` (fractional index), `version`, writes `ActivityLog`, evaluates Automation rules, and broadcasts via WebSocket.
- **Edge Cases:** Dropping a card into a column mapped to multiple statuses prompts/uses default status; stale drag (`version` mismatch) returns `409` and triggers frontend resync.

## 6. Scrum & Sprints (`sprints`)
- **Functional Scope:** Product Backlog, Sprint CRUD, Sprint Planning & Goals, Issue Allocation, Start/Complete Sprint, Incomplete Issue Rollover (`BACKLOG` or `NEXT_SPRINT`), Sprint History, Burndown & Velocity metrics.
- **Business Rules:**
  - Only `PLANNED` sprints can start; only `ACTIVE` sprints can complete.
  - Completed sprints become immutable historical records (`CLOSED`).
- **Edge Cases:** Attempting to delete an `ACTIVE` sprint returns `409`; assigning an issue from Project A into Project B's sprint is rejected (`422`).

## 7. Collaboration & Real-Time (`comments`, `notifications`, `websocket`, `workers`)
- **Functional Scope:** Threaded Comments (`parent_comment_id`), `@mentions`, Private Attachments, Notification Center, Notification Preferences (per-event in-app/email toggles), Activity Timeline, Celery async fan-out, WebSockets.
- **Business Rules:**
  - Attachments validated via extension + MIME + magic-byte inspection and served only via authenticated authorization checks.
  - Celery worker processes `@mention` parsing, notification persistence, and automation rule execution asynchronously without blocking HTTP latency.
- **Edge Cases:** Deleted/inaccessible issues reject WebSocket room subscription (`1008 Policy Violation`); users never receive notifications for projects they lost access to.

## 8. Analytics, Admin & Automation (`reports`, `automation`)
- **Functional Scope:** Burndown, Velocity, Sprint Summary, Issue Statistics, Project Progress, Workload Reports; Org Admin consoles (Users, Teams, Permissions, Workflows, Custom Fields, Saved Filters); Event-driven Automation Rules (`Trigger → Condition → Action`) with execution logs & retry/failure states.
- **Business Rules:**
  - Automation rules execute via Celery with bounded recursion depth (`max_depth=3`) and record every run in `automation_executions` (`SUCCESS`, `SKIPPED`, `FAILED`, error message).
