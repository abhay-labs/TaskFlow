# TaskFlow — Stage 3 Issue History & Activity Timeline Design

## 1. Append-Only Persistence & Database Privileges
`issue_history` tracks every security- and workflow-relevant issue lifecycle event inside the **same database transaction** as the mutating operation:
- `ISSUE_CREATED`, `ISSUE_UPDATED`, `STATUS_CHANGED`, `PRIORITY_CHANGED`, `ASSIGNEE_CHANGED`, `REPORTER_CHANGED`, `PARENT_CHANGED`, `DUE_DATE_CHANGED`, `ESTIMATE_CHANGED`, `LABELS_CHANGED`, `COMPONENTS_CHANGED`, `CUSTOM_FIELD_CHANGED`, `ISSUE_ARCHIVED`, `ISSUE_RESTORED`, `LINK_ADDED`, `LINK_REMOVED`, `COMMENT_CREATED`, `COMMENT_EDITED`, `COMMENT_DELETED`.

At the PostgreSQL privilege layer (`0005_stage3_projects_issues`), `issue_history` follows the same immutable pattern as `audit_events`:
- `FORCE ROW LEVEL SECURITY` scoped by `app.current_org_id`.
- `GRANT SELECT, INSERT ON public.issue_history TO taskflow_app;`
- `REVOKE UPDATE, DELETE ON public.issue_history FROM PUBLIC, taskflow_app, taskflow_superadmin;`

## 2. Actor Binding & Guest Isolation
- `actor_id` is set strictly from `org_ctx.user.id` (verified JWT caller), never client-supplied request fields.
- Events tied to `INTERNAL` comments store `visibility = 'INTERNAL'` and contain **no internal message content** in `old_value`/`new_value`.
- `GET /api/v1/organizations/{org_id}/issues/{issue_id}/history` restricts queries with `IssueHistory.visibility == 'EXTERNAL'` whenever the caller lacks `project:view_internal_comments` (e.g., `GUEST` users).
