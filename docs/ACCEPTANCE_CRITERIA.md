# TaskFlow — Acceptance Criteria

All acceptance criteria are written in testable **Given / When / Then** format for automated verification.

### AC-01: Authentication, Session & Tenant Isolation
- **AC-01.1:** *Given* a registered user logs in, *When* they call `POST /auth/refresh` with an already-rotated refresh token, *Then* the API returns `401` and revokes the entire token family.
- **AC-01.2:** *Given* User A belongs only to Org 1, *When* User A requests a project, team, issue, or audit log in Org 2, *Then* the API returns `403 Forbidden` (or `404` without leaking existence).
- **AC-01.3:** *Given* a user revokes an active session from Session Management, *When* a request uses that session's access or refresh token, *Then* it is rejected with `401 Unauthorized`.

### AC-02: Projects, Issues & Custom Fields
- **AC-02.1:** *Given* concurrent requests create issues in project `CORE`, *When* both transactions commit, *Then* sequential gap-free keys (`CORE-1`, `CORE-2`) are issued with zero duplicates.
- **AC-02.2:** *Given* a `SUBTASK` creation request with a `parent_id` pointing to an `EPIC` or a different project, *When* submitted, *Then* the API rejects it with `422 Unprocessable Entity`.
- **AC-02.3:** *Given* a required custom field is configured for `BUG` issues, *When* a user creates a `BUG` without that field, *Then* validation fails with `422`.

### AC-03: Workflows, Boards & Concurrency
- **AC-03.1:** *Given* a workflow restricts `In Review -> Done` to `PROJECT_LEAD`+, *When* a `DEVELOPER` attempts that move, *Then* the API returns `403 Forbidden` and leaves the issue status unchanged.
- **AC-03.2:** *Given* an invalid transition `To Do -> Done` (not defined in workflow), *When* requested via drag-and-drop or `PATCH`, *Then* the API returns `422` (`invalid_transition`).
- **AC-03.3:** *Given* two users load `CORE-5` at `version=3`, *When* User 1 moves it (`version=4`) and User 2 submits a move with `version=3`, *Then* User 2 receives `409 Conflict` and no silent overwrite occurs.

### AC-04: Scrum Sprints & Reporting
- **AC-04.1:** *Given* `Sprint 1` is `ACTIVE`, *When* a Lead attempts to start `Sprint 2` (with parallel sprints disabled), *Then* the API returns `409 Conflict`.
- **AC-04.2:** *Given* `Sprint 1` has 2 `DONE` stories (8 pts) and 1 `IN_PROGRESS` bug (3 pts), *When* `Sprint 1` is completed with rollover to `Sprint 2`, *Then* only the 3-pt bug moves to `Sprint 2` and Velocity records `11 committed / 8 completed` for `Sprint 1`.
- **AC-04.3:** *Given* Burndown and Velocity endpoints are queried, *When* no sprints or issues exist, *Then* reports return empty/zero series (never synthetic placeholder values).

### AC-05: Collaboration, Attachments & WebSockets
- **AC-05.1:** *Given* an attachment is uploaded to an issue in Org 1, *When* an unauthorized user in Org 1 (non-project-member) or Org 2 requests its download URL, *Then* the API returns `403 Forbidden`.
- **AC-05.2:** *Given* a user disables email/in-app notifications for `ISSUE_UPDATED` in preferences, *When* an issue updates, *Then* that notification channel is skipped.
- **AC-05.3:** *Given* a user is removed from a project, *When* they attempt to connect to `/ws/projects/{project_id}`, *Then* the WebSocket closes with `1008 Policy Violation`.

### AC-06: Automation Engine
- **AC-06.1:** *Given* an active rule on `ISSUE_CREATED` with condition `issue_type == BUG`, *When* a `BUG` is created, *Then* the Celery worker executes the configured action and logs an `AutomationExecution` row with status `SUCCESS`.
- **AC-06.2:** *Given* two rules form a cycle (`Rule A -> updates issue -> triggers Rule B -> updates issue`), *When* recursion depth reaches `MAX_AUTOMATION_DEPTH`, *Then* execution halts safely and logs a `SKIPPED` / depth-guard record.
