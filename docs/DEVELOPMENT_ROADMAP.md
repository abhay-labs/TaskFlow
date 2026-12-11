# TaskFlow — Phase-Wise Implementation Roadmap

Each stage has strict automated test gates and stops for review where designated.

| Stage | Scope | Deliverables & Exit Gate |
| :--- | :--- | :--- |
| **Stage 1 (Completed & Approved)** | **Project Foundation** | Clean `E:\taskflow\` repo, FastAPI + React/TS, PostgreSQL `NOBYPASSRLS` runtime role init, Redis, MinIO, Celery, Alembic baseline (`0001_foundation`), Docker Compose (`core`, `oidc`, `monitoring` profiles), Prometheus `/metrics` (no PII) + Alertmanager SMTP, `/health/{live,ready}`, Stage 1 unit/integration/persistence tests. |
| **Stage 2 (Completed — Awaiting Approval)** | **Identity, Orgs, Teams, Guests & RLS** | Local email/password auth + OIDC-ready `IdentityProvider`, HttpOnly refresh rotation + CSRF, Super-Admin org creation, Invitations, External `GUEST` isolation (API, attachment check, WS, React portal), Teams, Session revocation, Immutable Audit Events, Alembic `0002_stage2`, PostgreSQL RLS (`taskflow_app` `NOBYPASSRLS`, `FORCE ROW LEVEL SECURITY`) + cross-tenant/pool-reuse/Celery/privilege-escalation tests + Vitest UI tests. **Stop & await approval.** |
| **Stage 3 (Next)** | **Projects, Permissions & Issue Engine** | Project templates, extensible permission schemes (`ORG_ADMIN`/`ORG_OWNER` create initially), Components/Labels/Custom Fields, `EPIC`/`STORY`/`TASK`/`BUG`/`SUBTASK`, atomic `KEY-N`, dependencies, private MinIO attachments, Activity History. |
| **Stage 4** | **Workflows, Boards & Real-Time Sync** | Configurable Workflows, Status Transitions + Role rules, Scrum/Kanban Boards, Custom Columns, Soft WIP Warnings, Swimlanes, Quick Filters, `dnd-kit` drag-and-drop (`409` optimistic lock), WebSocket Pub/Sub. |
| **Stage 5** | **Scrum & Sprint Management** | Backlog ranking, Sprint planning/goals/dates, max 1 active sprint per Scrum board, start/complete sprint rollover, sprint history, real Burndown & Velocity calculations. |
| **Stage 6** | **Collaboration & Background Workers** | Threaded comments (with internal-only isolation from Guests), `@mentions`, Celery notification tasks, Notification Center & Preferences, WebSocket push. |
| **Stage 7** | **Analytics, Admin & Automation** | Sprint Summary, Issue Stats, Project Progress, Workload Reports; Admin consoles; Event-driven Automation (`max_depth=3`, idempotency, loop detection, execution history). |
| **Stage 8** | **Keycloak OIDC/MFA Milestone** | Separate tested milestone integrating Keycloak OIDC + PKCE + MFA via `IdentityProvider` + `oidc` Docker Compose profile. |
| **Stage 9** | **Production Readiness, E2E & Drills** | Nginx HTTPS, Playwright E2E, Locust 1,000-user load test, actual `docker stats` memory verification, backup restore & standby failover drills with measured RPO/RTO, final security audit & runbook. |
