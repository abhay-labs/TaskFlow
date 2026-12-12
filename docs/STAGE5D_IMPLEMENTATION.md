# TaskFlow — Stage 5D Implementation Documentation
## SMTP Notification Email Delivery & Notification Center UI

---

## 1. Environment Configuration & Gmail App Password Setup

Configure SMTP settings exclusively in untracked `.env` / `.env.development` files (blank placeholders are provided in `.env.example`):

| Variable | Default / Example | Notes |
| :--- | :--- | :--- |
| `EMAIL_BACKEND` | `smtp` | Supports `smtp`, `memory` (tests), `disabled` |
| `SMTP_HOST` | `smtp.gmail.com` | STARTTLS host |
| `SMTP_PORT` | `587` | Validated `1..65535` |
| `SMTP_USERNAME` | `abhayjaiswal919@gmail.com` | Gmail account |
| `SMTP_PASSWORD` | *(blank in VCS)* | 16-char Gmail App Password (never normal account password) |
| `SMTP_USE_TLS` | `true` | Enables STARTTLS before auth |
| `EMAIL_FROM_NAME` | `TaskFlow` | Falls back to `SMTP_FROM_NAME` |
| `EMAIL_FROM_ADDRESS` | `abhayjaiswal919@gmail.com` | Falls back to `SMTP_FROM_EMAIL` |
| `EMAIL_REPLY_TO` | `abhayjaiswal919@gmail.com` | Falls back to `SMTP_REPLY_TO` |
| `EMAIL_NOTIFICATIONS_ENABLED` | `false` | Safe opt-in; keeps in-app notifications working even when `false` |
| `EMAIL_CONNECTION_TIMEOUT` | `15` | Socket timeout in seconds (`1..120`) |
| `EMAIL_MAX_RETRIES` | `5` | Bounded attempts (`1..20`) before `DEAD_LETTER` |
| `EMAIL_PROCESSING_LEASE_SECONDS` | `120` | In-flight `PROCESSING` lease TTL (`60..3600`s, `> EMAIL_CONNECTION_TIMEOUT`) before recovery |

### Gmail App Password Setup Steps
1. Enable 2-Step Verification on the sender Google account (`abhayjaiswal919@gmail.com`).
2. Generate a dedicated App Password under Google Account Security -> App Passwords.
3. Place the generated App Password into untracked `.env` / `.env.development` as `SMTP_PASSWORD=...` and set `EMAIL_NOTIFICATIONS_ENABLED=true`. Never store App Passwords in source files, `.env.example`, Git, or frontend bundles.

---

## 2. Outbound Email Templates & Celery Pipeline

- **Templates (`backend/app/integrations/email_templates.py`):**
  - `render_notification_email(...)` produces responsive HTML + plain-text emails for all 8 notification event types (`ISSUE_ASSIGNED`, `ISSUE_MENTIONED`, `COMMENT_MENTIONED`, `COMMENT_REPLIED`, `COMMENT_CREATED`, `ISSUE_STATUS_CHANGED`, `ISSUE_PRIORITY_CHANGED`, `ISSUE_DUE_DATE_CHANGED`) with `html.escape`, deep issue CTA links (`/projects/{project_id}/issues/{issue_id}`), and preference footer links (`/settings/notifications`).
  - Raw `INTERNAL` comment bodies and third-party email addresses are omitted cleanly.
- **Outbox Integration & Delivery Logs (`outbox.py`, `models.py`, `0010_stage5d_email_delivery_logs.py`, `0011_stage5d_email_reliability.py`):**
  - `_materialize_outbox_event` evaluates `in_app` and `email` preferences independently. In-app failures or disabled `in_app` channels never block `email` scheduling when `email` is enabled, and SMTP failures never roll back committed in-app notifications.
  - `public.email_delivery_logs` tracks `PENDING -> PROCESSING -> SENT | FAILED -> DEAD_LETTER` with UTC `available_at` and `locked_at` under `ENABLE` + `FORCE ROW LEVEL SECURITY` (`taskflow_app` `NOBYPASSRLS`), `UNIQUE (idempotency_key)`, and `UNIQUE (notification_id)`.
- **Lease Lifecycle & Concurrency Protection (`tasks.py` -> `execute_notification_email_delivery`):**
  - Acquires `SELECT ... FOR UPDATE`, returns `SKIPPED_DUPLICATE` for `SENT`, returns `SKIPPED_IN_FLIGHT` when `status == 'PROCESSING'` holds an unexpired `locked_at` lease (`>= now - EMAIL_PROCESSING_LEASE_SECONDS`), and recovers expired leases (`locked_at < cutoff` or `NULL`) up to `EMAIL_MAX_RETRIES`.
  - Revalidates active user, `Organization.status == 'ACTIVE'`, `OrganizationMembership`, `Project`, `Issue`, `IssueComment`, `VIEW_INTERNAL_COMMENTS`, valid recipient email format, and preferences right before committing `status = 'PROCESSING'`, `locked_at = now`, and `attempts += 1` **before** SMTP network I/O (never holding DB locks across SMTP calls), then clears `locked_at` in Transaction 2.
- **SMTP Error Classification & Database Startup Retries (`email.py` -> `classify_smtp_exception`, `tasks.py` -> `send_notification_email_task`):**
  - Permanent failures (`SMTPAuthenticationError`, 5xx `SMTPRecipientsRefused` / `SMTPSenderRefused` / `SMTPDataError` / `SMTPConnectError`, `SMTPNotSupportedError`, invalid recipient address) transition directly to `DEAD_LETTER` with sanitized `last_error_code` values (`smtp_auth_failed`, `smtp_recipient_rejected_5xx`, `smtp_permanent_5xx`, `invalid_recipient_address`).
  - Temporary failures (`SMTPServerDisconnected`, 4xx `SMTPRecipientsRefused`/`SMTPDataError`/`SMTPSenderRefused`, `TimeoutError`, transient `OSError`/`ConnectionError`) record `FAILED`, set `available_at` with bounded exponential backoff + jitter (`min(600, 10 * 2**(attempt-1) + jitter)`), and retry via Celery up to `EMAIL_MAX_RETRIES`.
  - Transient DB startup errors (`OperationalError`, `SQLAlchemyTimeoutError`, `InterfaceError`, `ConnectionError`, `OSError`, `TimeoutError`) inside `send_notification_email_task` retry boundedly (`EMAIL_MAX_RETRIES - 1`), while permanent `ValueError`/programming errors are never retried blindly. Retry exhaustion logs a sanitized error with `delivery_log_id` and error class only (never credentials or bodies).
- **Periodic Recovery Beat Task & Least-Privilege Security Model (`celery_app.py`, `tasks.py`, `0011_stage5d_email_reliability.py`):**
  - Beat schedule `recover-email-delivery-logs-every-60s` runs `taskflow.email.recover_pending` on the `email` queue. When email notifications are enabled, `execute_email_delivery_recovery_sweep` queries `public.tf_worker_pending_email_logs_orgs(:cutoff)` (owned by non-login `taskflow_rls_fn`, `SECURITY DEFINER`, fixed `search_path = pg_catalog, public`, zero dynamic SQL, `EXECUTE` granted only to `taskflow_superadmin`) via an isolated `SUPERADMIN_DATABASE_URL` `NullPool` session that is closed before processing each discovered org in bounded batches (`batch_size=25`) under `taskflow_app` + `SET LOCAL app.current_org_id`. `DEAD_LETTER` and `SENT` rows are never re-queued.
- **At-Least-Once Delivery Limitation:**
  - Because external SMTP relays (such as Gmail) do not deduplicate messages using `X-TaskFlow-Idempotency-Key`, if an SMTP server accepts a message (`250 OK`) and the worker or database fails before committing `SENT`, a subsequent expired-lease recovery retry will re-transmit the email (**at-least-once**, not guaranteed exactly-once).

---

## 3. Notification Center Frontend

- **Global Shared `user:me` WebSocket Context (`NotificationCenterContext.tsx`):**
  - Single WebSocket subscription inside `AppShell` (`channel=user:me`) updating `unread_count` and cached notifications live, deduplicating by `event_id` and `notification_id`, and reconciling with backend APIs upon WebSocket reconnect or org switch.
- **Logout Cache Cleanup & Safe Bell Error Handling:**
  - `AuthContext.logout()` (and 401 session invalidation) calls `queryClient.clear()` so cached notifications/preferences cannot carry across logins in the same browser session.
  - `NotificationBell` keeps its dropdown open with the visible error banner (`Unable to mark notification as read.`) and suppresses navigation if `markAsRead` fails.
- **Notification Bell (`components/layout/NotificationBell.tsx`):**
  - Integrated into authenticated `AppShell` header; hides badge when `0`, caps badge at `99+`, opens accessible inbox dropdown with recent items, per-item mark read, mark all read, safe issue navigation, loading/error retry states, and `/notifications` + `/settings/notifications` links.
- **Full Notification Center (`/notifications`) & Preferences (`/settings/notifications`):**
  - `NotificationsPage.tsx`: Filter tabs (`All`, `Unread`, `Read`), 8-category selector, pagination (`page_size=10`), empty/loading/error states.
  - `NotificationPreferencesPage.tsx`: Global `in_app_enabled` and `email_enabled` toggles plus 8x2 per-event channel matrix synced via `GET`/`PUT /organizations/{org_id}/notification-preferences`.
