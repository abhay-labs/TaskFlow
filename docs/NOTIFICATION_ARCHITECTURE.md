# TaskFlow — Notification & Transactional Outbox Architecture (Stage 5C)

## 1. Event Catalogue

Centralized in `app/modules/notifications/models.py` (`NOTIFICATION_EVENT_TYPES`) and dispatched through `app/modules/notifications/outbox.py`:

| Event Type | Trigger Source | Recipient Selection | Visibility & Privacy Rules |
| :--- | :--- | :--- | :--- |
| `ISSUE_ASSIGNED` | `IssueService.create_issue`, `update_issue`, `change_assignee` | New `assignee_id` (`!= actor`) | `EXTERNAL`; requires active project membership |
| `ISSUE_MENTIONED` | Explicit issue-level mention outbox mapping | Validated `mentioned_user_ids` (`!= actor`) | Excludes inactive / removed / ineligible users |
| `COMMENT_MENTIONED` | `CommentService.add_comment` / `update_comment` | Newly mentioned active project users (`!= actor`) | `INTERNAL` excludes `GUEST`; no raw body leaked |
| `COMMENT_REPLIED` | `CommentService.add_comment` (with parent) | Parent author + assignee + reporter (minus mentioned & actor) | Inherits parent `INTERNAL`/`EXTERNAL`; never sent to `GUEST` on `INTERNAL` |
| `COMMENT_CREATED` | `CommentService.add_comment` (top-level) | Assignee + reporter (minus mentioned & actor); skipped if empty | Same as `COMMENT_REPLIED` |
| `ISSUE_STATUS_CHANGED` | `IssueService.update_issue`, `change_status`, `BoardService.move_issue` | Assignee + reporter (`!= actor`) | Only when old status != new status |
| `ISSUE_PRIORITY_CHANGED` | `IssueService.update_issue` | Assignee + reporter (`!= actor`) | Only when old priority != new priority |
| `ISSUE_DUE_DATE_CHANGED` | `IssueService.update_issue` | Assignee + reporter (`!= actor`) | Only when old due_date != new due_date |

---

## 2. Transactional Outbox Lifecycle (`public.notification_outbox`)

- **Atomic Enqueue:** Domain writes and `notification_outbox` insertions occur within the same uncommitted PostgreSQL transaction (`flush` before `commit`). Rolling back the domain change also rolls back the outbox row.
- **Statuses:** `PENDING` -> `PROCESSING` -> `PROCESSED` (or `FAILED` -> exponential backoff + jitter -> `DEAD_LETTER` after `max_attempts = 5`).
- **Concurrency & Locking:** `process_outbox_batch_in_session` claims bounded batches (`<= 25`) using `SELECT ... FOR UPDATE SKIP LOCKED` inside `set_tenant_context(session, org_id)`.
- **Crash & Outage Recovery:**
  - If Redis/Celery is unavailable when the API commits, the `PENDING` row remains in PostgreSQL.
  - Periodic Celery Beat task `taskflow.notifications.recover_outbox` runs every `30s` (`execute_outbox_recovery_sweep`), reclaims stale `PROCESSING` rows older than `stale_lock_seconds = 300`, and processes due `PENDING`/`FAILED` items inside `taskflow_app` (`NOBYPASSRLS`) tenant transactions.

---

## 3. Celery Queue Design

- Worker CLI (`docker-compose.yml`): `celery -A app.workers.celery_app worker --beat --loglevel=info --concurrency=2 -Q celery,notifications,email,file_cleanup` (`mem_limit: 256m`, `task_soft_time_limit=30`, `task_time_limit=45`).
- Routing (`app/workers/celery_app.py`):
  - `taskflow.notifications.*` -> `notifications`
  - `taskflow.email.*` -> `email` *(preserved for Stage 5D; zero SMTP email delivery triggered by Stage 5C events)*
  - `taskflow.files.*` -> `file_cleanup` *(Stage 5A MinIO cleanup)*

---

## 4. Preferences, Privacy & PostgreSQL RLS

- **Preference Defaults:** `notification_preferences` stores `(organization_id, user_id)` `in_app_enabled`, `email_enabled`, and per-event `preferences_json`. Missing DB rows or missing event keys default cleanly to enabled (`True`) so critical alerts are not dropped accidentally.
- **Privacy:** Recipient eligibility (`User.is_active`, `OrganizationMembership.status == 'ACTIVE'`, `ProjectMembership`, `VIEW_INTERNAL_COMMENTS` for `INTERNAL` events) is re-validated at worker consumption time. Notification titles/bodies omit email addresses and omit raw `INTERNAL` comment text.
- **PostgreSQL RLS:** `notification_outbox`, `notifications`, and `notification_preferences` all enforce `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` (`organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid`) with grants restricted strictly to `taskflow_app` (`NOBYPASSRLS`). Multi-tenant recovery org UUID discovery uses `public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ)` owned by `taskflow_rls_fn` with `EXECUTE` granted exclusively to `taskflow_superadmin`.

---

## 5. Operational Recovery Procedures

1. **Inspect Dead-Letter / Failed Outbox Items (as migrator/superadmin inside tenant context):**
   ```sql
   BEGIN;
   SELECT set_config('app.current_org_id', '<org-uuid>', true);
   SELECT id, event_type, status, attempt_count, available_at, last_error
   FROM public.notification_outbox
   WHERE status IN ('FAILED', 'DEAD_LETTER')
   ORDER BY created_at DESC;
   COMMIT;
   ```
2. **Replay a Dead-Lettered Event Manually:**
   Reset `status = 'PENDING'`, `attempt_count = 0`, `available_at = now()`, `locked_at = NULL` inside the tenant transaction; the next `30s` recovery sweep processes it idempotently (`UNIQUE (recipient_user_id, idempotency_key)` prevents duplicates).
