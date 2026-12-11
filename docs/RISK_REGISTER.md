# TaskFlow — Risk Register

| ID | Risk Description | Likelihood | Impact | Mitigation Strategy | Owner |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **R-01** | **Cross-tenant data leak via missing `WHERE organization_id` filter** | Medium | Critical | Enforce three-layer isolation: FastAPI tenant dependency + Repository scoping + PostgreSQL RLS (`SET LOCAL`) + automated cross-tenant leak test suite. | Security / Backend |
| **R-02** | **PostgreSQL RLS leakage across pooled async connections** | Medium | Critical | Never use session-level `SET`; strictly use transaction-scoped `SET LOCAL app.current_org_id` inside `TenantSession` context manager. | Database / Backend |
| **R-03** | **8 GB RAM dev laptop OOM with full Docker stack (Keycloak + Grafana + MinIO)** | High | Medium | Split `docker-compose.yml` into `core`, `oidc`, and `monitoring` profiles with explicit `mem_limit` caps (~1.9 GB core / ~2.9 GB full). | DevOps / Platform |
| **R-04** | **External `GUEST` account accesses internal employee PII or private issues** | Medium | High | Explicit `ProjectMember` allowlist, stripped org directory/search results for Guests, blocked internal comments, private MinIO download checks. | Security / Backend |
| **R-05** | **Automation rules trigger infinite feedback loops** | Medium | High | Enforce `max_depth = 3`, execution idempotency keys, per-org rate caps, visited-rule cycle tracking, and `automation_executions` diagnostics. | Backend |
| **R-06** | **Keycloak outage blocks all user logins** | Low | High | Cache JWKS keys in Redis, configure Keycloak HA/standby backup, and maintain emergency break-glass local Super Admin access protected by MFA/VPN. | Infra / Security |
| **R-07** | **Concurrent drag-and-drop card moves silently overwrite status/rank** | High | Medium | Optimistic concurrency (`version` check returning `409 Conflict`) + frontend TanStack Query rollback and WebSocket resync. | Backend / Frontend |
| **R-08** | **Malicious file upload stored or served inline causing XSS** | Medium | High | Magic-byte validation, strict MIME/extension allowlist, private MinIO bucket, forced `Content-Disposition: attachment` + `nosniff`. | Security |
| **R-09** | **PostgreSQL Primary disk or hardware failure** | Low | Critical | Hot Standby streaming replication + daily encrypted off-host backups (`age`/GPG) + monthly verified restore drills. | SRE / DBA |
