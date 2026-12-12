# TaskFlow — Stage 5 Audit & Implementation Plan
## MinIO Attachments, Threaded Collaboration, @Mentions, Notification Center & Background Workers

**Status:** Audit Complete — Awaiting Explicit Approval Before Implementation (`Stage 5A`–`5E`)

---

## 1. Repository & Runtime Verification Findings

| Item | Verified Observation |
| :--- | :--- |
| **Workspace** | `E:\taskflow\` (`E:\stratum\` untouched) |
| **Git Branch & Working Tree** | `main`, clean working tree |
| **Git Commit History** | Feature Stage 4 commit `8371b97` (`feat(stage4): implement workflow engine, Kanban/Scrum boards, sprint concurrency, RLS & WebSocket sync`), followed by infrastructure alignment commits `6bee7b0` (`pgsty/minio` drop-in + `SUPERADMIN_DATABASE_URL` + `.dockerignore`) and `e597745` (`redis>=6.1.0` compatibility for Celery/Kombu in Docker). Current `HEAD`: `e597745`. |
| **Alembic Head** | `0006_stage4_agile_boards` (`28` RLS-protected tenant tables under `FORCE ROW LEVEL SECURITY`, `taskflow_app` `NOBYPASSRLS`, zero custom-GUC RLS bypass, JWT-bound `SECURITY DEFINER` routines). |
| **Docker & Infrastructure** | Docker Compose `core` stack is live and healthy: `taskflow_postgres` (`5432`), `taskflow_redis` (`6379`), `taskflow_minio` (`pgsty/minio:latest` on `9000`/`9001`, bucket `taskflow-attachments` initialized by `taskflow_minio_init`), `taskflow_backend` (`8000`), `taskflow_celery_worker` (`celery@` connected to Redis broker DB `1`), and `taskflow_frontend` (`5173`). `/health/ready` reports `{"status":"ready","checks":{"database":"ok","redis":"ok","storage":"ok"}}`. |

---

## 2. Current Architecture & Reusable Components Audit

### 2.1 Existing Foundations Ready to Reuse / Extend
1. **Object Storage Abstraction (`backend/app/integrations/storage.py`)**
   - Exists: `ObjectStorageBackend` Protocol + `S3StorageBackend` using `boto3` (`ensure_bucket`, `put_object`, `get_object_bytes`, `delete_object`, `check_health`), wired to `STORAGE_ENDPOINT_URL`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, `STORAGE_BUCKET`, `STORAGE_REGION`, `STORAGE_SECURE`, `MAX_UPLOAD_BYTES`.
   - Missing for Stage 5: `head_object`, `object_exists`, `generate_presigned_download_url(key, expires_seconds, filename, content_type)` + optional local/in-memory test storage adapter (`STORAGE_BACKEND=memory|s3` for offline unit tests alongside real MinIO integration tests) and magic-byte/MIME content inspection.

2. **Permissions & Project/Guest Guardrails (`backend/app/core/permissions.py`, `app/modules/projects/dependencies.py`, `app/modules/projects/router.py`)**
   - Exists: `ProjectPermission` includes `ACCESS_PRIVATE_ATTACHMENTS` (held by `PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`, `VIEWER`, `GUEST`), `CREATE_ISSUE`, `EDIT_ISSUE`, `ADD_COMMENT`, `MODERATE_COMMENTS`, `VIEW_INTERNAL_COMMENTS`, and `ADMINISTER_PROJECT`. Note that `GET /organizations/{org_id}/projects/{project_id}/attachments/access` already exists in `projects/router.py` for Stage 2 security checks and will be preserved untouched.
   - Extension needed: Define `ProjectPermission.UPLOAD_ATTACHMENT` (`PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`, plus `GUEST` strictly on assigned non-archived projects) and `ProjectPermission.DELETE_ATTACHMENT` (`PROJECT_ADMIN`, `PROJECT_LEAD`, plus uploader deletion policy when `ADD_COMMENT`/`UPLOAD_ATTACHMENT` permits). `VIEWER` remains strictly read-only (`ACCESS_PRIVATE_ATTACHMENTS` download only; cannot upload or delete).

3. **Issue Comments & History (`backend/app/modules/comments/*`, `backend/app/modules/issues/history.py`)**
   - Exists: `IssueComment` (`issue_comments`) supports `INTERNAL`/`EXTERNAL` visibility, `is_edited`, `edited_at`, soft deletion (`is_deleted`, `deleted_at`, `deleted_by_id`), append-only `issue_history` recording (`COMMENT_CREATED`, `COMMENT_EDITED`, `COMMENT_DELETED`), server-side `GUEST` exclusion from `INTERNAL` comments, and WebSocket `COMMENT_CREATED` publishing.
   - Extension needed: Add `parent_comment_id` + `thread_depth` (enforcing `MAX_COMMENT_DEPTH = 4`), thread tree/flat-with-parent responses, reply visibility inheritance/validation (preventing `GUEST` from replying to or reading `INTERNAL` threads, and preventing replies to `INTERNAL` comments from downgrading parent privacy unless permitted), and tombstone rendering (`"[Comment deleted]"`) when a deleted comment has active descendants.

4. **User Directory & `@mention` Identification (`backend/app/modules/auth/models.py`)**
   - Finding: `User` stores `email` and `full_name` (no separate `username` column). `GUEST` users have zero `OrgPermission.VIEW_DIRECTORY` access.
   - Decision/Design: Add a safe `@username` handle convention (`@<email_localpart>` case-insensitive lookup scoped strictly to active project members, or exact `@user:<uuid>`/`@[Full Name](handle)` completion token) exposed only through a project-scoped mention-search endpoint (`GET /organizations/{org_id}/projects/{project_id}/mention-candidates?q=...`). For `GUEST` actors, responses hide email addresses (`email: null`), expose only `(user_id, handle, full_name, role)` of active members of that **assigned project**, and reject mentioning users outside the project or organization.

5. **Celery Workers & Redis Infrastructure (`backend/app/workers/celery_app.py`, `backend/app/workers/tasks.py`)**
   - Exists: `celery_app` connected to `CELERY_BROKER_URL` (`redis://.../1`) and `CELERY_RESULT_BACKEND` (`redis://.../2`) with `task_acks_late=True`, `worker_prefetch_multiplier=1`, and async `NullPool` RLS helper `execute_tenant_org_digest` in `tasks.py`.
   - Extension needed: Multi-queue routing (`notifications`, `email`, `file_cleanup`, `celery`), retry backoff (`autoretry_for`, `retry_backoff=True`, `max_retries`), `task_soft_time_limit` / `task_time_limit`, outbox recovery beat/periodic sweep task, and idempotent worker handlers (`NullPool` + `SET LOCAL app.current_org_id`). Keep single Celery worker container consuming all Stage 5 queues (`-Q celery,notifications,email,file_cleanup`) in `docker-compose.yml` to respect the 8 GB RAM constraint.

6. **WebSockets & Redis Pub/Sub (`backend/app/websocket/{manager,publisher,router}.py`)**
   - Exists: `/ws/subscribe` verifies JWT, `jti`/`sid` Redis revocation lists, `UserSession.revoked_at`, active org/project/board memberships, and drops `visibility == "INTERNAL"` frames from `GUEST` connections via Redis Pub/Sub `taskflow:ws:events`.
   - Extension needed: Add authenticated user-scoped channel `user:me` (resolved exclusively from JWT `sub` — never trusting arbitrary user UUIDs in query parameters) mapped in-memory to `org:{org_id}:user:{user_id}` so new in-app notifications push live to the Notification Bell only within the active authorized organization.

7. **Audit Events & Notification Placeholder Module (`backend/app/modules/notifications/*`)**
   - Exists: Contains only `AuditEvent` (`audit_events`) and `/organizations/{org_id}/audit-logs`.
   - Extension plan: Preserve `AuditEvent` and `audit_events` immutability completely untouched; add notification models (`Notification`, `NotificationPreference`, `NotificationOutbox`, `EmailDeliveryLog`), service, schemas, and `/notifications` endpoints alongside `audit.py`.

8. **Configuration (`backend/app/core/config.py`)**
   - Extension needed: Add `STORAGE_BACKEND` (`"s3"` default, `"memory"` override for non-MinIO unit tests), `ATTACHMENT_ALLOWED_EXTENSIONS`, `ATTACHMENT_ALLOWED_MIME_TYPES`, `ATTACHMENT_PRESIGN_EXPIRY_SECONDS` (`120`), `RATE_LIMIT_UPLOAD_PER_MIN` (`20`), `UPLOAD_ABANDONED_TTL_SECONDS` (`3600`), `APP_BASE_URL` (`http://localhost:5173`), `EMAIL_BACKEND` (`"smtp"` / `"memory"`), `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_TLS`, `SMTP_USE_SSL`.

9. **Frontend (`E:\taskflow\frontend\src`)**
   - Exists: [AppShell.tsx](file:///E:/taskflow/frontend/src/components/layout/AppShell.tsx), [IssueDetailPage.tsx](file:///E:/taskflow/frontend/src/features/issues/IssueDetailPage.tsx), [AppRoutes.tsx](file:///E:/taskflow/frontend/src/routes/AppRoutes.tsx), `stage3-api.ts`, `useProjectWebSocket.ts`.
   - Extension plan:
     - Add attachment upload/list/download/delete card inside `IssueDetailPage.tsx` (using `XMLHttpRequest` upload progress or `fetch` progress with retry state).
     - Upgrade `IssueDetailPage.tsx` comment section into a nested thread view with Reply button, depth-aware indentation, deleted tombstones, and inline `@mention` autocomplete dropdown.
     - Add Notification Bell + Unread Badge + Popover/Dropdown inside `AppShell.tsx` header (subscribed to `user:me` WebSocket channel), `/notifications` full Notification Center page, and `/settings/notifications` (and `/profile` link) Notification Preferences page.

---

## 3. Proposed Database Schema & Alembic Migration (`0007_stage5_collab_attachments`)

### 3.1 Altered Tables
1. **`issue_comments`** (additive nullable columns, safe backwards-compatible migration):
   - `parent_comment_id` (`UUID`, nullable, `FK issue_comments.id ON DELETE RESTRICT`, indexed)
   - `thread_depth` (`INTEGER`, `NOT NULL`, `DEFAULT 0`, `CHECK (thread_depth >= 0 AND thread_depth <= 4)`)

### 3.2 New Tenant-Scoped Tables (All with `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`)
1. **`attachments`**:
   - `id` (`UUID PK`), `organization_id` (`UUID FK organizations.id`), `project_id` (`UUID FK projects.id`), `issue_id` (`UUID FK issues.id`), `uploader_id` (`UUID FK users.id`)
   - `original_filename` (`VARCHAR(255)`), `storage_key` (`VARCHAR(512) UNIQUE`), `mime_type` (`VARCHAR(120)`), `size_bytes` (`BIGINT CHECK (> 0)`), `checksum_sha256` (`VARCHAR(64)`)
   - `status` (`VARCHAR(20)`: `'PENDING' | 'READY' | 'DELETED' | 'PURGED'`), `created_at`, `updated_at`, `deleted_at`, `deleted_by_id`
   - Indexes: `(organization_id, issue_id, status, created_at)`, `(status, created_at)` for idempotent cleanup sweep.
2. **`comment_mentions`**:
   - `id` (`UUID PK`), `organization_id` (`UUID FK`), `project_id` (`UUID FK`), `issue_id` (`UUID FK`), `comment_id` (`UUID FK issue_comments.id ON DELETE CASCADE`), `mentioned_user_id` (`UUID FK users.id`), `mentioning_user_id` (`UUID FK users.id`)
   - `processing_status` (`VARCHAR(20)`: `'PENDING' | 'NOTIFIED' | 'SKIPPED'`), `created_at`
   - Constraint: `UNIQUE (comment_id, mentioned_user_id)` (prevents duplicate mentions within the same comment).
3. **`notifications`**:
   - `id` (`UUID PK`), `organization_id` (`UUID FK`), `recipient_user_id` (`UUID FK users.id`), `actor_user_id` (`UUID nullable FK users.id`)
   - `event_type` (`ISSUE_ASSIGNED | ISSUE_MENTIONED | COMMENT_REPLY | ISSUE_STATUS_CHANGED | ISSUE_COMMENTED`)
   - `project_id` (`UUID FK`), `issue_id` (`UUID FK`), `comment_id` (`UUID nullable FK issue_comments.id ON DELETE SET NULL`)
   - `title` (`VARCHAR(200)`), `message` (`VARCHAR(500)` — scrubbed of any `INTERNAL` comment body), `metadata_json` (`JSON`), `is_read` (`BOOLEAN DEFAULT false`), `read_at` (`TIMESTAMPTZ nullable`), `idempotency_key` (`VARCHAR(160)`), `created_at`
   - Constraint: `UNIQUE (recipient_user_id, idempotency_key)` + Index `(organization_id, recipient_user_id, is_read, created_at DESC)`.
   - RLS Policy: Fail-closed `organization_id::text = current_setting('app.current_org_id', true)` (plus application-enforced `recipient_user_id = current_user.id`).
4. **`notification_preferences`**:
   - `id` (`UUID PK`), `organization_id` (`UUID FK`), `user_id` (`UUID FK users.id`)
   - `in_app_enabled` (`BOOL DEFAULT true`), `email_enabled` (`BOOL DEFAULT true`)
   - `issue_assigned_in_app` / `issue_assigned_email` (`BOOL DEFAULT true`)
   - `issue_mentioned_in_app` / `issue_mentioned_email` (`BOOL DEFAULT true`)
   - `comment_reply_in_app` / `comment_reply_email` (`BOOL DEFAULT true`)
   - `issue_status_changed_in_app` / `issue_status_changed_email` (`BOOL DEFAULT true`)
   - `issue_commented_in_app` / `issue_commented_email` (`BOOL DEFAULT true` / `false` default or `true` consistent with sensible defaults), `updated_at`
   - Constraint: `UNIQUE (organization_id, user_id)`.
5. **`notification_outbox`** (Transactional Outbox):
   - `id` (`UUID PK`), `organization_id` (`UUID FK`), `event_type` (`VARCHAR(60)`), `aggregate_type` (`VARCHAR(40)`), `aggregate_id` (`UUID`), `idempotency_key` (`VARCHAR(160) UNIQUE`)
   - `payload_json` (`JSON`), `status` (`'PENDING' | 'PROCESSING' | 'SENT' | 'DEAD_LETTER'`), `attempts` (`INTEGER DEFAULT 0`), `last_error` (`TEXT`), `next_retry_at` (`TIMESTAMPTZ`), `processed_at` (`TIMESTAMPTZ`), `created_at`, `updated_at`
   - Index: `(status, next_retry_at)`.
6. **`email_delivery_logs`**:
   - `id` (`UUID PK`), `organization_id` (`UUID FK`), `notification_id` (`UUID nullable FK notifications.id ON DELETE SET NULL`), `recipient_user_id` (`UUID FK users.id`), `recipient_email` (`VARCHAR(255)`)
   - `template_name` (`VARCHAR(80)`), `subject` (`VARCHAR(255)`), `idempotency_key` (`VARCHAR(160) UNIQUE`), `status` (`'QUEUED' | 'SENT' | 'SKIPPED_PREFERENCE' | 'FAILED' | 'DEAD_LETTER'`), `attempts` (`INT`), `provider_message_id` (`VARCHAR(255)`), `error_message` (`TEXT`), `sent_at` (`TIMESTAMPTZ`), `created_at`, `updated_at`

**PostgreSQL Privileges:** `REVOKE ALL ON TABLE ... FROM PUBLIC`, `GRANT SELECT, INSERT, UPDATE, DELETE` only as appropriate to `taskflow_app` (`email_delivery_logs` / `notifications` / `attachments` / `outbox` strictly tenant-isolated under `FORCE ROW LEVEL SECURITY` with `organization_id = current_setting('app.current_org_id', true)`). No `SECURITY DEFINER` routines added unless strictly needed (existing `user:me` WebSocket check runs inside `set_tenant_context(db, org_id)` directly as `taskflow_app`).

---

## 4. Proposed API Endpoints (`/api/v1`)

### Module A — Attachments (`/organizations/{org_id}/...`)
- `POST /organizations/{org_id}/issues/{issue_id}/attachments` — Multipart upload (`UploadFile`), validates permission (`UPLOAD_ATTACHMENT`), size limit, extension, magic bytes/MIME, path traversal sanitization, computes SHA-256, stores `PENDING` -> uploads to S3/MinIO -> marks `READY` (or marks `DELETED`/cleans up object on failure). Rate-limited via Redis.
- `GET /organizations/{org_id}/issues/{issue_id}/attachments` — List `READY` attachments on an authorized issue.
- `GET /organizations/{org_id}/attachments/{attachment_id}/download` — Verifies org, project (`ACCESS_PRIVATE_ATTACHMENTS`), and issue access (returns `404` for cross-tenant to avoid existence leak). Streams bytes cleanly OR returns short-lived presigned URL JSON when `?mode=presigned` with safe `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
- `DELETE /organizations/{org_id}/attachments/{attachment_id}` — Verifies `DELETE_ATTACHMENT` (or uploader self-delete policy for non-`VIEWER`), marks metadata `DELETED`, records `issue_history` + `audit_events`, and enqueues idempotent Celery `file_cleanup` task (handles missing S3 object gracefully).

### Modules B & C — Threaded Comments & `@Mentions`
- `GET /organizations/{org_id}/issues/{issue_id}/comments` — Existing pagination preserved; returns threaded comment fields (`parent_comment_id`, `thread_depth`, `is_deleted` tombstones when descendants exist, `mentions` metadata). Supports optional `?view=tree|flat` cleanly while keeping Stage 3 backwards-compatible response keys (`items`, `total`, `page`, `page_size`, `total_pages`).
- `POST /organizations/{org_id}/issues/{issue_id}/comments` — Accepts optional `parent_comment_id` and explicit/parsed `@mentions`; enforces `MAX_COMMENT_DEPTH`, parent visibility rules, validates & persists `comment_mentions`, writes transactional `notification_outbox` record (`COMMENT_REPLY`, `ISSUE_COMMENTED`, `ISSUE_MENTIONED`), commits, then dispatches Celery job & WS event.
- `PATCH /organizations/{org_id}/comments/{comment_id}` — Updates content/visibility (subject to existing rules & preventing visibility downgrade below replies/parent rules), reconciles `comment_mentions` (adds newly mentioned users without re-notifying existing mentions or removed mentions).
- `DELETE /organizations/{org_id}/comments/{comment_id}` — Soft delete; returns tombstone (`is_deleted=true, content="[Comment deleted]"`) when child replies exist, preserving thread structure.
- `GET /organizations/{org_id}/projects/{project_id}/mention-candidates?q=...` — Returns mentionable active project members/admins, stripping emails for `GUEST` users and excluding `GUEST` from referencing users outside the assigned project.

### Modules E & F — Notifications & Preferences
- `GET /organizations/{org_id}/notifications?unread_only=false&page=1&page_size=25` — Current user's org-scoped notifications only.
- `GET /organizations/{org_id}/notifications/unread-count` — Current user's unread count (`{"unread_count": N}`).
- `PATCH /organizations/{org_id}/notifications/{notification_id}/read` — Marks single notification read (`recipient_user_id == current_user.id`).
- `POST /organizations/{org_id}/notifications/mark-all-read` — Marks all unread notifications read for current user in `org_id`.
- `DELETE /organizations/{org_id}/notifications/{notification_id}` — Dismisses/deletes current user's notification (`recipient_user_id == current_user.id`).
- `GET /organizations/{org_id}/notification-preferences` & `PUT /organizations/{org_id}/notification-preferences` — Reads/updates per-user, per-org preferences (`in_app` & `email` toggles per event type).
- `WSS /api/v1/ws/subscribe?org_id=...&channel=user:me&token=...` — Authenticated live notification stream scoped strictly to JWT `sub` + `org_id`.

---

## 5. Worker, Transactional Outbox & Email Architecture

1. **Transactional Outbox Pattern (`notification_outbox`)**:
   - Inside the SAME PostgreSQL transaction as `assign_issue`, `change_status` / `move_issue`, or `add_comment` / `update_comment`, the service inserts `notification_outbox` with a deterministic `idempotency_key` (e.g., `comment:<comment_id>:mention:<user_id>` or `issue:<issue_id>:assign:<assignee_id>:v<version>`).
   - **After** `await db.commit()` succeeds, the API enqueues `process_outbox_event_task.delay(str(org_id), str(outbox_id))` on queue `notifications`.
   - If Redis or Celery is temporarily down during the request, the `notification_outbox` row remains `PENDING` in PostgreSQL and is picked up safely by an idempotent sweep task (`sweep_pending_outbox_task`) without silent loss.

2. **Celery Queues & Reliability (`backend/app/workers/celery_app.py`)**:
   - Queues: `notifications`, `email`, `file_cleanup`, `celery`.
   - All tasks run with `NullPool` + `set_tenant_context(session, org_id)` + `clear_tenant_context(session)` in `finally`.
   - Retries: `max_retries=5`, exponential backoff (`default_retry_delay=5`, `retry_backoff=True`, `retry_backoff_max=300`, `retry_jitter=True`), `soft_time_limit=30`, `time_limit=45`.
   - Dead-letter handling: On `MaxRetriesExceededError` or permanent failure, outbox/email status transitions to `'DEAD_LETTER'` with truncated safe `last_error` (zero credentials logged).

3. **Email Provider & Templates (`backend/app/integrations/email.py`)**:
   - `EmailBackend` Protocol with `SMTPEmailBackend` (`smtplib` SSL/STARTTLS executed cleanly off the FastAPI loop inside Celery workers) and `InMemoryEmailBackend` for deterministic tests.
   - Safe Jinja/HTML escaping (`html.escape`) for summaries/names, plain-text fallback, configurable `APP_BASE_URL`, `INTERNAL` comment content omitted from emails unless recipient passes `VIEW_INTERNAL_COMMENTS` (extra defense-in-depth: Guests are already blocked from `INTERNAL` notifications at creation time!).
   - Preferences evaluated **inside the worker immediately before delivery** (and documented: changing a preference before an already-queued email worker executes suppresses delivery by recording `SKIPPED_PREFERENCE`).

---

## 6. Security Design Highlights
- **Attachment Content Inspection:** Reject path traversal (`..`, `/`, `\`, null bytes), verify allowlisted extension AND inspect file header magic bytes (`%PDF`, PNG/JPEG/GIF/WEBP signatures, ZIP/OOXML, UTF-8 text check — rejecting executable MZ/ELF/Mach-O headers or mismatched binaries even if MIME header claims `image/png` or `text/plain`).
- **Private Bucket & Key Isolation:** Server generates `orgs/{org_id}/projects/{project_id}/issues/{issue_id}/{uuid4}{ext}` keys; never trusts client filename as key; MinIO stays private; downloads require org/project/issue authorization.
- **Guest & Tenant Isolation:**
  - `GUEST` cannot view/reply/mention on `INTERNAL` comments or receive `INTERNAL` WS/notification/email events.
  - `GUEST` cannot query org user directory via `@mention` autocomplete (restricted to assigned project members without email disclosure).
  - Notifications and preferences verify `recipient_user_id == current_user.id` AND `organization_id == org_ctx.organization.id` AND PostgreSQL RLS.

---

## 7. Phased Implementation Sequence (After Explicit Approval)
- **Stage 5A:** Config settings + extended `S3StorageBackend` & memory test adapter + Alembic `0007_stage5_collab_attachments` (with RLS for all new tables) + Attachment backend APIs/cleanup task + Frontend attachment panel & tests.
- **Stage 5B:** Threaded comments (`parent_comment_id`, `thread_depth`, tombstones) + `@mention` parser, project-scoped mention autocomplete API, persistence (`comment_mentions`), Guest/permission guards + Frontend threaded UI & `@mention` autocomplete + tests.
- **Stage 5C:** Celery multi-queue routing, retry/DLQ/outbox architecture, real-time `user:me` WS channel, Notification Center APIs & Notification Preferences APIs + worker/outbox tests.
- **Stage 5D:** Configurable SMTP provider + escaped responsive HTML/text email templates + email delivery worker (`email_delivery_logs`) + Frontend Notification Bell, Notification Center page & Notification Preferences page + frontend Vitest suite.
- **Stage 5E:** Full Stage 5 security review & tests (cross-tenant, Guest, forged mentions, traversal, worker duplicate/retry/DLQ, live MinIO upload/download/delete, RLS fail-closed on all new tables), full Stage 1–5 regression (`pytest`, `tsc --noEmit`, `vite build`, `vitest`), complete documentation set, and commit `feat(stage5): attachments collaboration notifications and workers`.

---

## 8. Risks & Mitigations

| Risk | Mitigation |
| :--- | :--- |
| **PostgreSQL RLS blocking Celery cross-record sweeps** | `sweep_pending_outbox_task` or cleanup tasks only run inside explicit tenant `organization_id` scopes via `set_tenant_context(session, org_id)`, or receive `(org_id, entity_id)` from the originating API transaction. |
| **DB commit succeeds but MinIO object upload or Redis broker fails** | Mark attachment `PENDING` first, upload to MinIO, then finalize `READY` (or mark `DELETED` and sweep abandoned `PENDING` objects via `file_cleanup`); notification outbox persists inside DB transaction and sweeps pending rows idempotently if Redis/Celery drops transiently. |
| **Deleting a parent comment breaks nested replies** | Soft-delete to tombstone (`is_deleted=True`, redacted body when children exist) instead of cascading deletion across child replies. |
| **`@username` collisions or Guest email leakage** | Resolve `@handle` (`email_localpart`) strictly within active project members and hide email addresses for `GUEST` actors (`email: null`). |
| **Memory overhead on 8 GB laptop** | Reuse existing single `celery_worker` container consuming queues `-Q celery,notifications,email,file_cleanup` (`concurrency=2`), without adding external brokers. |

---

*Audit complete. Awaiting your explicit approval to begin Stage 5A.*
