# TaskFlow — Stage 5B Audit & Implementation Plan
## Threaded Comments, Tombstones, WebSocket Sync & Secure `@Mentions`

**Scope:** Stage 5B ONLY (excludes Stage 5C notifications/outbox/preferences, Stage 5D email delivery/bell UI, and Stage 5E release verification).

---

## 1. Repository & Baseline Verification (Phase 0 Audit)

| Check | Verified Finding |
| :--- | :--- |
| **Workspace** | `E:\taskflow\` (`E:\stratum\` untouched) |
| **Git State** | Branch `main`, commit `14e7ef78787c9f87af559a1d6d987c13b78ddda3` (Stage 5A), clean working tree |
| **Alembic Head** | `0007_stage5a_attachments` |
| **RLS Baseline** | 29 fail-closed PostgreSQL policies across tenant tables (`ENABLE` + `FORCE ROW LEVEL SECURITY`, `taskflow_app` `NOBYPASSRLS`) |

---

## 2. Existing Comment & Realtime Architecture Findings

1. **Models & Schema (`backend/app/modules/comments/models.py`, migration `0005`):**
   - `issue_comments` already stores `id`, `organization_id`, `project_id`, `issue_id`, `author_id`, `content`, `visibility` (`'INTERNAL' | 'EXTERNAL'`), `is_edited`, `edited_at`, `is_deleted`, `deleted_at`, `deleted_by_id`, `created_at`, `updated_at`.
   - Missing for Stage 5B: `parent_comment_id`, `thread_depth`, parent-child integrity constraints, and `comment_mentions` persistence table.
2. **Comment Service & API (`backend/app/modules/comments/{service,router,schemas}.py`):**
   - Currently supports flat `GET /organizations/{org_id}/issues/{issue_id}/comments`, `POST .../comments`, `PATCH /organizations/{org_id}/comments/{comment_id}`, and `DELETE /organizations/{org_id}/comments/{comment_id}`.
   - Currently filters `IssueComment.is_deleted.is_(False)` in `list_comments`, hiding deleted comments completely instead of rendering safe tombstones with attached replies preserved.
   - Server-side guest exclusion already filters `IssueComment.visibility == "EXTERNAL"` when `VIEW_INTERNAL_COMMENTS` is absent.
3. **User Identity (`backend/app/modules/auth/models.py`):**
   - `User` stores `email`, `full_name`, `job_title`, `is_active`, `is_superadmin` — **there is no username column**.
   - Therefore `@mentions` MUST resolve through canonical `user_id` (`UUID`) paired with full-name / role disambiguation and strict guest email redaction.
4. **WebSockets & Redis Pub/Sub (`backend/app/websocket/{manager,publisher,router}.py`):**
   - `/api/v1/ws/subscribe` verifies JWT, `jti`/`sid` revocation, session revocation, org membership, and project/board ACLs, registering `(ws, role)` per room (`org:{org_id}:project:{project_id}`).
   - `ConnectionManager.broadcast_room` drops `visibility == "INTERNAL"` events from `GUEST` sockets server-side.
   - Currently only `COMMENT_CREATED` is published on comment creation; `COMMENT_REPLIED`, `COMMENT_UPDATED`, `COMMENT_DELETED`, and `COMMENT_MENTIONED` are missing.
5. **Frontend (`frontend/src/features/issues/IssueDetailPage.tsx`, `src/tests/stage3.test.tsx`):**
   - Renders a flat comment list inside `IssueDetailPage.tsx`.
   - `stage3.test.tsx` asserts `stage3Api.createComment("org-1", "iss-1", { content: "Confirmed on staging", visibility: "EXTERNAL" })`; top-level posts without mentions must preserve that clean minimal payload structure.

---

## 3. Exact Files to Modify & Create

### Modified Files
- `backend/app/modules/comments/models.py` — Add `parent_comment_id`, `thread_depth`, constraints/indexes, and `CommentMention` model.
- `backend/app/modules/comments/schemas.py` — Add threaded fields (`parent_comment_id`, `thread_depth`, `is_deleted`, `mentions`, `replies`), `CommentMentionRead`, `MentionCandidateRead`, and `mention_user_ids`.
- `backend/app/modules/comments/service.py` — Enforce depth (`0..4`), cross-issue/project/org & cycle guards, parent visibility inheritance, soft-delete content scrubbing + tombstone serialization, paginated root-thread tree loading, mention validation/sync, and WS event publication.
- `backend/app/modules/comments/router.py` — Add `GET /organizations/{org_id}/projects/{project_id}/mentions/candidates` autocomplete endpoint cleanly alongside comment endpoints.
- `backend/app/models.py` — Register `CommentMention`.
- `backend/tests/conftest.py` — Add `comment_mentions` to `_truncate`.
- `backend/tests/integration/test_stage2_postgres_rls.py` — Update public RLS policy count assertion (`29` -> `30`).
- `frontend/src/types/stage3.ts`, `frontend/src/services/stage3-api.ts` — Add optional Stage 5B threaded/mention types and `listMentionCandidates`.
- `frontend/src/features/issues/IssueDetailPage.tsx` — Wire `<CommentThreadSection />` and subscribe to live WebSocket comment events.
- Docs (`docs/API_SPECIFICATION.md`, `docs/DATABASE_DESIGN.md` / `docs/ENTITY_RELATIONSHIPS.md`, `docs/REALTIME_ARCHITECTURE.md`, `docs/PROJECT_PERMISSION_MATRIX.md`, `docs/STAGE5B_IMPLEMENTATION.md`).

### New Files
- `backend/alembic/versions/0008_stage5b_threaded_comments_mentions.py`
- `backend/tests/integration/test_stage5b_comments_mentions.py`
- `frontend/src/features/issues/CommentThreadSection.tsx`
- `frontend/src/tests/stage5b.test.tsx`
- `docs/STAGE5B_IMPLEMENTATION.md`

---

## 4. Database Migration Design (`0008_stage5b_threaded_comments_mentions`)

1. **`issue_comments` alterations:**
   - `parent_comment_id` (`UUID`, `FK issue_comments.id ON DELETE RESTRICT`, nullable, indexed)
   - `thread_depth` (`INTEGER NOT NULL DEFAULT 0`, backfilling all existing rows to `0`)
   - Check constraints: `thread_depth >= 0 AND thread_depth <= 4`, `parent_comment_id IS NULL OR parent_comment_id <> id`, `(parent_comment_id IS NULL AND thread_depth = 0) OR (parent_comment_id IS NOT NULL AND thread_depth >= 1)`
   - Composite index: `ix_issue_comments_issue_parent_created (issue_id, parent_comment_id, created_at)`
2. **`comment_mentions` table:**
   - Columns: `id` (`UUID PK`), `organization_id` (`UUID FK organizations.id CASCADE`), `project_id` (`UUID FK projects.id CASCADE`), `issue_id` (`UUID FK issues.id CASCADE`), `comment_id` (`UUID FK issue_comments.id CASCADE`), `mentioned_user_id` (`UUID FK users.id CASCADE`), `mentioning_user_id` (`UUID FK users.id RESTRICT`), `created_at` (`TIMESTAMPTZ NOT NULL`).
   - Unique constraint: `uq_comment_mentions_comment_user (comment_id, mentioned_user_id)`.
   - Indexes: `ix_comment_mentions_org_user_created (organization_id, mentioned_user_id, created_at)`, `ix_comment_mentions_issue_comment (issue_id, comment_id)`.
3. **PostgreSQL RLS (`if dialect == "postgresql"`):**
   - `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` on `public.comment_mentions`.
   - Policy `tenant_isolation` using `organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid`.
   - `REVOKE ALL FROM PUBLIC, taskflow_superadmin; GRANT SELECT, INSERT, UPDATE, DELETE TO taskflow_app;`.

---

## 5. API & Permission Matrix

| Capability | `PROJECT_ADMIN` / `PROJECT_LEAD` | `DEVELOPER` | `VIEWER` | `GUEST` |
| :--- | :--- | :--- | :--- | :--- |
| View `EXTERNAL` threads & tombstones | Yes | Yes | Yes | Assigned project only |
| View `INTERNAL` threads & tombstones | Yes | Yes | Yes | **Denied (omitted)** |
| Reply to `EXTERNAL` comment (`depth <= 3`) | Yes | Yes | **Denied (403)** | Assigned project only (`EXTERNAL`) |
| Reply to `INTERNAL` comment (`depth <= 3`) | Yes | Yes | **Denied (403)** | **Denied (403)** |
| `@mention` autocomplete (`INTERNAL` scope) | Active non-guest project members | Active non-guest project members | **Denied (403)** | **Denied (403)** |
| `@mention` autocomplete (`EXTERNAL` scope) | Active eligible project members | Active eligible project members | **Denied (403)** | Active project members (no emails) |
| Edit / delete comment -> tombstone | Author or Moderator | Own comments only | **Denied (403)** | Own `EXTERNAL` comments only |

---

## 6. Security Risks & Mitigations

1. **Client depth spoofing:** Server ignores any client field (blocked via `extra="forbid"`) and derives `thread_depth = parent.thread_depth + 1` inside transaction, rejecting `> 4`.
2. **Guest discovery of INTERNAL comments/mentions:** Parent visibility check runs before deletion status; INTERNAL parents/replies are excluded server-side from queries and dropped by `ws_manager` (`role == "GUEST"`). Mentioning a `GUEST` inside an `INTERNAL` comment is rejected `400`.
3. **Directory & email scraping via `@mentions`:** Autocomplete requires `ADD_COMMENT`, `len(q.strip()) >= 1`, Redis rate limit (`60/min`), and strict project + org + `is_active` eligibility; email addresses are never trusted as IDs and never returned to `GUEST` callers.
4. **Deleted comment data leak:** Soft deletion overwrites `issue_comments.content = "[Comment deleted]"` and deletes `comment_mentions` rows inside the same transaction so deleted text never leaks.

---

## 7. Implementation Sequence & Verification Plan

1. Update `issue_comments` + create `CommentMention` model + Alembic migration `0008_stage5b_threaded_comments_mentions` (verify upgrade, downgrade, re-upgrade on PostgreSQL & SQLite).
2. Implement server-side threading, tombstone behavior, `@mention` validation/search, and WebSocket events (`COMMENT_CREATED`, `COMMENT_REPLIED`, `COMMENT_UPDATED`, `COMMENT_DELETED`, `COMMENT_MENTIONED`).
3. Implement React threaded comments UI, collapse/expand, `@mention` autocomplete & highlighting, tombstone states, and WebSocket sync.
4. Execute full backend PostgreSQL/Redis security & regression tests (`pytest`), frontend checks (`tsc --noEmit`, `vite build`, `vitest run`), update docs, and inspect clean Stage 5B diff without committing or pushing.
