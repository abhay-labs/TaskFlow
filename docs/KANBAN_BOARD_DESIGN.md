# TaskFlow — Kanban Board & Fractional Ordering Design (Stage 4)

## Overview
TaskFlow supports multiple Kanban and Scrum boards per project (`boards`, `board_columns`, `board_memberships`), bound to a project `workflow_id`.

## Visibility & Access Control
- `PROJECT`: Accessible to any project member (including invited external Guests assigned to the project).
- `INTERNAL_ONLY`: Accessible to internal project members (`MEMBER` org role / `DEVELOPER`, `VIEWER`, `PROJECT_LEAD`, `PROJECT_ADMIN`); strictly forbidden (`403`) for `GUEST` users and omitted from board listings.
- `PRIVATE`: Accessible only to `PROJECT_ADMIN` / `PROJECT_LEAD` / `ORG_ADMIN` / `ORG_OWNER` and users with an explicit `board_memberships` record.

## Column Mapping & Soft WIP Limits (ADR-005)
Each `BoardColumn` maps an ordered list of `status_ids_json` (belonging to the board's workflow) and optional `wip_limit > 0`.
- **Soft Enforcement Guarantee**: Exceeding `wip_limit` **NEVER blocks issue movement**.
- `POST /boards/{board_id}/move-issue` and `GET /boards/{board_id}/view` evaluate `issue_count > wip_limit` and return structured `warnings`:
  ```json
  {
    "code": "WIP_LIMIT_EXCEEDED",
    "column_id": "...",
    "column_name": "In Progress",
    "current_count": 2,
    "wip_limit": 1,
    "message": "Column 'In Progress' has 2 issues (soft WIP limit: 1)."
  }
  ```

## Persistent Fractional Ordering (`rank_order`) & Optimistic Concurrency
- Issues store `rank_order` (`DOUBLE PRECISION`, default `issue_number * 1000.0`) and `version` (`INTEGER`, incremented on every update/move).
- `move-issue` and `backlog/reorder` compute the midpoint `(prev_rank + next_rank) / 2.0` between `after_issue_id` and `before_issue_id` under `SELECT ... FOR UPDATE` on siblings in that destination list.
- When adjacent precision drops below `1e-4`, only the affected column/sprint siblings are cleanly rebalanced (`1000.0`, `2000.0`, ...) inside the same transaction.
- Passing `expected_version` enforces optimistic concurrency, returning `409 issue_version_conflict` on stale concurrent drags so the frontend can immediately roll back and refresh.
