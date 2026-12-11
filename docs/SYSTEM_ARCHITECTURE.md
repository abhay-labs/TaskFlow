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

## Key Architectural Contracts
- **Auth Separation:** Local email/password runs in the core stack; `IdentityProvider` in `integrations/oidc.py` keeps Keycloak/Entra ID/Okta pluggable in a dedicated milestone.
- **No Sensitive Data in Observability:** `/metrics` and structured JSON logs explicitly omit passwords, tokens, emails, PII, and private issue bodies.
- **Strict Tenant Isolation:** Application `organization_id` filters + PostgreSQL RLS (`SET LOCAL app.current_org_id`) under a dedicated `NOBYPASSRLS` runtime DB role.
