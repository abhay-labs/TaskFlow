# TaskFlow — Stage 5D Audit and Implementation Plan
## SMTP Email Delivery, Delivery Tracking & Notification Center UI

---

## 1. Initial Repository Audit Findings

- **Git Baseline:** Branch `main`, `HEAD = d49cd9f3a9a534cb6fe21ea854f569b5d46a586c` (Stage 5C + non-root Docker hardening `uid=10001`), clean working tree.
- **Database Baseline:** Alembic revision `0009_stage5c_notifications (head)` with 33 PostgreSQL RLS policies and `taskflow_app` (`NOBYPASSRLS`).
- **Reusable Existing Infrastructure:**
  - `app/integrations/email.py`: `EmailMessage`, `EmailDeliveryResult`, `SMTPEmailBackend`, `InMemoryEmailBackend`, `_DisabledEmailBackend`, and `get_email_backend_override()`. Note: `get_email_backend()` previously omitted `timeout=settings.EMAIL_CONNECTION_TIMEOUT`.
  - `app/integrations/email_templates.py`: Invitation HTML & plain-text templates (`render_invitation_email`) with full `html.escape` protection; notification templates do not yet exist.
  - `app/workers/celery_app.py`: Dedicated `email` queue already configured alongside `notifications`, `file_cleanup`, and `celery`.
  - `app/workers/tasks.py`: `taskflow.email.send_invitation` already uses the `email` queue; no notification email task or delivery log tracking exists yet.
  - `app/modules/notifications/`: Already provides `NotificationOutbox`, `Notification`, `NotificationPreference`, outbox batch processor (`outbox.py`), and REST inbox/preference routes (`router.py`, `service.py`, `schemas.py`).
  - `app/websocket/router.py`: `channel=user:me` already enforces strict server-side `org:{org_id}:user:{user_id}` binding and Redis Pub/Sub `NOTIFICATION_CREATED` delivery.
  - `frontend/src/components/layout/AppShell.tsx`, `src/routes/AppRoutes.tsx`, `src/hooks/useProjectWebSocket.ts`: Clean React + Tailwind + TanStack Query + Lucide shell ready for a header notification bell, `/notifications`, and `/settings/notifications` without duplicate WebSocket connections.

---

## 2. Gaps & Required Stage 5D Changes

1. **Configuration Extensions (`app/core/config.py`, `.env.example`):** Add `EMAIL_FROM_NAME`, `EMAIL_FROM_ADDRESS`, `EMAIL_REPLY_TO`, `EMAIL_NOTIFICATIONS_ENABLED` (default `false`), `EMAIL_CONNECTION_TIMEOUT` (default `15`), `EMAIL_MAX_RETRIES` (default `5`) with startup bounds validation and safe blank placeholders in `.env.example`.
2. **Email Delivery Log Table & RLS (`0010_stage5d_email_delivery_logs.py`):** Create tenant-scoped `public.email_delivery_logs` with `PENDING`/`PROCESSING`/`SENT`/`FAILED`/`DEAD_LETTER`, `UNIQUE (notification_id)`, `UNIQUE (idempotency_key)`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, and least-privilege `taskflow_app` grants.
3. **Notification Email Templates (`app/integrations/email_templates.py`):** Add escaped HTML & plain-text renderers for all 8 Stage 5C notification event types with deep links, preference footer, zero internal bodies in external copy, and zero private emails of third parties.
4. **Transactional Outbox -> Email Queue Pipeline (`outbox.py`, `tasks.py`):** Schedule `taskflow.email.send_notification` via `email_delivery_logs` when a user's `email_enabled` and per-event `email` preferences allow it. Isolate email failures from in-app notifications, revalidate tenant/member/role/`INTERNAL` visibility at send time, apply bounded retries with exponential backoff + jitter, and dead-letter exhausted attempts. Also support email-only delivery when a user disables in-app for an event while keeping email enabled? *(Preserves Stage 5C in-app delivery cleanly: creates `email_delivery_logs` independently per preference eligibility.)*
5. **Frontend Notification Center UI (`frontend/src/...`):** Add `NotificationBell` (unread badge capped at `99+`, dropdown, quick actions, safe navigation), `/notifications` full paginated/filtered Notification Center page, `/settings/notifications` preferences UI, and single shared `user:me` WebSocket context with reconnect reconciliation and deduplication.

---

## 3. Security & Privacy Controls

- **Fail-Closed SMTP Credentials:** Blank password in `.env.example`; never returned in HTTP responses, logs, delivery records, or frontend code; non-local SMTP without password reports `SKIPPED_UNCONFIGURED` rather than fake `SENT`.
- **Guest & `INTERNAL` Comment Isolation:** Guests and users lacking `VIEW_INTERNAL_COMMENTS` never receive `INTERNAL` email logs or emails; templates omit raw comment text.
- **Database Isolation:** `email_delivery_logs` enforces `ENABLE` + `FORCE ROW LEVEL SECURITY` using `NULLIF(current_setting('app.current_org_id', true), '')::uuid` with zero custom-GUC bypasses. For periodic cross-tenant recovery, migration `0011_stage5d_email_reliability` mirrors Stage 5C cleanly: `public.tf_worker_pending_email_logs_orgs(TIMESTAMPTZ)` is owned by non-login `taskflow_rls_fn`, uses fixed `search_path = pg_catalog, public` and static SQL returning only minimal `organization_id` UUIDs, has `EXECUTE` revoked from `PUBLIC` and `taskflow_app`, and is granted exclusively to `taskflow_superadmin` (with zero direct table privileges on `email_delivery_logs` for `taskflow_superadmin`), while all per-org email processing uses `taskflow_app` (`NOBYPASSRLS`) + `SET LOCAL app.current_org_id`.
- **Reliability Hardening Architecture (`0011_stage5d_email_reliability`):**
  - `email_delivery_logs` includes `locked_at` and `available_at` (`TIMESTAMPTZ`, UTC-aware) with poll/lease indexes (`ix_email_delivery_logs_poll`, `ix_email_delivery_logs_processing_lock`, `ix_email_delivery_logs_org_poll`).
  - `execute_notification_email_delivery` acquires `SELECT ... FOR UPDATE`, rejects unexpired `PROCESSING` leases (`SKIPPED_IN_FLIGHT`), rejects `SENT` (`SKIPPED_DUPLICATE`), atomically commits `status = 'PROCESSING'` and `locked_at` before calling SMTP outside DB locks, clears `locked_at` in Transaction 2, classifies permanent 5xx/address/auth errors directly into `DEAD_LETTER` vs. transient 4xx/timeout/network errors into bounded retries (`FAILED` with backoff `available_at`), and relies on Celery `recover-email-delivery-logs-every-60s` (`taskflow.email.recover_pending`) to recover stranded `PENDING`, due `FAILED`, and expired `PROCESSING` leases while never automatically recovering `DEAD_LETTER` or running when email notifications are disabled.
  - **Delivery Guarantee:** At-least-once delivery for accepted SMTP messages whose final DB `SENT` commit is interrupted by worker/DB crash; relays such as Gmail do not provide exactly-once guarantees on custom `X-*` headers.
- **UI Authorization:** Header bell, `/notifications`, `/settings/notifications`, and WebSocket `user:me` only read/mutate the authenticated JWT user's own notifications and preferences in the active organization.

---

## 4. Test & Verification Plan

- Backend unit & PostgreSQL/Redis integration tests (`test_stage5d_email_notifications.py`): SMTP config validation, disabled mode, mocked local SMTP server success, auth failure, timeout, retry/backoff/jitter, max-retry dead-letter, idempotency on duplicate execution, preference gating (global + per-event, email-only vs in-app-only preservation), self/removed/deactivated/guest/INTERNAL protections, email failure isolation from in-app notifications, RLS & cross-tenant/cross-user API denial.
- Frontend Vitest + Testing Library suite (`stage5d.test.tsx`): Bell badge & `99+` cap, dropdown open/close, mark read & mark all read, `/notifications` filtering & pagination, live `user:me` WebSocket deduplication & reconnect sync, `/settings/notifications` load/save/error states.
- Full Stage 1–5D backend + frontend regression, `tsc`, `vite build`, Alembic downgrade/upgrade, RLS check, Docker runtime check, `git diff --check`, and secret scan.
