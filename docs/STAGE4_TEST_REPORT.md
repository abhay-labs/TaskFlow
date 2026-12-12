# TaskFlow — Stage 4 Test & Verification Report

## 1. Summary Counts
- **Backend Automated Tests (`python -m pytest -v --tb=short`):** **40 passed, 0 failed, 0 skipped** (Stages 1–4 full regression against live PostgreSQL 16 + Redis 7).
- **Frontend Tests (`npx vitest run --reporter=verbose`):** **14 passed, 0 failed, 0 skipped** across **3 test files** (`stage2.test.tsx`, `stage3.test.tsx`, `stage4.test.tsx`).
- **Frontend TypeScript (`npx tsc --noEmit`):** **0 errors** (exit code `0`).
- **Frontend Production Build (`npx vite build`):** **Succeeded** (`1687 modules transformed`, built in `6.32s`).
- **Alembic Clean Migration Cycle (`downgrade base` -> `upgrade head`):** **Succeeded** on `taskflow_test`; active head `0006_stage4_agile_boards (head)` confirmed on both `taskflow` and `taskflow_test`.
- **Browser Playwright E2E:** **Not executed** (Playwright is not installed/configured in the local workspace environment; scheduled for Stage 9 production readiness or separate Playwright setup).

## 2. Stage 4 Backend Security, Concurrency, RLS & Real-Time Coverage
1. `test_workflow_engine_rules_roles_conditions_and_bypass_protection`:
   - Verified auto-creation of default workflow on project creation.
   - Verified workflow/status/transition CRUD (`403` for `DEVELOPER`), transition rule validation (`only_assignee`, `require_unblocked` via `BLOCKS` link, `required_fields`), role enforcement (`403`), `/issues/{id}/transitions` evaluation, and rejection of direct bypass via `PATCH /issues/{id}` (`422 workflow_transition_denied`).
2. `test_kanban_board_wip_soft_warnings_fractional_ranking_and_optimistic_lock`:
   - Verified `wip_limit` soft warning behavior (**never blocks moves**; returns HTTP `200` + `warnings: [{"code": "WIP_LIMIT_EXCEEDED", ...}]`).
   - Verified persistent fractional midpoint `rank_order` placement via `after_issue_id` / `before_issue_id` and `409 issue_version_conflict` on stale `expected_version`.
3. `test_scrum_sprints_backlog_rollover_and_concurrent_active_sprint_enforcement`:
   - Verified parallel `asyncio.gather` `start_sprint` on the same Scrum board strictly returns `[200, 409]` (enforced by row lock + `uq_sprints_one_active_per_board`), while independent Scrum boards run parallel active sprints (`200`).
   - Verified `complete_sprint` snapshotting in `sprint_issues`, story-point statistics, rollover of incomplete issues (`MOVE_TO_SPRINT`), completed sprint history, and safe `cancel_sprint` return to backlog.
4. `test_stage4_rls_and_tenant_isolation_for_all_new_tables`:
   - Verified fail-closed PostgreSQL RLS under `taskflow_app` (`NOBYPASSRLS`) across all 8 new tables (`workflows`, `workflow_statuses`, `workflow_transitions`, `boards`, `board_columns`, `board_memberships`, `sprints`, `sprint_issues`): 0 rows without context, 0 leaked rows across Tenant B, and blocked cross-tenant writes.
5. `test_board_visibility_viewer_guest_and_cross_project_boundaries`:
   - Verified `GUEST` exclusion from `INTERNAL_ONLY` & `PRIVATE` boards, `VIEWER` block on issue movement (`403`), cross-project issue move block (`404`), and cross-tenant board isolation (`403`).
6. `test_websocket_redis_pubsub_and_guest_internal_isolation`:
   - Verified authenticated `TestClient` WebSockets on `/api/v1/ws/subscribe`, `4403` close on Guest `board:<internal_only_id>`, live delivery of `INTERNAL` comments exclusively to internal project members while Guests receive zero `INTERNAL` frames, live `EXTERNAL` comment delivery to both, and cross-process Redis `PUBLISH` (`taskflow:ws:events`) fan-out.

## 3. Frontend Test Coverage (`src/tests/stage4.test.tsx`)
- `WorkflowSettingsPage`: adds workflow status (`createStatus`) and renders guarded transitions.
- `KanbanBoardView`: displays `WIP_LIMIT_EXCEEDED` warning banner and rolls back optimistic UI card movement on workflow API rejection.
- `ScrumBacklogView`: switches to Scrum backlog & sprint planning, opens Complete Sprint modal, and executes sprint completion rollover (`completeSprint`).
- `useProjectWebSocket`: connects to `board:<id>` WebSocket, tracks live status, and deduplicates duplicate `event_id` payloads.
