# TaskFlow — Core User Flows

## Flow 1: User Onboarding & Organization Invitation
1. Org Admin creates an invitation (`POST /organizations/{org_id}/invitations`) specifying email + org role (+ optional initial team).
2. Celery/notification service generates a 7-day signed/random token link (`/invitations/{token}`).
3. New user registers (`POST /auth/register`) or logs in (`POST /auth/login`) and accepts the invitation (`POST /invitations/{token}/accept`).
4. Backend verifies email match & expiry, creates `Membership`, writes an `AuditLog` entry, and issues updated workspace context.

## Flow 2: Project Provisioning from Template
1. Authorized user opens **Create Project** and selects Template (`SCRUM`, `KANBAN`, `BUSINESS_OPS`), Name, and unique Key (`CORE`).
2. Backend executes a single DB transaction: creates `Project`, `ProjectCounter`, initial `ProjectMember` (`PROJECT_ADMIN`), `Workflow` + `WorkflowStatus`es + `WorkflowTransition`s, and default `Board` + `BoardColumn`s.
3. User lands directly on the configured Board/Backlog.

## Flow 3: Issue Creation, Hierarchy & Dependencies
1. User presses `C` (or clicks **Create Issue**), selects Type (`EPIC`/`STORY`/`TASK`/`BUG`/`SUBTASK`), Title, Priority, Assignee, Story Points, Epic/Parent, Custom Fields, and submits.
2. Backend locks `ProjectCounter`, increments `last_number` (`CORE-101`), computes fractional `rank`, persists `Issue` + `CustomFieldValue`s + `ActivityLog`, dispatches Celery notification & automation events, and broadcasts `issue.created` over WebSocket.

## Flow 4: Board Drag-and-Drop & Workflow Transition Validation
1. User drags card `CORE-101` from `To Do` column to `In Progress` column on Board.
2. Frontend applies optimistic card move and calls `PATCH /issues/{id}/move` with `status_id`, `prev_issue_id`, `next_issue_id`, and `version`.
3. Backend verifies:
   - User has `MOVE_ISSUE` permission.
   - `WorkflowTransition` (`To Do -> In Progress`) exists and user's role satisfies transition permission rules.
   - `version` matches DB (`409 Conflict` if stale).
4. Backend updates `status_id`, `rank`, `resolved_at`, increments `version`, writes `ActivityLog`, triggers Automation rules, and pushes `issue.moved` to `/ws/projects/{project_id}`.
5. On `403` / `422` / `409`, frontend rolls back the optimistic move, displays the exact error reason, and resyncs board state.

## Flow 5: Scrum Sprint Planning, Execution & Rollover
1. Lead creates `Sprint 12` in Backlog, drags prioritized stories from Product Backlog into `Sprint 12`, sets Sprint Goal & dates, and clicks **Start Sprint**.
2. Team works issues on the Scrum Board; Burndown updates dynamically from `resolved_at` history.
3. At sprint end, Lead clicks **Complete Sprint** and chooses rollover target (`Backlog` or `Sprint 13`) for incomplete issues.
4. Backend atomically moves incomplete issues, closes `Sprint 12`, locks historical Velocity/Sprint Report metrics, and logs audit events.

## Flow 6: Threaded Comment, `@Mention` & Real-Time Notification
1. Developer posts a reply in an issue comment thread mentioning `@qa@company.com`.
2. Backend persists `Comment`, logs `COMMENT_ADDED`, and enqueues a Celery job.
3. Celery respects recipient's `NotificationPreference`, creates `Notification` rows, and publishes `notification.created` to Redis Pub/Sub → WebSocket `/ws/notifications`.

## Flow 7: Event-Driven Automation Execution
1. Admin creates rule: *Trigger:* `ISSUE_TRANSITIONED` to `In Review` → *Condition:* `priority == URGENT` → *Action:* `ASSIGN_USER` (QA Lead) + `ADD_COMMENT`.
2. When an urgent bug moves to `In Review`, Celery evaluates matching active rules, executes actions within depth limit, and writes `AutomationExecution` (`SUCCESS` or `FAILED` with diagnostics).
