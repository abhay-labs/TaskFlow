# TaskFlow — Security Architecture

## 1. Authentication Strategy (Local Initial Release + OIDC-Ready)
- **Initial Release (Stage 2 Live):** Local email/password authentication using **Argon2id** (`argon2-cffi`), password complexity rules, short-lived JWT access tokens with `iss`/`aud`/`jti`/`sid` validation, SHA-256 hashed rotating refresh tokens (`user_sessions`) with family-wide reuse revocation, HttpOnly `taskflow_refresh_token` cookie + double-submit `taskflow_csrf` / `X-CSRF-Token` CSRF protection, Redis JTI/SID revocation lists, session listing/revocation, password change/forgot/reset tokens, and Redis fixed-window rate limiting (`429`).
- **OIDC-Ready Identity Layer:** `IdentityProvider` abstraction (`app/integrations/oidc.py`) enables plugging in **Keycloak**, **Microsoft Entra ID**, or **Okta** in a separate tested milestone without rewriting application RBAC/authorization (`GET /api/v1/auth/oidc/providers`).

## 2. Three-Layer Tenant Isolation & Hardened PostgreSQL RLS
- FastAPI dependency enforcement (`require_org_access` / `require_project_access`) + Repository `organization_id` filters + PostgreSQL RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`) using transaction-scoped `SET LOCAL app.current_org_id` under dedicated `taskflow_app` role (`NOBYPASSRLS`).
- **No Custom-GUC RLS Bypass:** `app.rls_bypass` and `app.allow_global_audit_insert` were removed from all RLS policies (`0003_stage2_rls_hardening.py`). Runtime role `taskflow_app` cannot enable unrestricted cross-tenant access.
- **Dedicated Privileged Path:** Cross-tenant Super Admin operations (`POST /organizations`, cross-org `GET /organizations`) require `user.is_superadmin`, audit logging (`SUPERADMIN_ORG_DIRECTORY_READ`), and an isolated `NullPool` `taskflow_superadmin` session executing strictly scoped `SECURITY DEFINER` routines (`tf_sa_*`, `REVOKE ALL` from `taskflow_app`).
- Missing or invalid `app.current_org_id` fails closed; `audit_events` denies `UPDATE`/`DELETE` to `taskflow_app` via SQL `REVOKE`.

## 3. External Guest Restrictions (Backend-Enforced)
- `GUEST` users are isolated to explicitly invited projects via `project_memberships` and single-use expiring `project_invitations`.
- Backend rejects `GUEST` access (`403` HTTP / `4403` WS) to: internal-only comments, private attachments outside assigned projects, organization employee directories, teams, audit logs, internal settings, unrelated projects, and administrative APIs/WebSockets.

## 4. Observability & Log Redaction
- Structured JSON logs and Prometheus `/metrics` never record passwords, JWTs, refresh tokens, API secrets, user emails, or private issue content.

## 5. Secure File Uploads (MinIO)
- Magic-byte + MIME/extension allowlist + size limit (`10 MB`), stored under randomized UUID keys in a private MinIO bucket, downloaded only after project/guest authorization with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
