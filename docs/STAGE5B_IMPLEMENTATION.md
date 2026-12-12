# TaskFlow — Stage 5B Implementation Documentation
## Threaded Comments, Tombstones, WebSocket Sync & Secure `@Mentions`

---

## 1. Scope Implemented

Stage 5B extends TaskFlow's collaboration engine on top of Stages 1–5A while leaving Stage 5C–5E (notifications, outbox, preferences, email delivery) unstarted:

1. **Threaded Comments (`app/modules/comments/models.py`, `service.py`, `schemas.py`):**
   - Server-calculated hierarchy (`parent_comment_id`, `thread_depth` `0..4`).
   - Client depth fields rejected via `ConfigDict(extra="forbid")`.
   - Maximum depth `4` enforced server-side (`max_comment_depth_exceeded`) and at PostgreSQL (`ck_issue_comments_depth_bounds`).
   - Strict same-issue, same-project, same-organization validation (`invalid_parent_comment` / `parent_comment_not_found`) with transactional `SELECT ... FOR SHARE` (`with_for_update(read=True)`) on PostgreSQL.
   - Root-thread pagination (`page`, `page_size`) returning full chronological nested `replies` trees and `total_comments`.
2. **Visibility & Guest Isolation:**
   - Replies inherit parent comment visibility (`INTERNAL` vs `EXTERNAL`); explicit downgrade attempts fail with `400 reply_visibility_mismatch`.
   - Reply visibility is locked on edit (`reply_visibility_locked`) and parent visibility cannot change once replies exist (`comment_has_replies`).
   - `GUEST` users cannot query `INTERNAL` threads/replies (`GET .../comments` or `GET .../comments/{id}`), cannot reply to `INTERNAL` comments (`403 guest_internal_comments_denied`), and cannot post or escalate visibility to `INTERNAL`.
3. **Tombstone Deletion:**
   - `DELETE /organizations/{org_id}/comments/{comment_id}` marks `is_deleted = true`, sets `deleted_at`/`deleted_by_id`, scrubs `content` to `"[Comment deleted]"`, deletes associated `comment_mentions` rows, and preserves nested replies intact.
   - Replying to a deleted tombstone is rejected (`400 parent_comment_deleted`).
4. **Secure Project-Scoped `@Mentions` (`app/modules/comments/mentions.py`):**
   - Canonical identity is `User.id` (`UUID`); emails are never used as trusted mention identifiers.
   - `GET /organizations/{org_id}/projects/{project_id}/mentions/candidates?q=...&visibility=...` requires `ProjectPermission.ADD_COMMENT`, enforces Redis rate limiting (`60/min`), excludes suspended (`is_active = false`), non-project, cross-organization, and `INTERNAL`-ineligible (`GUEST`) users.
   - Duplicate full names and duplicate email local-parts are disambiguated using project role, job title, and (for non-guest callers only) email; `GUEST` callers match display names only and never receive user email addresses or `INTERNAL` candidates.
   - Mention targets submitted in `POST .../comments` or `PATCH .../comments/{id}` are re-verified server-side and persisted in `public.comment_mentions`.
5. **Real-Time WebSocket Events (`app/websocket/*`):**
   - Publishes `COMMENT_CREATED`, `COMMENT_REPLIED`, `COMMENT_UPDATED`, `COMMENT_DELETED`, and `COMMENT_MENTIONED` via Redis Pub/Sub (`taskflow:ws:events`).
   - Payloads exclude emails and deleted original text; `ConnectionManager.broadcast_room` drops `INTERNAL` frames from all `GUEST` connections.
6. **Frontend (`frontend/src/features/issues/CommentThreadSection.tsx`, `IssueDetailPage.tsx`, `stage5b-api.ts`):**
   - Recursive nested thread tree, reply button with inherited visibility badge, expand/collapse replies, deleted tombstone cards, `@mention` composer autocomplete + badge highlighting, root thread pagination, and live WebSocket invalidation.

---

## 2. Database Migration & PostgreSQL RLS (`0008_stage5b_comments_mentions`)

- **`issue_comments`:** Added `parent_comment_id` (`FK -> issue_comments.id ON DELETE RESTRICT`), `thread_depth` (`INTEGER NOT NULL DEFAULT 0`), `ck_issue_comments_depth_bounds`, `ck_issue_comments_no_self_parent`, `ck_issue_comments_depth_parent_consistency`, and indexes (`ix_issue_comments_parent_comment_id`, `ix_issue_comments_issue_parent_created`). Existing Stage 3/4 comments backfill cleanly at depth `0`.
- **`comment_mentions`:** Created tenant-scoped mention join table with `UNIQUE (comment_id, mentioned_user_id)`, `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, fail-closed `tenant_isolation` policy (`organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid`), and strict `SELECT, INSERT, UPDATE, DELETE` grants solely to `taskflow_app` (`NOBYPASSRLS`).
