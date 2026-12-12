# TaskFlow — Stage 5C Implementation Summary
## Notification Backend, Transactional Outbox, Celery `notifications` Queue & `user:me` WebSocket

---

## 1. Delivered Components (Stage 5C Only)

- **Database & RLS (`backend/alembic/versions/0009_stage5c_notification_backend.py`):**
  - Created `notification_outbox`, `notifications`, and `notification_preferences` with unique idempotency constraints, fail-closed `ENABLE` + `FORCE ROW LEVEL SECURITY` policies, least-privilege `taskflow_app` grants, and `public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ)`.
- **Outbox & Notification Generation (`backend/app/modules/notifications/{models,outbox,service,router,schemas}.py`):**
  - Centralized 8-event catalogue (`ISSUE_ASSIGNED`, `ISSUE_MENTIONED`, `COMMENT_MENTIONED`, `COMMENT_REPLIED`, `COMMENT_CREATED`, `ISSUE_STATUS_CHANGED`, `ISSUE_PRIORITY_CHANGED`, `ISSUE_DUE_DATE_CHANGED`) wired into `IssueService`, `BoardService.move_issue`, and `CommentService`.
  - Bounded `FOR UPDATE SKIP LOCKED` processing, stale `PROCESSING` recovery, exponential retry backoff with jitter, dead-letter handling, actor self-suppression, member/guest eligibility verification, and preference filtering.
- **Celery Workers (`backend/app/workers/{celery_app,tasks}.py`, `docker-compose.yml`):**
  - Added `notifications` queue routing and 30s Celery Beat sweep alongside existing `email` and `file_cleanup` queues inside the single lightweight worker container.
- **User-Scoped WebSocket (`backend/app/websocket/{router,manager,publisher}.py`):**
  - Added `channel=user:me` bound strictly to authenticated JWT `user.id` in `org:{org_id}:user:{user.id}`, delivering minimal `NOTIFICATION_CREATED` payloads via Redis Pub/Sub without email leakage or cross-user broadcast.
- **REST APIs (`/api/v1/organizations/{org_id}/...`):**
  - `GET /notifications`
  - `GET /notifications/unread-count`
  - `PATCH /notifications/{notification_id}/read`
  - `POST /notifications/read-batch`
  - `GET /notification-preferences`
  - `PUT /notification-preferences`

## 2. Out-of-Scope Boundaries Respected

- Stage 5D (SMTP notification delivery worker, email templates, Notification Center Bell UI, browser notifications) and Stage 5E were not started.
- Existing Stage 5A (`attachments`, `file_cleanup`) and Stage 5B (`issue_comments`, `comment_mentions`, project WebSockets) remain intact.

## 3. Known Limitations

- Notification delivery relies on REST API + `user:me` WebSocket only; frontend Notification Center Bell UI and outbound notification emails belong to Stage 5D.
- Outbox event processing requires PostgreSQL + Redis + Celery Beat active (`taskflow_celery_worker` with `--beat`) for automatic 30s sweep recovery.
