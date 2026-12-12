# TaskFlow — Stage 5C Audit & Implementation Plan
## Notification Backend, Transactional Outbox, Reliable Celery Processing & `user:me` WebSocket Delivery

**Scope:** Stage 5C ONLY (excludes SMTP email delivery, email templates, Stage 5D Notification Center UI / bell popover, browser notifications, and Stage 5E).

---

## 1. Phase 0 Audit Findings

| Area | Verified Baseline |
| :--- | :--- |
| **Workspace & Git State** | `E:\taskflow\` (`E:\stratum\` untouched); branch `main`, clean working tree, `HEAD = 28d624288a54e79cc534fb873aaf81d9c4373f5c` (Stage 5B commit) |
| **Alembic Head** | `0008_stage5b_comments_mentions` (`30` fail-closed RLS policies across `public`; `taskflow_app` `NOBYPASSRLS`) |
| **Notifications Module** | Contains only `AuditEvent` (`audit_events`) and `/organizations/{org_id}/audit-logs` (`audit.py`, `models.py`, `router.py`) |
| **Celery (`celery_app.py`, `docker-compose.yml`)** | Single worker container (`mem_limit: 256m`, `--concurrency=2`) listening on `-Q celery,email,file_cleanup`; `task_acks_late=True`, `worker_prefetch_multiplier=1` |
| **Domain Event Sources** | `IssueService` (`create_issue`, `update_issue`, `change_assignee`, `change_status`), `BoardService.move_issue`, `CommentService` (`add_comment`, `update_comment`) |
| **WebSocket (`websocket/{router,manager,publisher}.py`)** | Authenticates JWT + JTI/SID revocation + `UserSession` + org/project/board ACLs; broadcasts via Redis Pub/Sub `taskflow:ws:events`; drops `INTERNAL` frames for `GUEST` sockets |

---

## 2. Queue & Worker Architecture

- Retain the single lightweight Celery worker container (`taskflow_celery_worker`) and add `notifications` queue to `-Q celery,notifications,email,file_cleanup` in `docker-compose.yml` (`email` route preserved for Stage 5D readiness without SMTP sending).
- **`app/workers/celery_app.py`:** Route `"taskflow.notifications.*": {"queue": "notifications"}` and add `beat_schedule` entry (`taskflow.notifications.recover_outbox` every `30s`) plus bounded execution limits (`task_soft_time_limit=30`, `task_time_limit=45`).
- Worker sessions connect via `NullPool` as least-privilege `taskflow_app` (`NOBYPASSRLS`) with `set_tenant_context(session, org_id)`. Pending org discovery across tenants during Redis recovery uses `superadmin_session_scope()` calling strictly scoped `public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ)` (owned by `taskflow_rls_fn`, returning only org UUIDs with zero payloads; `EXECUTE` revoked from `PUBLIC` and `taskflow_app`).

---

## 3. Event Catalogue & Outbox Contract

Supported `NOTIFICATION_EVENT_TYPES`:
- `ISSUE_ASSIGNED` (`create_issue` with `assignee_id`, `update_issue` changing `assignee_id`, `change_assignee`)
- `ISSUE_MENTIONED` (centralized mapping for issue-level mentions & explicit outbox processing)
- `COMMENT_MENTIONED` (`CommentService.add_comment` / `update_comment` adding new `CommentMention`s)
- `COMMENT_REPLIED` (`CommentService.add_comment` with `parent_comment_id`)
- `COMMENT_CREATED` (`CommentService.add_comment` top-level; emitted/persisted ONLY when at least one eligible non-actor recipient exists)
- `ISSUE_STATUS_CHANGED` (`update_issue`, `change_status`, `BoardService.move_issue`)
- `ISSUE_PRIORITY_CHANGED` (`update_issue` changing `priority`)
- `ISSUE_DUE_DATE_CHANGED` (`update_issue` changing `due_date`)

### Outbox Schema (`notification_outbox`)
- Columns: `id` (UUID PK), `organization_id` (FK `organizations.id`), `event_type`, `aggregate_type`, `aggregate_id`, `actor_user_id` (nullable FK), `payload_json`, `idempotency_key` (UNIQUE), `status` (`PENDING | PROCESSING | PROCESSED | FAILED | DEAD_LETTER`), `attempt_count`, `available_at`, `locked_at`, `processed_at`, `last_error`, `created_at`, `updated_at`.
- Transaction Guarantee: Domain mutations and outbox inserts share the exact same SQLAlchemy transaction (`flush` before `commit`). Redis/Celery failures after `commit()` never drop events; bounded batch claiming (`SELECT ... FOR UPDATE SKIP LOCKED`), stale `PROCESSING` recovery, exponential backoff + jitter retries (`max_attempts = 5`), and `DEAD_LETTER` transition handle failures cleanly.

---

## 4. Notification Generation, Preferences & Privacy Rules

1. **`notifications` Table:** `id`, `organization_id`, `recipient_user_id`, `actor_user_id`, `event_type`, `title`, `body`, `resource_type`, `resource_id`, `project_id`, `issue_id`, `comment_id` (nullable), `visibility` (`INTERNAL | EXTERNAL`), `is_read`, `read_at`, `idempotency_key`, `created_at`, `UNIQUE (recipient_user_id, idempotency_key)`.
2. **`notification_preferences` Table:** `id`, `organization_id`, `user_id`, `in_app_enabled` (`true`), `email_enabled` (`true`), `preferences_json` (validated map of `NOTIFICATION_EVENT_TYPES` -> `{"in_app": bool, "email": bool}`), `updated_at`, `UNIQUE (organization_id, user_id)`. Missing rows/keys default cleanly to enabled so critical notifications are never accidentally suppressed.
3. **Recipient & Privacy Rules:**
   - Re-verify `User.is_active`, active `OrganizationMembership`, and `ProjectMembership` / project visibility inside transaction at consumption time.
   - Never notify `actor_user_id` of their own action.
   - Deduplicate per recipient within the same action (`COMMENT_MENTIONED` takes precedence over `COMMENT_REPLIED` / `COMMENT_CREATED` on the same comment so a mentioned parent author receives one notification, not two).
   - Never create an `INTERNAL` comment notification for a `GUEST`, never include raw `INTERNAL` comment bodies in `title`/`body`, and never include user email addresses.

---

## 5. User-Scoped WebSocket (`user:me`) & REST APIs

- **WebSocket:** `/api/v1/ws/subscribe?org_id=<uuid>&channel=user:me&token=<jwt>` binds strictly to `user.id` from the verified JWT (room `org:{org_id}:user:{user.id}`). After notification insertion commits, `publish_realtime_event` fans out `NOTIFICATION_CREATED` to `org:{org_id}:user:{recipient_user_id}` via Redis Pub/Sub without broadcasting to project rooms.
- **REST Endpoints (`/api/v1/organizations/{org_id}/...`):**
  - `GET /notifications` (paginated, filterable by `is_read` & `event_type`, scoped strictly to `org_ctx.user.id`)
  - `GET /notifications/unread-count`
  - `PATCH /notifications/{notification_id}/read` (owner check + idempotent `read_at`)
  - `POST /notifications/read-batch` (bounded batch up to 100 IDs or mark-all-read for `org_ctx.user.id`)
  - `GET /notification-preferences` & `PUT /notification-preferences` (strictly authenticated user in `org_id`)

---

## 6. Database Migration (`0009_stage5c_notifications`) & Testing Plan

- **Migration:** `0009_stage5c_notifications` (<= 32 chars for `alembic_version.version_num`; down_revision `0008_stage5b_comments_mentions`) creates `notification_outbox`, `notifications`, and `notification_preferences`, enables/forces RLS (`tenant_isolation` fail-closed), revokes `PUBLIC`/`taskflow_superadmin`, grants CRUD to `taskflow_app`, and creates `tf_worker_pending_outbox_orgs`.
- **Tests:** Comprehensive PostgreSQL + Redis integration tests covering outbox atomicity, rollback, Redis outage & worker crash recovery, stale lock reclaim, retry backoff & `DEAD_LETTER`, all 8 event types, preference filtering & defaults, inactive/removed members, `GUEST` & email privacy isolation, `user:me` WS spoofing prevention & delivery, REST endpoints, and RLS (`test_stage5c_notifications.py`) plus full Stage 1–5B backend & frontend regression suites.
