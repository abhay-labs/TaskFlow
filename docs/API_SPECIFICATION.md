# TaskFlow — API Architecture

- **Protocol & Versioning:** REST/JSON over HTTPS (`/api/v1/*`), OpenAPI 3.1 + Swagger UI (`/docs`), WebSockets (`/api/v1/ws/*`), Prometheus metrics (`/metrics`), Health probes (`/health/live`, `/health/ready`).
- **Standard Error Envelope:** `{"error": {"code": "...", "message": "...", "request_id": "...", "details": ...}}` across domain, validation (`422`), conflict (`409`), auth (`401`/`403`), and rate-limit (`429`) errors.
- **Warning Metadata Contract (ADR-005):** Mutating board endpoints return optional `"warnings": [{"code": "WIP_LIMIT_EXCEEDED", "column_id": "...", "current_count": 5, "wip_limit": 4}]` without blocking transitions.

## Endpoint Groups
1. **Authentication, Sessions & Users (`/api/v1/auth/*`, `/api/v1/users/*`) — Live in Stage 2:**
   - `POST /auth/register`, `POST /auth/login` (Argon2id + Redis rate limiting + HttpOnly `taskflow_refresh_token` + `taskflow_csrf`), `POST /auth/refresh` (rotation + reuse family revocation + double-submit `X-CSRF-Token`), `POST /auth/logout` (JTI blocklist + family revocation).
   - `POST /auth/change-password`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `GET /auth/sessions`, `DELETE /auth/sessions/{session_id}`, `GET /auth/oidc/providers`.
   - `GET/PATCH /users/me`, `GET /users/me/memberships`, `GET /users/me/projects`, `GET /users` (Super Admin search & pagination), `GET /users/{user_id}`, `PATCH /users/{user_id}/status` (Super Admin activation/deactivation).
2. **Organizations, Teams, Permissions & Audit (`/api/v1/organizations/*`, `/api/v1/invitations/*`) — Live in Stage 2:**
   - `POST /organizations` (Super Admin only), `GET /organizations`, `GET/PATCH /organizations/{org_id}`, `PATCH /organizations/{org_id}/status` (`ACTIVE`/`SUSPENDED`), `GET/PATCH /organizations/{org_id}/settings`.
   - `GET/POST/PATCH/DELETE /organizations/{org_id}/members`, `POST /organizations/{org_id}/transfer-ownership`.
   - `GET/POST/DELETE /organizations/{org_id}/invitations`, `POST /invitations/organizations/{token}/accept` (dispatches async invitation email via Celery `email` queue from `TaskFlow <abhayjaiswal919@gmail.com>`).
   - `GET/POST/GET-detail/PATCH/DELETE /organizations/{org_id}/teams` and `POST/DELETE /organizations/{org_id}/teams/{team_id}/members`.
   - `GET /organizations/{org_id}/permissions` (live RBAC matrix) & `GET /organizations/{org_id}/audit-logs` (append-only, paginated).
3. **Projects, Issues, Metadata & External Guest Access (Live in Stage 3):**
   - Projects & Members: `POST/GET /organizations/{org_id}/projects`, `GET/PATCH /organizations/{org_id}/projects/{project_id}`, `POST .../archive`, `POST .../restore`, `GET .../statistics`, `GET/POST/PATCH/DELETE .../members`, `GET/POST/DELETE .../invitations`, `GET/POST /invitations/projects/{token}/{preview,accept,accept-register}`, `GET .../internal-comments-access`, `GET .../attachments/access`.
   - Labels & Components: `GET/POST/PATCH/DELETE /organizations/{org_id}/projects/{project_id}/labels` & `/components`.
   - Custom Fields: `GET/POST/PATCH/DELETE /organizations/{org_id}/projects/{project_id}/custom-fields` and `GET/PUT /organizations/{org_id}/issues/{issue_id}/custom-fields`.
   - Issues, Links, Comments, History & Search: `GET /users/me/issues`, `POST/GET /organizations/{org_id}/projects/{project_id}/issues`, `GET /organizations/{org_id}/projects/{project_id}/search`, `GET/PATCH /organizations/{org_id}/issues/{issue_id}`, `GET /organizations/{org_id}/issues/key/{issue_key}`, `POST .../{archive,restore}`, `PATCH .../{assignee,status}`, `GET/POST/DELETE .../links`, `GET/POST .../comments`, `PATCH/DELETE /organizations/{org_id}/comments/{comment_id}`, `GET .../history`. *(See `STAGE3_API_DOCUMENTATION.md`.)*
   - Stage 5+ Planned: MinIO binary attachment uploads, notification center, `@mentions`, burndown/velocity charts, and automation rules.
4. **Workflows, Boards, Scrum Sprints & Real-Time Sync (Live in Stage 4 — see `STAGE4_API_DOCUMENTATION.md`):**
   - Workflows: `GET/POST /organizations/{org_id}/projects/{project_id}/workflows`, `GET/PATCH/archive .../workflows/{workflow_id}`, `statuses` CRUD, `transitions` CRUD, `GET /organizations/{org_id}/issues/{issue_id}/transitions`.
   - Boards & Ordering: `GET/POST /organizations/{org_id}/projects/{project_id}/boards`, `GET/PATCH/archive/restore /organizations/{org_id}/boards/{board_id}`, `GET .../boards/{board_id}/view`, `POST .../move-issue`, `POST .../backlog/reorder`, `columns` CRUD/reorder, `PRIVATE` board `members`.
   - Scrum Sprints & Backlog: `GET /organizations/{org_id}/boards/{board_id}/backlog`, `POST .../sprints`, `POST .../sprints/allocate`, `PATCH/start/complete/cancel/statistics /organizations/{org_id}/sprints/{sprint_id}`.
5. **WebSocket Endpoints:**
   - `WSS /api/v1/ws/subscribe?org_id=...&channel=...&token=...` (Updated in Stage 4 with `board:<uuid>` visibility/membership ACLs, Redis Pub/Sub `taskflow:ws:events`, ping/pong heartbeat, and server-side `GUEST` filtering of `INTERNAL` visibility events)
6. **Issue Attachments & Private Object Storage (Live in Stage 5A — see `ATTACHMENT_STORAGE_DESIGN.md`):**
   - `POST /organizations/{org_id}/issues/{issue_id}/attachments` (multipart upload validated via magic bytes, allowlisted extensions/MIME, filename sanitization, max size, and Redis per-user upload rate limit)
   - `GET /organizations/{org_id}/issues/{issue_id}/attachments` (authorized project attachment list with `can_delete` & guest email redaction)
   - `GET /organizations/{org_id}/attachments/{attachment_id}/presigned-url` (short-lived S3/MinIO presigned URL issued post-authorization)
   - `GET /organizations/{org_id}/attachments/{attachment_id}/download?mode=stream|presigned` (authorized stream with `nosniff` + `Content-Disposition: attachment`, or presigned JSON)
   - `DELETE /organizations/{org_id}/attachments/{attachment_id}` (role/ownership check, soft-delete + history/audit event + async Celery `file_cleanup` purge)
7. **Threaded Comments & Project-Scoped `@Mentions` (Live in Stage 5B — see `STAGE5B_IMPLEMENTATION.md`):**
   - `GET /organizations/{org_id}/projects/{project_id}/mentions/candidates?q=...&visibility=EXTERNAL|INTERNAL&limit=10` (requires `ADD_COMMENT`, Redis rate-limited, excludes suspended/non-project/cross-org/visibility-ineligible accounts, handles duplicate names & redacts private emails from `GUEST` callers)
   - `GET /organizations/{org_id}/issues/{issue_id}/comments?page=1&page_size=25` (paginated root threads with nested chronological `replies` up to depth `4`, `[Comment deleted]` tombstones, validated `mentions`, and strict `GUEST` exclusion of `INTERNAL` threads/tombstones)
   - `GET /organizations/{org_id}/comments/{comment_id}` (single comment/tombstone fetch obeying `INTERNAL` guest boundary and scrubbing deleted content)
   - `POST /organizations/{org_id}/issues/{issue_id}/comments` (supports optional `parent_comment_id` and `mention_user_ids`; server computes `thread_depth`, locks reply visibility to parent, rejects depth > 4 & cross-boundary parents, persists `comment_mentions`, publishes `COMMENT_CREATED` / `COMMENT_REPLIED` / `COMMENT_MENTIONED`)
   - `PATCH /organizations/{org_id}/comments/{comment_id}` (edits content & syncs validated `mention_user_ids`; locks reply/replied-parent visibility; publishes `COMMENT_UPDATED` / `COMMENT_MENTIONED`)
   - `DELETE /organizations/{org_id}/comments/{comment_id}` (author/moderator only; scrubs text to `[Comment deleted]`, clears `comment_mentions`, preserves child replies, publishes `COMMENT_DELETED`)
8. **Notifications & Preferences Backend (Live in Stage 5C — see `NOTIFICATION_ARCHITECTURE.md`):**
   - `GET /organizations/{org_id}/notifications?is_read=...&event_type=...&page=1&page_size=25` (authenticated user's org-scoped notifications with unread count & pagination)
   - `GET /organizations/{org_id}/notifications/unread-count`
   - `PATCH /organizations/{org_id}/notifications/{notification_id}/read` (owner check + idempotent `read_at`)
   - `POST /organizations/{org_id}/notifications/read-batch` (bounded `notification_ids` list up to 100 or `mark_all: true`)
   - `GET /organizations/{org_id}/notification-preferences` & `PUT /organizations/{org_id}/notification-preferences` (authenticated user's event/channel preferences with safe enabled defaults)
   - `GET /organizations/{org_id}/email-delivery-logs` (Stage 5D: `VIEW_AUDIT_LOGS` admin-only delivery status & attempts log; omits private recipient email addresses and raw message bodies)
