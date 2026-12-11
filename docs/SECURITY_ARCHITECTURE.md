# TaskFlow — Security Architecture

## 1. Authentication Strategy (Local Initial Release + OIDC-Ready)
- **Initial Release:** Local email/password authentication (Argon2id hashing via `argon2-cffi`, minimum password policy, JWT access tokens, SHA-256 hashed refresh tokens with rotation & reuse detection, Redis JTI revocation).
- **OIDC-Ready Identity Layer:** `IdentityProvider` abstraction (`app/integrations/oidc.py`) enables plugging in **Keycloak**, **Microsoft Entra ID**, or **Okta** in a separate tested milestone without rewriting application RBAC/authorization. MFA (`TOTP`/`WebAuthn` via OIDC `acr`/`amr` claims) will be enforced through the identity integration milestone.

## 2. Three-Layer Tenant Isolation & PostgreSQL RLS
- FastAPI request context guards + Repository `organization_id` filters + PostgreSQL RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`) using transaction-scoped `SET LOCAL app.current_org_id` under dedicated `taskflow_app` role (`NOBYPASSRLS`).
- Missing or invalid `app.current_org_id` fails closed.

## 3. External Guest Restrictions (Backend-Enforced)
- `GUEST` users are isolated to explicitly invited projects via `project_members`.
- Backend rejects `GUEST` access to: internal-only comments, private attachments outside assigned projects, organization employee directories, audit logs, internal settings, unrelated projects, and administrative APIs/WebSockets.

## 4. Observability & Log Redaction
- Structured JSON logs and Prometheus `/metrics` never record passwords, JWTs, refresh tokens, API secrets, user emails, or private issue content.

## 5. Secure File Uploads (MinIO)
- Magic-byte + MIME/extension allowlist + size limit (`10 MB`), stored under randomized UUID keys in a private MinIO bucket, downloaded only after project/guest authorization with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
