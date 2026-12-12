# TaskFlow — Multi-Tenant Data Isolation Strategy (PostgreSQL RLS + Cryptographic Function Authorization)

## 1. Defense-in-Depth Architecture
TaskFlow enforces tenant isolation across **Application Layer** (`require_org_access` / `require_project_access` + repository `organization_id` filters), **Database Row-Level Security** (zero custom-GUC bypasses), and **Cryptographic Principal Verification** inside `SECURITY DEFINER` routines.

## 2. Database Role Separation & Non-GUC RLS Enforcement (Migrations `0003` + `0004`)
1. **Role Separation (No Superuser in Runtime Requests):**
   - `taskflow` (Migration/DDL owner): Owns database, schema, and migrations (`MIGRATION_DATABASE_URL`); `NOSUPERUSER BYPASSRLS`. Never used by runtime application requests or Celery workers.
   - `taskflow_app` (Ordinary runtime & Celery role): `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` (`DATABASE_URL`). Subject to strict `FORCE ROW LEVEL SECURITY` on all 10 tenant tables, denied access to `internal_security` schema, and denied execution on `tf_sa_*` Super Admin routines.
   - `taskflow_superadmin` (Dedicated Super Admin app role): `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` (`SUPERADMIN_DATABASE_URL` via isolated `NullPool` sessions). Holds **zero** direct table `SELECT`/`INSERT`/`UPDATE`/`DELETE` grants on tenant tables, and may execute **only** audited `tf_sa_*` Super Admin routines.
   - `taskflow_rls_fn` (Internal routine definer): `NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS`. Cannot establish client connections and cannot be assumed via `SET ROLE` by `taskflow_app` or `taskflow_superadmin`; owns strictly parameterized `SECURITY DEFINER` routines with pinned `SET search_path = pg_catalog, public[, internal_security]`.

2. **Strict Fail-Closed Tenant Context (`SET LOCAL app.current_org_id`):**
   - Custom GUC bypasses (`app.rls_bypass`, `app.allow_global_audit_insert`) and `set_rls_bypass()` were eliminated completely (`0003_stage2_rls_hardening`).
   - Policy definition on all 10 tenant tables:
     ```sql
     CREATE POLICY tenant_isolation ON <table>
     USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
     WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
     ```
     *(On `organizations`, matched against `id`.)*
   - Unset, empty, or invalid `app.current_org_id` fails closed (0 rows on `SELECT`, `WITH CHECK` error on writes). `audit_events` revokes `UPDATE, DELETE` from `taskflow_app` and `taskflow_superadmin`.

3. **Cryptographically Bound `SECURITY DEFINER` Routines (Migration `0004_stage2_fn_auth_hardening`):**
   - **No User-ID Parameter Trust & No User-Settable Identity GUC:** Arbitrary `p_user_id` bootstrap functions (`tf_list_user_memberships(UUID)`, `tf_list_user_projects(UUID)`) were dropped.
   - **Private Verification Key Schema (`internal_security`):** `internal_security.auth_secrets` is owned by `taskflow_rls_fn` with `REVOKE ALL` from `PUBLIC`, `taskflow_app`, and `taskflow_superadmin`. `internal_security.verify_access_token_jwt(p_access_token)` verifies the HS256 JWT signature (pure PostgreSQL RFC 2104 HMAC-SHA256), `iss`, `aud`, `type`, `exp`, active `users.is_active`, `users.is_superadmin`, and active non-revoked `user_sessions` directly inside PostgreSQL.
   - **Runtime Bootstrap Functions (`taskflow_app` only):**
     - `tf_list_my_memberships(p_access_token)` & `tf_list_my_projects(p_access_token)`: Extract verified `user_id` from `verify_access_token_jwt` and return only that authenticated user's active memberships/projects.
     - `tf_lookup_org_invite_by_token_hash(p_token_hash)` & `tf_lookup_project_invite_by_token_hash(p_token_hash)`: Enforce strict 64-hex SHA-256 regex (`^[0-9a-f]{64}$`), expose minimal invitation metadata (`LIMIT 1`), and require subsequent mutations to bind `SET LOCAL app.current_org_id`.
     - `tf_insert_global_audit_event(...)`: Enforces strict `p_action` allowlist (`USER_REGISTERED`, `LOGIN_*`, `LOGOUT`, `PASSWORD_*`, `SESSION_REVOKED`, `USER_PROFILE_UPDATED`), requires verified JWT `sub = p_actor_id` for authenticated global actions, and rejects any privileged/Super Admin audit actions (`ERRCODE 42501`).
   - **Super Admin Routines (`taskflow_superadmin` only; `REVOKE ALL` from `PUBLIC, taskflow_app`):**
     - `tf_sa_org_slug_exists(p_access_token, p_slug)`: Requires valid JWT belonging to an active `users.is_superadmin = true` account.
     - `tf_sa_list_all_organizations(p_access_token)`: Requires verified `SUPER_ADMIN` JWT and atomically writes `SUPERADMIN_ORG_DIRECTORY_READ` to `audit_events` inside the same PostgreSQL call.
     - `tf_sa_insert_global_audit_event(p_access_token, ...)`: Requires verified `SUPER_ADMIN` JWT, sets `actor_id` from the verified JWT, and restricts `p_action` to `USER_ACTIVATED`, `USER_DEACTIVATED`, `SUPERADMIN_ORG_DIRECTORY_READ`.

4. **Connection Pool & Celery Safety:**
   - `taskflow_app` pooled sessions clear `app.current_org_id` via transaction exit + `clear_tenant_context(session)`.
   - `superadmin_session_scope()` uses `NullPool` under `taskflow_superadmin`, isolated from the `taskflow_app` connection pool.
   - Celery tasks (`execute_tenant_org_digest`) execute under `taskflow_app` (`NullPool`) with explicit `set_tenant_context(session, org_id)`.

## 3. Chosen Design Limitations & Mitigations
- **Token-Verification Key Sync & Rotation (`0012_stage5e_jwt_keyring`):** `internal_security.auth_secrets` distinguishes `signing` (enforced single active key via `uq_internal_auth_secrets_one_signing`), time-bounded `verify` overlap keys (`expires_at > clock_timestamp()`), and `retired` keys, while `internal_security.auth_jwt_policy` stores expected `issuer` and `audience`. Changing `JWT_KEY_ID`, `JWT_SECRET_KEY`, `JWT_PREVIOUS_KEYS_JSON`, `JWT_ISSUER`, or `JWT_AUDIENCE` must be synchronized explicitly via `python -m app.modules.auth.jwt_keyring sync` (`MIGRATION_DATABASE_URL`). Production startup and `/health/ready` fail closed via non-secret digest RPC (`tf_check_jwt_keyring_status`) if PostgreSQL and FastAPI diverge.
- **Pre-Auth Audit Allowance (`LOGIN_FAILED` / `PASSWORD_RESET_*`):** Unauthenticated auth failures (`LOGIN_FAILED`, `LOGIN_BLOCKED`, `PASSWORD_RESET_REQUESTED`, `PASSWORD_RESET_COMPLETED`, `LOGOUT`, `REFRESH_TOKEN_REUSE_DETECTED`) cannot carry an active access token; `tf_insert_global_audit_event` restricts this unauthenticated branch strictly to those auth-lifecycle action names (`organization_id = NULL`) and rejects all other action types.
- **Process-Level Secret Boundary:** A single FastAPI process holds `DATABASE_URL` and `SUPERADMIN_DATABASE_URL` in memory; database-role separation stops SQL/ORM/pool bypasses while host RCE isolation relies on standard process hardening or splitting admin services later.

## 4. Tables Exempt from `organization_id` RLS
| Table | Isolation Mechanism | Justification |
| :--- | :--- | :--- |
| `system_foundation_markers` | Foundation metadata only | Global schema bootstrap marker; holds zero tenant or user data. |
| `users`, `user_sessions`, `password_reset_tokens` | Scoped by authenticated `user_id` / email | Authentication, session verification, and password resets occur prior to organization selection. |
