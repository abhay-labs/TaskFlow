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

## Key Architectural Contracts (Verified Through Stage 2)
- **Auth Separation:** Local email/password authentication (Argon2id + JWT with `iss`/`aud`/`jti`/`sid` + rotating HttpOnly refresh cookies + double-submit `X-CSRF-Token` + Redis rate limiting and session/JTI revocation) is live in Stage 2; `IdentityProvider` in `app/integrations/oidc.py` keeps Keycloak/Entra ID/Okta pluggable in a dedicated milestone (`GET /api/v1/auth/oidc/providers`).
- **No Sensitive Data in Observability:** `/metrics`, structured JSON logs, and `audit_events` (`redact_sensitive`) omit passwords, tokens, API secrets, and PII.
- **Strict Tenant Isolation:** Application `organization_id` filters + PostgreSQL RLS (`SET LOCAL app.current_org_id` / `app.rls_bypass`) under the dedicated `taskflow_app` (`NOBYPASSRLS`) runtime DB role, enforced across FastAPI HTTP, WebSockets (`/api/v1/ws/subscribe`), and Celery tasks (`taskflow.organizations.tenant_digest`).
