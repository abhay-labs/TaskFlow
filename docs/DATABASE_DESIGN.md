# TaskFlow — Database Design (PostgreSQL 16+)

## 1. Design Principles
- **Primary Keys:** UUIDv4/UUIDv7 (`uuid`) on all domain tables to prevent sequential ID enumeration across tenants.
- **Timestamps:** `TIMESTAMPTZ` (UTC) across all `created_at`, `updated_at`, `deleted_at`, `resolved_at`, and audit timestamps.
- **Soft Delete & Retention:** `deleted_at` on `organizations`, `projects`, `issues`, and `comments` to preserve historical reports and audit integrity.
- **Optimistic Concurrency:** `version INT NOT NULL DEFAULT 1` on `issues`, `boards`, and `workflows`.
- **Atomic Issue Numbering:** `project_counters(project_id PK, last_number)` locked via `SELECT ... FOR UPDATE` during issue creation.

## 2. Core Tables & Columns

### Identity & Organizations (Implemented in Migration `0002_stage2`)
- **`users`**: `id`, `email` (UNIQUE), `full_name`, `password_hash`, `avatar_url`, `job_title`, `is_active`, `is_superadmin`, `auth_provider`, `external_subject`, `created_at`, `updated_at`.
- **`user_sessions`**: `id`, `user_id` (FK), `family_id`, `refresh_token_hash` (UNIQUE), `user_agent`, `ip_address`, `expires_at`, `revoked_at`, `replaced_by_id`, `last_seen_at`, `created_at`.
- **`password_reset_tokens`**: `id`, `user_id` (FK), `token_hash` (UNIQUE), `expires_at`, `used_at`, `created_at`.
- **`organizations`**: `id`, `name`, `slug` (UNIQUE), `description`, `status` (`ACTIVE`/`SUSPENDED`), `created_by_id` (FK), `deleted_at`, `created_at`, `updated_at` (RLS `org_tenant_isolation`).
- **`organization_settings`**: `organization_id` (PK/FK), `allow_guest_invites`, `require_mfa_oidc`, `default_member_role`, `settings_json`, `updated_at` (RLS `tenant_isolation`).
- **`organization_memberships`**: `id`, `organization_id` (FK), `user_id` (FK), `role` (`ORG_OWNER`, `ORG_ADMIN`, `MEMBER`, `GUEST`), `status` (`ACTIVE`/`SUSPENDED`), `joined_at`, `UNIQUE(organization_id, user_id)` (RLS `tenant_isolation`).
- **`organization_invitations`**: `id`, `organization_id` (FK), `email`, `role`, `team_id` (nullable FK), `token_hash` (UNIQUE), `invited_by_id` (FK), `expires_at`, `accepted_at`, `revoked_at`, `created_at` (RLS `tenant_isolation`).
- **`teams`** & **`team_members`**: `id`, `organization_id` (FK), `name`, `department`, `description`, `lead_id` (FK), `is_archived`, `deleted_at`; `team_members(id, organization_id, team_id, user_id, role, joined_at)` (RLS `tenant_isolation`).
- **`projects`**, **`project_memberships`**, **`project_invitations`**, **`labels`**, **`components`**, **`issues`**, **`issue_links`**, **`issue_labels`**, **`issue_components`**, **`custom_field_definitions`**, **`issue_custom_field_values`**, **`issue_comments`**, **`issue_history`** *(Stage 3 Implemented in Migration `0005_stage3_projects_issues`)*: Atomic `projects.next_issue_number` counter, PostgreSQL GIN full-text index (`ix_issues_fts_idx`), typed custom field columns, `INTERNAL`/`EXTERNAL` comments, append-only `issue_history` (`UPDATE`/`DELETE` revoked), and `FORCE ROW LEVEL SECURITY` on all 10 new tables (see `STAGE3_DATABASE_SCHEMA.md`).
- **`audit_events`**: `id`, `organization_id` (nullable FK for global auth events), `actor_id` (FK), `action`, `resource_type`, `resource_id`, `outcome`, `ip_address`, `user_agent`, `metadata_json`, `created_at` (RLS `tenant_isolation`; `UPDATE`/`DELETE` revoked from `taskflow_app`).

### Projects, Workflows & Boards
- **`projects`**: `id`, `organization_id` (FK), `key`, `name`, `description`, `template` (`SCRUM`, `KANBAN`, `BUSINESS_OPS`), `lead_id` (FK), `default_workflow_id` (FK), `is_archived`, `settings_json` (JSONB), `deleted_at`, `created_at`, `updated_at`, `UNIQUE(organization_id, key)`.
- **`project_members`**: `id`, `project_id` (FK), `user_id` (FK), `role` (`PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`, `VIEWER`), `joined_at`, `UNIQUE(project_id, user_id)`.
- **`project_counters`**: `project_id` (PK/FK), `last_number`.
- **`workflows`**: `id`, `organization_id` (FK), `project_id` (nullable FK), `name`, `description`, `is_default`, `created_at`.
- **`workflow_statuses`**: `id`, `workflow_id` (FK), `name`, `category` (`TODO`, `IN_PROGRESS`, `DONE`), `color`, `position`, `is_initial`.
- **`workflow_transitions`**: `id`, `workflow_id` (FK), `name`, `from_status_id` (nullable FK = any), `to_status_id` (FK), `allowed_roles` (JSONB list of roles), `requires_assignee` (bool).
- **`boards`**: `id`, `organization_id` (FK), `project_id` (FK), `name`, `description`, `board_type` (`KANBAN`, `SCRUM`), `workflow_id` (nullable FK), `visibility` (`PROJECT`, `INTERNAL_ONLY`, `PRIVATE`), `filter_config_json` (JSON), `is_default`, `is_archived`, `created_by_id`, `created_at`, `updated_at`.
- **`board_columns`**: `id`, `organization_id` (FK), `board_id` (FK), `name`, `position`, `wip_limit` (soft limit check `> 0`), `status_ids_json` (JSON array), `created_at`, `updated_at`.
- **`board_memberships`**: `id`, `organization_id` (FK), `board_id` (FK), `user_id` (FK), `role` (`ADMIN`, `EDITOR`, `VIEWER`), `joined_at`, `UNIQUE(board_id, user_id)`.

### Sprints, Issues, Custom Fields & Metadata
- **`sprints`**: `id`, `organization_id` (FK), `project_id` (FK), `board_id` (FK), `name`, `goal`, `status` (`PLANNED`, `ACTIVE`, `COMPLETED`, `CANCELLED`), `start_date`, `end_date`, `started_at`, `completed_at`, `cancelled_at`, `created_by_id`, partial unique index `uq_sprints_one_active_per_board ON sprints(board_id) WHERE status = 'ACTIVE'`.
- **`sprint_issues`**: `id`, `organization_id` (FK), `sprint_id` (FK), `issue_id` (FK), `added_at`, `removed_at`, `outcome_status_key`, `outcome_category`, `story_points_snapshot`, `UNIQUE(sprint_id, issue_id)`.
- **`issues`**: `id`, `organization_id` (FK), `project_id` (FK), `issue_number`, `issue_key`, `issue_type` (`EPIC`, `STORY`, `TASK`, `BUG`, `SUBTASK`), `summary`, `description`, `priority`, `status` (`VARCHAR(40)`), `status_id` (FK -> `workflow_statuses.id`), `sprint_id` (FK -> `sprints.id`), `parent_id` (FK), `reporter_id` (FK), `assignee_id` (FK), `story_points`, `due_date`, `rank_order`, `version`, `is_archived`, `deleted_at`, `created_at`, `updated_at`.
- **`components`** & **`issue_components`**: project modules/subsystems.
- **`labels`** & **`issue_labels`**: project-scoped tags.
- **`issue_links`**: `source_issue_id`, `target_issue_id`, `link_type` (`BLOCKS`, `IS_BLOCKED_BY`, `RELATES_TO`, `DUPLICATES`).
- **`custom_fields`** & **`custom_field_values`**: `field_type` (`TEXT`, `NUMBER`, `DATE`, `SELECT`, `MULTI_SELECT`), `options_json`, `is_required`, `applicable_types`, and typed/JSONB value storage per issue.
- **`activity_logs`**: immutable issue/project field-level change history (`actor_id`, `action`, `field_name`, `old_value`, `new_value`, `created_at`).

### Collaboration, Analytics & Automation
- **`issue_comments`** *(Extended in Migration `0008_stage5b_comments_mentions`)*: `id`, `organization_id` (FK), `project_id` (FK), `issue_id` (FK), `parent_comment_id` (nullable FK -> `issue_comments.id ON DELETE RESTRICT`), `thread_depth` (`INT NOT NULL DEFAULT 0`, `CHECK 0..4`), `author_id` (FK), `content` (scrubbed to `"[Comment deleted]"` on delete), `visibility` (`INTERNAL`, `EXTERNAL`), `is_edited`, `edited_at`, `is_deleted`, `deleted_at`, `deleted_by_id`, `created_at`, `updated_at` (RLS `tenant_isolation`).
- **`comment_mentions`** *(Added in Migration `0008_stage5b_comments_mentions`)*: `id`, `organization_id` (FK), `project_id` (FK), `issue_id` (FK), `comment_id` (FK -> `issue_comments.id ON DELETE CASCADE`), `mentioned_user_id` (FK -> `users.id ON DELETE CASCADE`), `mentioning_user_id` (FK -> `users.id ON DELETE RESTRICT`), `created_at`, `UNIQUE(comment_id, mentioned_user_id)` (`ENABLE` + `FORCE ROW LEVEL SECURITY` fail-closed policy `tenant_isolation`, `taskflow_app` least-privilege grants).
- **`attachments`** *(Added in Migration `0007_stage5a_attachments`)*: `id`, `organization_id` (FK), `project_id` (FK), `issue_id` (FK), `uploader_id` (FK), `original_filename`, `storage_key` (UNIQUE), `mime_type`, `size_bytes`, `checksum_sha256`, `status` (`PENDING`, `READY`, `DELETED`, `PURGED`), `deleted_at`, `deleted_by_id`, `created_at`, `updated_at` (`ENABLE` + `FORCE ROW LEVEL SECURITY`).
- **`notification_outbox`** *(Added in Migration `0009_stage5c_notifications`)*: `id`, `organization_id` (FK), `event_type`, `aggregate_type`, `aggregate_id`, `actor_user_id` (nullable FK), `payload_json`, `idempotency_key` (UNIQUE), `status` (`PENDING`, `PROCESSING`, `PROCESSED`, `FAILED`, `DEAD_LETTER`), `attempt_count`, `available_at`, `locked_at`, `processed_at`, `last_error`, `created_at`, `updated_at` (`ENABLE` + `FORCE ROW LEVEL SECURITY`).
- **`notifications`** *(Added in Migration `0009_stage5c_notifications`)*: `id`, `organization_id` (FK), `recipient_user_id` (FK), `actor_user_id` (nullable FK), `event_type`, `title`, `body`, `resource_type`, `resource_id`, `project_id` (FK), `issue_id` (FK), `comment_id` (nullable FK), `visibility`, `is_read`, `read_at`, `idempotency_key`, `created_at`, `UNIQUE(recipient_user_id, idempotency_key)` (`ENABLE` + `FORCE ROW LEVEL SECURITY`).
- **`notification_preferences`** *(Added in Migration `0009_stage5c_notifications`)*: `id`, `organization_id` (FK), `user_id` (FK), `in_app_enabled`, `email_enabled`, `preferences_json`, `created_at`, `updated_at`, `UNIQUE(organization_id, user_id)` (`ENABLE` + `FORCE ROW LEVEL SECURITY`).
- **`email_delivery_logs`** *(Added in Migration `0010_stage5d_email_delivery`)*: `id`, `organization_id` (FK), `recipient_user_id` (FK), `notification_id` (nullable FK), `actor_user_id` (nullable FK), `project_id` (FK), `issue_id` (FK), `comment_id` (nullable FK), `visibility`, `email_type`, `recipient_email`, `subject`, `payload_context_json`, `status` (`PENDING`, `PROCESSING`, `SENT`, `FAILED`, `DEAD_LETTER`), `attempts`, `last_error_code`, `provider_message_id`, `idempotency_key`, `sent_at`, `created_at`, `updated_at`, `UNIQUE(idempotency_key)`, `UNIQUE(notification_id)` (`ENABLE` + `FORCE ROW LEVEL SECURITY`, grants strictly on `taskflow_app`).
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
