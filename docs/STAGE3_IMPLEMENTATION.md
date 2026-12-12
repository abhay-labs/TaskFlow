# TaskFlow — Stage 3 Implementation Summary

## 1. Overview
Stage 3 delivers the complete **Project Management, Project Permissions, and Core Issue Engine** on top of the approved Stage 1 foundation and Stage 2 hardened Identity, RBAC, Guest isolation, and PostgreSQL RLS layers (`b9649d4`).

## 2. Implemented Backend Modules
- **Permissions (`app/core/permissions.py`):** Extended `ProjectPermission` with `project:assign_issue`, `project:archive_issue`, `project:add_comment`, `project:moderate_comments`, `project:manage_labels`, `project:manage_components`, `project:manage_custom_fields`, `project:edit_settings`, `project:manage_members`, and `project:archive` while preserving all Stage 2 permissions.
- **Projects & Metadata (`app/modules/projects/*`):**
  - Project lifecycle (`POST/GET/PATCH`, `archive`, `restore`, `statistics`) with lead validation, category/visibility controls, key locking once `next_issue_number > 0`, and atomic concurrency-safe issue numbering via `UPDATE projects SET next_issue_number = next_issue_number + 1 RETURNING`.
  - Project-scoped **Labels** & **Components** CRUD with case-insensitive uniqueness (`lower(name)`).
  - Limited `PROJECT_LEAD` delegation (cannot grant/revoke `PROJECT_ADMIN`, cannot change project key, cannot archive project or `EPIC`s with active children).
- **Issue Engine (`app/modules/issues/*`):**
  - Core CRUD (`EPIC`, `STORY`, `TASK`, `BUG`, `SUBTASK`; initial statuses `OPEN`, `IN_PROGRESS`, `RESOLVED`, `CLOSED`; priorities `LOWEST`..`HIGHEST`; estimates and dates).
  - Parent-child hierarchy validation + iterative ancestry cycle detection.
  - Canonical non-hierarchical issue relationships (`BLOCKS`, `IS_BLOCKED_BY`, `RELATES_TO`, `DUPLICATES`, `IS_DUPLICATED_BY`) with perspective-aware serialization and cross-project visibility enforcement.
  - Project custom fields (`TEXT`, `NUMBER`, `DATE`, `BOOLEAN`, `SINGLE_SELECT`, `MULTI_SELECT`, `URL`) with strict validation, required-field checks, and type-lock protection (`409` when values exist).
  - Append-only `issue_history` (`UPDATE`/`DELETE` revoked at PostgreSQL role level) with `INTERNAL` visibility filtering for external guests.
  - PostgreSQL Full-Text Search (`GIN` + `websearch_to_tsquery`) + multi-filter + semantic sort + pagination.
  - Cross-org `/api/v1/users/me/issues` via JWT-bound `SECURITY DEFINER` function `public.tf_list_my_issues`.
- **Comments (`app/modules/comments/*`):** Paginated comments with `INTERNAL` vs `EXTERNAL` visibility, author/moderator edits/deletes, server-side guest exclusion, and transactional `issue_history` entries.

## 3. Architectural Conflict Resolutions
1. **Route Org-Scoping Compatibility with Fail-Closed RLS:** To uphold Stage 2 fail-closed `SET LOCAL app.current_org_id` without introducing unverified cross-tenant `project_id -> org_id` lookup bypasses, all Stage 3 org-scoped routes follow Stage 2's `/api/v1/organizations/{org_id}/...` convention, while `/api/v1/users/me/issues` mirrors `/api/v1/users/me/projects` via cryptographic PostgreSQL JWT verification (`tf_list_my_issues`).
2. **`GUEST` Issue/Comment Rule Alignment:** Consistent with Stage 2 Decision 2, `GUEST` users on explicitly assigned projects may view external-scoped items, create non-`EPIC` issues, and post `EXTERNAL` comments, while being blocked (`403`) from `INTERNAL` comments, `INTERNAL` history events, issue editing/assignment/archiving, employee directory emails, and unrelated projects.

## 4. Stage Boundaries Maintained
Workflow designer, Kanban/Scrum boards, sprint management, WebSocket collaboration broadcasts, notification/email delivery, MinIO attachment binaries, and automation rules are intentionally deferred to Stages 4–7.
