# TaskFlow — Scrum Backlog & Sprint Lifecycle Design (Stage 4)

## Overview
Scrum boards (`board_type = 'SCRUM'`) combine a ranked Product Backlog (`issues.sprint_id IS NULL`) with timeboxed Sprints (`sprints`, `sprint_issues`).

## One Active Sprint Per Scrum Board (ADR-004)
- **Requirement**: At most one `ACTIVE` sprint may exist per Scrum board at any instant, while different Scrum boards may independently run parallel active sprints.
- **Defense-in-Depth Enforcement**:
  1. Database partial unique index: `CREATE UNIQUE INDEX uq_sprints_one_active_per_board ON sprints (board_id) WHERE status = 'ACTIVE'`.
  2. Service-layer row lock: `SprintService.start_sprint` locks the parent `boards` row with `SELECT ... FOR UPDATE` before activating a `PLANNED` sprint and maps any `IntegrityError` to `409 Conflict (active_sprint_already_exists)`.
- Verified under simultaneous `asyncio.gather` requests against PostgreSQL (`[200, 409]`).

## Sprint Lifecycle & Rollover Guarantees
1. **Plan (`PLANNED`)**: Create sprint (`name`, `goal`, optional `start_date`, `end_date`), allocate issues from Backlog or move back to Backlog via `POST /boards/{board_id}/sprints/allocate` (`sprint_issues` tracks `added_at`, `removed_at`, `story_points_snapshot`).
2. **Start (`ACTIVE`)**: Assigns default 14-day window if omitted, snapshots current `sprint_issues`, records audit event `SPRINT_STARTED`, and broadcasts `SPRINT_STARTED` over WebSocket.
3. **Complete (`COMPLETED`)**:
   - Snapshots `outcome_status_key`, `outcome_category`, and `story_points_snapshot` on `sprint_issues` so historical sprint metrics remain immutable.
   - Issues in `DONE` category stay linked to the completed sprint history; incomplete issues (`TO_DO` / `IN_PROGRESS`) are explicitly rolled over to either `BACKLOG` (`sprint_id = NULL`) or a target `PLANNED` sprint on the same board (`incomplete_action = 'MOVE_TO_SPRINT'`).
4. **Cancel (`CANCELLED`)**: Safely returns all current sprint issues to Backlog (`sprint_id = NULL`), recording `SPRINT_CHANGED` issue history.
