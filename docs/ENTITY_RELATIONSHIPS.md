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
- **Mandatory `organization_id` Scoping:** All tenant-scoped tables (`teams`, `projects`, `workflows`, `boards`, `sprints`, `issues`, `comments`, `attachments`, `notifications`, `audit_events`, `automation_rules`) carry `organization_id NOT NULL` to enable composite tenant indexes and PostgreSQL Row-Level Security (RLS).
- **Transaction & Concurrency Safety:** `project_counters` row locking (`FOR UPDATE`) for `KEY-N`; `version` column on `issues` for optimistic locking; `EXCLUDE` / partial unique index `UNIQUE(board_id) WHERE status = 'ACTIVE'` for Scrum single-active-sprint enforcement.
