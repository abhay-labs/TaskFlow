# TaskFlow — Security Architecture

## 1. Authentication Strategy (Local Initial Release + OIDC-Ready)
- **Initial Release (Stage 2 Live):** Local email/password authentication using **Argon2id** (`argon2-cffi`), password complexity rules, short-lived JWT access tokens with `iss`/`aud`/`jti`/`sid` validation, SHA-256 hashed rotating refresh tokens (`user_sessions`) with family-wide reuse revocation, HttpOnly `taskflow_refresh_token` cookie + double-submit `taskflow_csrf` / `X-CSRF-Token` CSRF protection, Redis JTI/SID revocation lists, session listing/revocation, password change/forgot/reset tokens, and Redis fixed-window rate limiting (`429`).
- **OIDC-Ready Identity Layer:** `IdentityProvider` abstraction (`app/integrations/oidc.py`) enables plugging in **Keycloak**, **Microsoft Entra ID**, or **Okta** in a separate tested milestone without rewriting application RBAC/authorization (`GET /api/v1/auth/oidc/providers`).

## 2. Three-Layer Tenant Isolation & Hardened PostgreSQL RLS
- FastAPI dependency enforcement (`require_org_access` / `require_project_access`) + Repository `organization_id` filters + PostgreSQL RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`) using transaction-scoped `SET LOCAL app.current_org_id` under dedicated `taskflow_app` role (`NOBYPASSRLS`).
- **No Custom-GUC RLS Bypass:** `app.rls_bypass` and `app.allow_global_audit_insert` were removed from all RLS policies (`0003_stage2_rls_hardening`). Runtime role `taskflow_app` cannot enable unrestricted cross-tenant access.
- **Cryptographic Principal Binding & `kid` Key Rotation (`0004_stage2_fn_auth_hardening` + `0012_stage5e_jwt_keyring`):** Cross-org bootstrap functions (`tf_list_my_memberships`, `tf_list_my_projects`, `tf_list_my_issues`), authenticated global audit logs, and `tf_sa_*` Super Admin routines do not trust caller-supplied `user_id` arguments or user-settable GUCs; they cryptographically verify the HS256 JWT (requiring a matching `kid` header against `internal_security.auth_secrets`, unexpired overlap window, `internal_security.auth_jwt_policy` `iss`/`aud`, `type=access`, `exp`, and active `user_sessions`). `taskflow_app` and `taskflow_superadmin` have zero read/write access to `internal_security` tables and verify sync solely through non-secret SHA-256 digest comparison (`tf_check_jwt_keyring_status`).
- **Fail-Closed Production Secret Policy:** When `APP_ENV=production`, `Settings` startup validation rejects development/placeholder secrets for `JWT_SECRET_KEY`, `JWT_PREVIOUS_KEYS_JSON`, `DATABASE_URL`, `SUPERADMIN_DATABASE_URL`, `MIGRATION_DATABASE_URL`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, Redis/Celery URLs, `DEBUG=True`, `COOKIE_SECURE=False`, `JWT_ALGORITHM!=HS256`, missing `JWT_ISSUER`/`JWT_AUDIENCE`, wildcard `CORS_ORIGINS`, or overlap keys lacking `expires_at`. Production secrets must be supplied via a dedicated secret manager or protected runtime environment injection.
- **Dedicated Privileged Path:** Cross-tenant Super Admin operations (`POST /organizations`, cross-org `GET /organizations`, user activation/deactivation audit) require `user.is_superadmin`, atomic audit logging, and an isolated `NullPool` `taskflow_superadmin` session executing `tf_sa_*` routines (`REVOKE ALL` from `taskflow_app`).
- Missing or invalid `app.current_org_id` fails closed; `audit_events` denies `UPDATE`/`DELETE` to `taskflow_app` and `taskflow_superadmin` via SQL `REVOKE`.

## 3. External Guest Restrictions (Backend-Enforced)
- `GUEST` users are isolated to explicitly invited projects via `project_memberships` and single-use expiring `project_invitations`.
- Backend rejects `GUEST` access (`403` HTTP / `4403` WS) to: internal-only comments, private attachments outside assigned projects, organization employee directories, teams, audit logs, internal settings, unrelated projects, and administrative APIs/WebSockets.

## 4. Observability & Log Redaction
- Structured JSON logs and Prometheus `/metrics` never record passwords, JWTs, refresh tokens, API secrets, user emails, or private issue content.

## 5. Secure File Uploads (MinIO)
- Magic-byte + MIME/extension allowlist + size limit (`10 MB`), stored under randomized UUID keys in a private MinIO bucket, downloaded only after project/guest authorization with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.

## 6. Edge Reverse Proxy, TLS & Trusted Proxies (P0-B)
- **Non-Root Edge Container:** `frontend` runs Nginx unprivileged as `uid=10001` (`8080`/`8443`) with read-only root filesystem, `cap_drop: [ALL]`, `no-new-privileges:true`, strict CSP (no `'unsafe-eval'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, and HTTPS-only HSTS.
- **Trusted Proxy Handling:** Uvicorn `--proxy-headers` and `ProxyHeadersMiddleware` trust `X-Forwarded-For`/`X-Forwarded-Proto` exclusively from validated `TRUSTED_PROXY_IPS` CIDRs (wildcard `*` forbidden in production), isolating direct peers from IP-spoofing rate-limit bypasses.
- **Production Network Segmentation (`docker-compose.prod.yml`):** Only `frontend` publishes host edge ports (`80`/`443`); `backend`, `postgres`, `redis`, and `minio` publish zero host ports (`postgres`/`redis`/`minio` reside on `internal: true` network `taskflow_data`).

## 7. Encrypted Backups, Object Lock & Least-Privilege DR (P0-C)
- **PostgreSQL PITR & Key Separation:** `postgres` uses dedicated `taskflow_backup` (`NOSUPERUSER`, `NOBYPASSRLS`, `NOREPLICATION`) and encrypts WAL segments + base backups pre-egress with `WALG_LIBSODIUM_KEY` (strictly independent of `JWT_SECRET_KEY` and DB passwords). Egress passes exclusively through `s3_egress_proxy` enforcing a strict `BACKUP_S3_ALLOW_HOSTS:PORT` allowlist.
- **MinIO Historical Versioning & Immutability:** `taskflow-attachments` enforces bucket versioning (`35d` noncurrent ILM) and exports `ListObjectVersions` + `DeleteMarkers` snapshots to `restic` (`AES-256-CTR` + `Poly1305`). Offsite writers are denied `DeleteObject` outside `minio-restic/locks/*`, and `COMPLIANCE` Object Lock protects `postgres/*` and `minio-restic/{data,snapshots,index,keys,config}` against host compromise.
