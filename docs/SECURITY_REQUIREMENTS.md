# TaskFlow — Security Requirements

## 1. Authentication & Session Hardening
- **Password Storage:** Argon2id (`argon2-cffi`), salted per user, minimum 8 chars.
- **JWT + Refresh Rotation:** 15-minute JWT Access Token (`sub`, `jti`, `exp`, `iat`); 7-day opaque Refresh Token stored SHA-256 hashed in `user_sessions` and delivered in `HttpOnly`, `SameSite=Lax`, `Secure` cookies.
- **Reuse Detection:** Replaying a revoked refresh token immediately invalidates the entire token family.
- **Session Revocation:** Logout and remote session termination push access token `jti` into Redis with TTL matching remaining token lifetime.

## 2. Tenant Isolation & IDOR Prevention
- Every tenant-owned query scopes explicitly by `organization_id` / `project_id` derived from server-side DB lookups — never trusting client-supplied `organization_id`, `reporter_id`, or role claims.
- All endpoints validate membership & role via FastAPI `Depends()` guards before executing service logic.

## 3. Input Validation, XSS & Attachment Security
- Pydantic v2 schemas enforce `extra="forbid"`, strict bounds, and enum/regex checks (`key`, `email`, `link_type`).
- All SQL queries use SQLAlchemy parameterized bindings.
- File uploads check allowlisted extensions, MIME types, magic bytes, and size limits (`MAX_UPLOAD_BYTES`); stored under randomized UUID keys outside webroot and served with `X-Content-Type-Options: nosniff` and `Content-Disposition: attachment` after verifying project membership.

## 4. Transport, Rate Limiting & WebSocket Auth
- Redis-backed sliding/fixed-window rate limits on `/auth/login`, `/auth/register`, `/auth/forgot-password`, and attachment uploads.
- Strict CORS origin allowlist and HTTP security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`).
- WebSocket handshakes validate JWT + JTI/SID Redis blocklists + `UserSession.revoked_at` + project & board visibility membership before `accept()`; unauthorized connections terminate with `4401`/`4403`, and `INTERNAL` visibility frames are filtered out per-connection from `GUEST` sockets.

## 5. Immutable Audit & History Logging
- Security-sensitive operations append immutable `audit_events` records with `actor_id`, `ip_address`, `resource_id`, and `metadata_json`, and Stage 3 issue lifecycle events append immutable `issue_history` rows in the same DB transaction.
- Both `audit_events` and `issue_history` revoke `UPDATE` and `DELETE` from runtime database roles (`taskflow_app`, `taskflow_superadmin`), enforce fail-closed PostgreSQL RLS, and isolate `INTERNAL` comment history entries from external `GUEST` users server-side.
