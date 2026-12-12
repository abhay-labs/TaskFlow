# TaskFlow — Stage 4 Implementation Summary

## Scope Delivered
Stage 4 implements the configurable Workflow Engine, interactive Kanban Boards with soft WIP warnings and persistent fractional ranking, Scrum Backlog & Sprints (enforcing at most one active sprint per Scrum board), PostgreSQL RLS across all 8 new tables, and authenticated WebSocket + Redis Pub/Sub real-time synchronization.

## Database Migration
- **Alembic revision**: `0006_stage4_agile_boards` (`backend/alembic/versions/0006_stage4_workflows_boards_sprints.py`)
- **New tables (all with `ENABLE` + `FORCE ROW LEVEL SECURITY` fail-closed policies)**:
  - `workflows`, `workflow_statuses`, `workflow_transitions`
  - `boards`, `board_columns`, `board_memberships`
  - `sprints`, `sprint_issues`
- **Extended existing columns**:
  - `projects.default_workflow_id`
  - `issues.status` (`VARCHAR(40)`), `issues.status_id`, `issues.sprint_id`, `issues.story_points`, `issues.rank_order`, `issues.version`
- **Concurrency & Uniqueness Indexes**:
  - `uq_sprints_one_active_per_board` (`UNIQUE (board_id) WHERE status = 'ACTIVE'`)
  - `uq_workflows_one_default_per_project` (`UNIQUE (project_id) WHERE is_default = true AND is_archived = false`)

## Key Backend Files
- `backend/app/modules/workflows/{models,schemas,service,router}.py`
- `backend/app/modules/boards/{models,schemas,service,router}.py`
- `backend/app/modules/sprints/{models,schemas,service,router}.py`
- `backend/app/modules/issues/{models,schemas,service,router}.py` (workflow enforcement + story points + rank + version locking + RT hooks)
- `backend/app/modules/projects/service.py` (auto-creates default workflow and Kanban board per project)
- `backend/app/modules/comments/service.py` (real-time `COMMENT_CREATED` with strict `visibility` tagging)
- `backend/app/websocket/{manager,publisher,router}.py` (Redis Pub/Sub listener, `board:<uuid>` ACLs, Guest `INTERNAL` filtering)

## Key Frontend Files
- `frontend/src/types/stage4.ts`, `frontend/src/services/stage4-api.ts`
- `frontend/src/hooks/useProjectWebSocket.ts`
- `frontend/src/features/workflows/WorkflowSettingsPage.tsx`
- `frontend/src/features/boards/{KanbanBoardView,ProjectBoardsPage}.tsx`
- `frontend/src/features/sprints/ScrumBacklogView.tsx`
- Updated `AppRoutes.tsx`, `ProjectDetailPage.tsx`, `IssueDetailPage.tsx`

## Deferred Stage 5+ Items (Out of Scope)
MinIO attachment binary delivery, email delivery, full notification center, automation rules engine, and burndown/velocity reporting charts remain strictly scheduled for Stage 5+.
