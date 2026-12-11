# TaskFlow — Updated Product Requirements Document

## 1. Business Context & Scale Targets
- **Platform:** TaskFlow — original enterprise project and engineering management SaaS inspired by Jira (100% original branding, UI, and source code).
- **Scale Target:** 1,000+ registered users across internal employees and invited external client guest accounts.
- **Deployment Model:** Local-first on company Linux/VPN infrastructure (Docker Compose / multi-instance), with replaceable infrastructure abstractions for future cloud migration.

## 2. Confirmed Authentication & Identity Strategy
- **Initial Release:** Local email/password authentication (Argon2id + JWT access tokens + rotating HttpOnly refresh tokens), supporting both internal employees and invited external `GUEST` users.
- **OIDC-Ready Architecture:** All user records decouple identity linkage (`auth_provider`, `external_subject`) through an `IdentityProvider` abstraction (`backend/app/integrations/oidc.py`) so **Keycloak**, **Microsoft Entra ID**, or **Okta** can be integrated without rewriting authorization logic.
- **Keycloak Integration Milestone:** Keycloak is **not** mandatory in the initial release. It is provisioned via the optional Docker Compose `oidc` profile and delivered as a separate, tested milestone (adding enterprise SSO and MFA policies).

## 3. Core Functional Scope
1. **Organizations, Teams & External Guests:** Super-Admin-only organization creation; invitations; internal roles (`ORG_OWNER`, `ORG_ADMIN`, `MEMBER`); restricted `GUEST` external client accounts; Teams/Departments; immutable audit events.
2. **Projects, Workflows & Boards:** Templates (`SCRUM`, `KANBAN`, `BUSINESS_OPS`), extensible project creation permissions (initially `ORG_ADMIN` and `ORG_OWNER`), custom workflows & directional transition rules, custom board columns, **soft WIP limit warnings**, swimlanes, and quick filters.
3. **Issues & Scrum Delivery:** `EPIC`/`STORY`/`TASK`/`BUG`/`SUBTASK`, atomic `KEY-N` keys, dependencies, custom fields, threaded comments (with internal-only flag hidden from `GUEST`s), private MinIO attachments, product backlog, **max 1 `ACTIVE` sprint per Scrum board**, sprint rollover, real-time WebSockets, Burndown/Velocity/Workload reports.
4. **Automation & Observability:** Event-driven automation (`max_depth = 3`, idempotency, loop detection, execution history); Prometheus metrics (15-day retention) with configurable SMTP alerts (extensible to Slack/Teams) and Grafana dashboards.
