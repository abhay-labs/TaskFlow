# TaskFlow — Database ER Diagram & Schema Architecture

Aligned with the multi-tenant hierarchy (`Organization` → `Teams` / `Memberships` / `Projects` → `Workflows` / `Sprints` / `Boards` / `Issues` / `Project Members` → `Comments` / `Attachments`) plus enterprise `Permissions`, `Notifications`, `AuditEvents`, and `AutomationRules`.

```mermaid
erDiagram
    ORGANIZATION ||--o{ TEAM : owns
    ORGANIZATION ||--|| ORGANIZATION_SETTING : configures
    ORGANIZATION ||--o{ ORGANIZATION_MEMBERSHIP : has
    USER ||--o{ ORGANIZATION_MEMBERSHIP : holds
    ORGANIZATION ||--o{ ORGANIZATION_INVITATION : issues
    ORGANIZATION ||--o{ AUDIT_EVENT : records
    ORGANIZATION ||--o{ PROJECT : owns
    PROJECT ||--o{ PROJECT_INVITATION : issues

    TEAM ||--o{ TEAM_MEMBER : includes
    USER ||--o{ TEAM_MEMBER : joins
    USER ||--o{ USER_SESSION : maintains
    USER ||--o{ PASSWORD_RESET_TOKEN : requests

    PROJECT ||--o{ PROJECT_MEMBERSHIP : has
    USER ||--o{ PROJECT_MEMBERSHIP : joins
    PROJECT ||--|| PROJECT_COUNTER : tracks_key
    PROJECT ||--o{ WORKFLOW : defines
    WORKFLOW ||--o{ WORKFLOW_STATUS : contains
    WORKFLOW ||--o{ WORKFLOW_TRANSITION : governs
    PROJECT ||--o{ BOARD : contains
    BOARD ||--o{ BOARD_COLUMN : defines
    PROJECT ||--o{ SPRINT : runs
    SPRINT ||--o{ ISSUE : includes
    PROJECT ||--o{ ISSUE : contains

    WORKFLOW_STATUS ||--o{ ISSUE : categorizes
    USER ||--o{ ISSUE : reports_or_assigned
    ISSUE ||--o{ ISSUE : parent_or_epic
    ISSUE ||--o{ ISSUE_LINK : links
    PROJECT ||--o{ CUSTOM_FIELD : defines
    ISSUE ||--o{ CUSTOM_FIELD_VALUE : stores

    ISSUE ||--o{ COMMENT : has
    COMMENT ||--o{ COMMENT : replies_to
    ISSUE ||--o{ ATTACHMENT : stores
    USER ||--o{ NOTIFICATION : receives
    PROJECT ||--o{ AUTOMATION_RULE : runs
    AUTOMATION_RULE ||--o{ AUTOMATION_EXECUTION : logs
```

## Core Schema Rules
- **UUID Primary Keys:** Every entity uses `UUID` (`uuid4`/`uuid7`) to eliminate ID guessing across tenants.
- **Mandatory `organization_id` Scoping:** All 28 tenant-scoped tables through Stage 4 (`organizations`, `organization_settings`, `organization_memberships`, `organization_invitations`, `teams`, `team_members`, `projects`, `project_memberships`, `project_invitations`, `audit_events`, `labels`, `components`, `issues`, `issue_links`, `issue_labels`, `issue_components`, `custom_field_definitions`, `issue_custom_field_values`, `issue_comments`, `issue_history`, `workflows`, `workflow_statuses`, `workflow_transitions`, `boards`, `board_columns`, `board_memberships`, `sprints`, `sprint_issues`) carry `organization_id` (or `id` on `organizations`) with `FORCE ROW LEVEL SECURITY` failing closed when `app.current_org_id` is unset.
- **Transaction & Concurrency Safety:** `projects.next_issue_number` atomic `UPDATE ... RETURNING` row locking during `KEY-N` generation; Stage 4 adds issue `version` optimistic locking (`409` on stale concurrent moves), fractional `rank_order` sibling locking (`SELECT ... FOR UPDATE`), `uq_sprints_one_active_per_board` (`UNIQUE(board_id) WHERE status = 'ACTIVE'`), and `uq_workflows_one_default_per_project`.
