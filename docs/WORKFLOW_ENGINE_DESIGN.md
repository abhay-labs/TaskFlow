# TaskFlow — Workflow Engine Design (Stage 4)

## Overview
TaskFlow's configurable workflow engine replaces static issue statuses with project-owned state machines persisted in PostgreSQL (`workflows`, `workflow_statuses`, `workflow_transitions`).

## Core Data Model
- **Workflow (`workflows`)**: Belongs to `(organization_id, project_id)`. Exactly one active default workflow per project is enforced via partial unique index `uq_workflows_one_default_per_project`.
- **WorkflowStatus (`workflow_statuses`)**: Defines `name`, unique `status_key` within the workflow (`[A-Z][A-Z0-9_]+`), `category` (`TO_DO`, `IN_PROGRESS`, `DONE`), `color`, `position`, and `is_initial`.
- **WorkflowTransition (`workflow_transitions`)**: Defines directed edges from `from_status_id` (`NULL` = global transition from any status) to `to_status_id`, including:
  - `allowed_roles_json`: project roles permitted to execute the transition (e.g. `PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`).
  - `required_fields_json`: issue attributes (`assignee_id`, `description`, `due_date`, `story_points`) or `custom:<field_key>` values that must be populated on the issue before transition.
  - `conditions_json`:
    - `only_assignee`: current actor must be the issue assignee.
    - `require_unblocked`: no non-DONE outbound/inbound `BLOCKS` / `IS_BLOCKED_BY` link may remain open.
    - `disallow_subtasks_open`: all non-archived child issues/subtasks must be in `DONE` category.
  - `validation_message`: custom error text surfaced to callers (`422` or `403`).

## Enforcement Guarantee
All status updates converge on `WorkflowService.validate_and_resolve_transition`:
1. `PATCH /api/v1/organizations/{org_id}/issues/{issue_id}` (if `status` or `status_id` supplied)
2. `PATCH /api/v1/organizations/{org_id}/issues/{issue_id}/status`
3. `POST /api/v1/organizations/{org_id}/boards/{board_id}/move-issue`

Direct status jumps without a matching allowed transition fail closed with `422 workflow_transition_denied` or `403 workflow_transition_role_denied`.

## Default Project Workflow
Every newly created project and migrated Stage 3 project receives a default workflow mapping `OPEN` (`TO_DO`), `IN_PROGRESS` (`IN_PROGRESS`), `RESOLVED` (`DONE`), and `CLOSED` (`DONE`) with backward-compatible transitions so existing Stage 3 APIs continue operating cleanly while obeying workflow evaluation.
