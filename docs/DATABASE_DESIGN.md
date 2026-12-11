# TaskFlow — Database Design (PostgreSQL 16+)

## 1. Design Principles
- **Primary Keys:** UUIDv4/UUIDv7 (`uuid`) on all domain tables to prevent sequential ID enumeration across tenants.
- **Timestamps:** `TIMESTAMPTZ` (UTC) across all `created_at`, `updated_at`, `deleted_at`, `resolved_at`, and audit timestamps.
- **Soft Delete & Retention:** `deleted_at` on `organizations`, `projects`, `issues`, and `comments` to preserve historical reports and audit integrity.
- **Optimistic Concurrency:** `version INT NOT NULL DEFAULT 1` on `issues`, `boards`, and `workflows`.
- **Atomic Issue Numbering:** `project_counters(project_id PK, last_number)` locked via `SELECT ... FOR UPDATE` during issue creation.

## 2. Core Tables & Columns

### Identity & Organizations
- **`users`**: `id`, `email` (UNIQUE), `full_name`, `password_hash`, `avatar_url`, `job_title`, `is_active`, `is_superadmin`, `created_at`, `updated_at`.
- **`user_sessions`**: `id`, `user_id` (FK), `family_id`, `refresh_token_hash` (UNIQUE), `user_agent`, `ip_address`, `expires_at`, `revoked_at`, `replaced_by_id`, `last_seen_at`, `created_at`.
- **`password_reset_tokens`**: `id`, `user_id` (FK), `token_hash` (UNIQUE), `expires_at`, `used_at`, `created_at`.
- **`organizations`**: `id`, `name`, `slug` (UNIQUE), `description`, `settings_json` (JSONB), `deleted_at`, `created_at`, `updated_at`.
- **`memberships`** (Org Membership): `id`, `organization_id` (FK), `user_id` (FK), `role` (`ORG_OWNER`, `ORG_ADMIN`, `MEMBER`, `GUEST`), `joined_at`, `UNIQUE(organization_id, user_id)`.
- **`invitations`**: `id`, `organization_id` (FK), `email`, `role`, `team_id` (nullable FK), `token_hash` (UNIQUE), `invited_by_id` (FK), `expires_at`, `accepted_at`, `created_at`.
- **`teams`** & **`team_members`**: `id`, `organization_id` (FK), `name`, `department`, `lead_id` (FK); `team_members(team_id, user_id, role)`.
- **`audit_logs`**: `id`, `organization_id` (FK), `actor_id` (FK), `action`, `resource_type`, `resource_id`, `ip_address`, `metadata` (JSONB), `created_at`.

### Projects, Workflows & Boards
- **`projects`**: `id`, `organization_id` (FK), `key`, `name`, `description`, `template` (`SCRUM`, `KANBAN`, `BUSINESS_OPS`), `lead_id` (FK), `default_workflow_id` (FK), `is_archived`, `settings_json` (JSONB), `deleted_at`, `created_at`, `updated_at`, `UNIQUE(organization_id, key)`.
- **`project_members`**: `id`, `project_id` (FK), `user_id` (FK), `role` (`PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`, `VIEWER`), `joined_at`, `UNIQUE(project_id, user_id)`.
- **`project_counters`**: `project_id` (PK/FK), `last_number`.
- **`workflows`**: `id`, `organization_id` (FK), `project_id` (nullable FK), `name`, `description`, `is_default`, `created_at`.
- **`workflow_statuses`**: `id`, `workflow_id` (FK), `name`, `category` (`TODO`, `IN_PROGRESS`, `DONE`), `color`, `position`, `is_initial`.
- **`workflow_transitions`**: `id`, `workflow_id` (FK), `name`, `from_status_id` (nullable FK = any), `to_status_id` (FK), `allowed_roles` (JSONB list of roles), `requires_assignee` (bool).
- **`boards`**: `id`, `project_id` (FK), `name`, `board_type` (`SCRUM`, `KANBAN`), `swimlane_mode` (`NONE`, `ASSIGNEE`, `EPIC`, `PRIORITY`), `filter_query` (JSONB), `created_at`.
- **`board_columns`**: `id`, `board_id` (FK), `name`, `position`, `wip_limit`, `status_ids` (JSONB array or join table `board_column_statuses`).

### Sprints, Issues, Custom Fields & Metadata
- **`sprints`**: `id`, `project_id` (FK), `board_id` (nullable FK), `name`, `goal`, `status` (`PLANNED`, `ACTIVE`, `CLOSED`), `start_date`, `end_date`, `started_at`, `completed_at`, `created_at`.
- **`issues`**: `id`, `organization_id` (FK), `project_id` (FK), `issue_number`, `issue_key`, `issue_type` (`EPIC`, `STORY`, `TASK`, `BUG`, `SUBTASK`), `title`, `description`, `priority`, `status_id` (FK), `sprint_id` (FK), `parent_id` (FK), `epic_id` (FK), `reporter_id` (FK), `assignee_id` (FK), `story_points`, `due_date`, `rank`, `version`, `resolved_at`, `deleted_at`, `created_at`, `updated_at`.
- **`components`** & **`issue_components`**: project modules/subsystems.
- **`labels`** & **`issue_labels`**: project-scoped tags.
- **`issue_links`**: `source_issue_id`, `target_issue_id`, `link_type` (`BLOCKS`, `IS_BLOCKED_BY`, `RELATES_TO`, `DUPLICATES`).
- **`custom_fields`** & **`custom_field_values`**: `field_type` (`TEXT`, `NUMBER`, `DATE`, `SELECT`, `MULTI_SELECT`), `options_json`, `is_required`, `applicable_types`, and typed/JSONB value storage per issue.
- **`activity_logs`**: immutable issue/project field-level change history (`actor_id`, `action`, `field_name`, `old_value`, `new_value`, `created_at`).

### Collaboration, Analytics & Automation
- **`comments`**: `id`, `issue_id` (FK), `parent_comment_id` (nullable FK for threading), `author_id` (FK), `body`, `edited_at`, `deleted_at`, `created_at`.
- **`attachments`**: `id`, `organization_id` (FK), `issue_id` (FK), `uploader_id` (FK), `filename`, `content_type`, `size_bytes`, `storage_key`, `checksum_sha256`, `created_at`.
- **`notifications`** & **`notification_preferences`**: per-user, org-scoped notifications and channel opt-in/out preferences.
- **`saved_filters`**: `id`, `organization_id` (FK), `project_id` (nullable FK), `owner_id` (FK), `name`, `filter_json` (JSONB), `is_shared`.
- **`automation_rules`** & **`automation_executions`**: `trigger_type`, `conditions_json`, `actions_json`, `is_active`, execution status (`SUCCESS`, `SKIPPED`, `FAILED`), `duration_ms`, `error_message`.

## 3. Indexing Strategy
- `UNIQUE (organization_id, key)` on `projects`
- `UNIQUE (project_id, issue_key)` on `issues`
- `INDEX (organization_id, project_id, sprint_id, status_id, rank)` on `issues`
- `GIN` full-text index on `to_tsvector('english', coalesce(issue_key,'') || ' ' || title || ' ' || coalesce(description,''))`
- `INDEX (organization_id, created_at DESC)` on `audit_logs`
- `INDEX (user_id, is_read, created_at DESC)` on `notifications`
- `INDEX (rule_id, created_at DESC)` on `automation_executions`
