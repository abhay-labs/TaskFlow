# TaskFlow — System Architecture

Aligned with the modular monolith architecture: **Nginx** HTTPS reverse proxy, **React + TypeScript** SPA, **FastAPI** stateless app instances, **WebSocket** service, **Redis** + **Celery** workers, **MinIO** S3-compatible private storage, **PostgreSQL** with defense-in-depth Row-Level Security (RLS), optional **Keycloak (OIDC)** profile, and **Prometheus + Alertmanager + Grafana** observability.

```mermaid
flowchart TB
    Employees["Internal Employees"] --> Nginx["Nginx / HTTPS Reverse Proxy"]
    Clients["External Clients (Guests)"] --> Nginx

    Nginx -->|Static SPA + /api + /ws| React["React + TypeScript SPA\n(Vite · Tailwind · Shadcn/UI · dnd-kit)"]
    React -->|REST / JSON & WSS| FastAPI["FastAPI Modular Monolith\n(Local Auth + OIDC-Ready)"]

    FastAPI <-->|WSS + Redis Pub/Sub| WS["WebSocket Service"]
    FastAPI -.->|Optional Future Milestone (oidc profile)| Keycloak["Keycloak (OIDC / MFA)"]
    FastAPI -->|Enqueue Tasks| CeleryQ["Celery Queue (Redis Broker)"]
    FastAPI <-->|Cache / JTI Blocklist / Rate Limit| Redis[("Redis 7")]
    FastAPI <-->|Authorized Streaming / S3 API| MinIO[("MinIO Object Storage")]
    FastAPI <-->|SQLAlchemy 2 Async + RLS (NOBYPASSRLS)| PG[("PostgreSQL 16")]

    CeleryQ --> Workers["Background Workers (Celery)\nNotifications · @Mentions · Automation"]
    Workers --> MinIO
    Workers --> PG
    Workers -->|Publish WS Events| Redis

    Prom["Prometheus (15d) + Alertmanager (SMTP) + Grafana"] -.->|Scrape /metrics (No PII)| FastAPI
    Prom -.->|Exporter Metrics| Workers
    Prom -.->|postgres_exporter| PG
```

## Key Architectural Contracts (Verified Through Stage 4)
- **Auth Separation:** Local email/password authentication (Argon2id + JWT with `iss`/`aud`/`jti`/`sid` + rotating HttpOnly refresh cookies + double-submit `X-CSRF-Token` + Redis rate limiting and session/JTI revocation) is live; `IdentityProvider` in `app/integrations/oidc.py` keeps Keycloak/Entra ID/Okta pluggable in a dedicated milestone (`GET /api/v1/auth/oidc/providers`).
- **No Sensitive Data in Observability:** `/metrics`, structured JSON logs, and `audit_events` (`redact_sensitive`) omit passwords, tokens, API secrets, and PII.
- **Strict Tenant Isolation & Cryptographic Function Auth:** Application `organization_id` filters + fail-closed PostgreSQL RLS (`SET LOCAL app.current_org_id`, zero `app.rls_bypass` GUC) under `taskflow_app` (`NOBYPASSRLS`) across all 28 Stage 2 + Stage 3 + Stage 4 tenant tables, `tf_*` JWT-bound `SECURITY DEFINER` bootstrap routines, isolated `taskflow_superadmin` `NullPool` sessions, WebSockets (`/api/v1/ws/subscribe`), and Celery tasks (`taskflow.organizations.tenant_digest`).
- **Stage 3 Project & Issue Engine:** Atomic row-locked project issue numbering (`projects.next_issue_number`), hierarchy & cycle validation, canonical links, typed custom fields, server-enforced `INTERNAL`/`EXTERNAL` comments, append-only `issue_history` (`UPDATE`/`DELETE` revoked), and PostgreSQL GIN full-text search.
- **Stage 4 Workflows, Kanban/Scrum Boards & Real-Time Sync:** Configurable workflow rules enforced on all issue/board transitions, Kanban soft WIP warnings (ADR-005), fractional `rank_order` + optimistic `version` locking, Scrum max-1 active sprint per board (ADR-004), and Redis Pub/Sub cross-process WebSocket fan-out with Guest isolation.
- **Primary Super Admin Bootstrap & Async Invitation Email:** Verified email ownership bootstrap via `TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL` (`app/modules/auth/bootstrap.py`), and async invitation emails (`From: TaskFlow <abhayjaiswal919@gmail.com>`, `Reply-To: abhayjaiswal919@gmail.com`) routed through Celery queue `email` with configurable STARTTLS SMTP (`smtp.gmail.com:587`) and Redis idempotency.
