# TaskFlow — Stage 3 API Documentation

All endpoints are versioned under `/api/v1` and documented interactively in FastAPI Swagger (`/docs`).
Every `/organizations/{org_id}/...` route executes `require_org_access()` first, binding transaction-scoped `SET LOCAL app.current_org_id` before any database read or write.

## 1. Projects, Statistics, Labels & Components
- `POST /api/v1/organizations/{org_id}/projects` — Requires `org:create_project` (`ORG_OWNER`, `ORG_ADMIN`). Accepts `key`, `name`, `description`, `lead_id`, `category`, `visibility`, `start_date`, `target_date`.
- `GET /api/v1/organizations/{org_id}/projects?status=ACTIVE|ARCHIVED|ALL&q=...` — Lists org projects accessible to caller.
- `GET /api/v1/organizations/{org_id}/projects/{project_id}` — Requires `project:view`.
- `PATCH /api/v1/organizations/{org_id}/projects/{project_id}` — Requires `project:edit_settings`; changing `key` additionally requires `project:administer` and `next_issue_number == 0` (`409 project_key_locked` once issues exist).
- `POST /api/v1/organizations/{org_id}/projects/{project_id}/archive` — Requires `project:archive`.
- `POST /api/v1/organizations/{org_id}/projects/{project_id}/restore` — Requires `project:archive`.
- `GET /api/v1/organizations/{org_id}/projects/{project_id}/statistics` — Requires `project:view`; returns real aggregates (`total_issues`, `open_issues`, `in_progress_issues`, `resolved_issues`, `closed_issues`, `archived_issues`, `overdue_issues`, `member_count`, `by_type`, `by_priority`).
- `GET /POST/PATCH/DELETE /api/v1/organizations/{org_id}/projects/{project_id}/members[/{membership_id}]` — `VIEW_INTERNAL_COMMENTS` to list (`GUEST` blocked `403`); `project:manage_members` to mutate (`PROJECT_LEAD` blocked from granting/modifying `PROJECT_ADMIN`).
- `GET/POST/PATCH/DELETE /api/v1/organizations/{org_id}/projects/{project_id}/labels[/{label_id}]` — `project:view` / `project:manage_labels`.
- `GET/POST/PATCH/DELETE /api/v1/organizations/{org_id}/projects/{project_id}/components[/{component_id}]` — `project:view` / `project:manage_components`.

## 2. Custom Fields
- `GET/POST/PATCH/DELETE /api/v1/organizations/{org_id}/projects/{project_id}/custom-fields[/{field_id}]` — `project:view` / `project:manage_custom_fields`. Returns `409 custom_field_type_locked` if changing `field_type` with existing values; archives instead of hard-deleting when referenced.
- `GET /api/v1/organizations/{org_id}/issues/{issue_id}/custom-fields` — `project:view`.
- `PUT /api/v1/organizations/{org_id}/issues/{issue_id}/custom-fields` — `project:edit_issue`; validates required & typed values and records `CUSTOM_FIELD_CHANGED` history.

## 3. Issues, Search & Links
- `GET /api/v1/users/me/issues?scope=assigned|reported|all` — Executes `public.tf_list_my_issues` (JWT-bound `SECURITY DEFINER`, `taskflow_app` only).
- `POST /api/v1/organizations/{org_id}/projects/{project_id}/issues` — `project:create_issue`. Atomically increments `projects.next_issue_number` and creates `KEY-N`.
- `GET /api/v1/organizations/{org_id}/projects/{project_id}/issues` & `GET /api/v1/organizations/{org_id}/projects/{project_id}/search` — Full-text + filters (`q`, `issue_type`, `status`, `priority`, `assignee_id`, `reporter_id`, `label_id`, `component_id`, `parent_id`, `due_from`, `due_to`, `created_from`, `created_to`, `updated_from`, `updated_to`, `include_archived`, `sort_by`, `sort_dir`, `page`, `page_size`).
- `GET /api/v1/organizations/{org_id}/issues/{issue_id}` & `GET /api/v1/organizations/{org_id}/issues/key/{issue_key}` — `project:view` (emails redacted for `GUEST`).
- `PATCH /api/v1/organizations/{org_id}/issues/{issue_id}` — `project:edit_issue` (`project:assign_issue` if changing assignee; `project:edit_settings` if changing reporter).
- `PATCH /api/v1/organizations/{org_id}/issues/{issue_id}/assignee` — `project:assign_issue`.
- `PATCH /api/v1/organizations/{org_id}/issues/{issue_id}/status` — `project:move_issue`.
- `POST /api/v1/organizations/{org_id}/issues/{issue_id}/archive` & `.../restore` — `project:archive_issue`.
- `GET/POST/DELETE /api/v1/organizations/{org_id}/issues/{issue_id}/links[/{link_id}]` — `project:view` on BOTH source and target issues (`project:edit_issue` to add/remove).

## 4. Comments & Append-Only History
- `GET /api/v1/organizations/{org_id}/issues/{issue_id}/comments?page=...&page_size=...` — `project:view`; server omits `INTERNAL` comments for `GUEST`.
- `POST /api/v1/organizations/{org_id}/issues/{issue_id}/comments` — `project:add_comment`; rejects `INTERNAL` from `GUEST` (`403`).
- `PATCH /api/v1/organizations/{org_id}/comments/{comment_id}` — Author or `project:moderate_comments`; `GUEST` blocked from `INTERNAL` escalation (`403`).
- `DELETE /api/v1/organizations/{org_id}/comments/{comment_id}` — Author or `project:moderate_comments`; soft-delete + history record.
- `GET /api/v1/organizations/{org_id}/issues/{issue_id}/history?page=...&page_size=...` — `project:view`; `INTERNAL` comment history entries omitted server-side for `GUEST`.
