# TaskFlow — Multi-Tenant Data Isolation Strategy (PostgreSQL RLS + Least-Privilege Routines)

## 1. Defense-in-Depth Architecture
TaskFlow enforces tenant isolation at both the **Application Layer** (FastAPI dependencies `require_org_access` / `require_project_access` + explicit `WHERE organization_id = :org_id` in repositories) and the **Database Layer** (**PostgreSQL Row-Level Security** with zero custom-GUC bypasses).

## 2. Database Role Separation & Non-GUC RLS Enforcement (Migration `0003_stage2_rls_hardening`)
1. **Role Separation (No Superuser in Runtime Requests):**
   - `taskflow` (Migration/DDL owner): Owns schema and migrations (`MIGRATION_DATABASE_URL`); `NOSUPERUSER BYPASSRLS`. Never used by runtime application requests or Celery workers.
   - `taskflow_app` (Ordinary runtime & Celery role): `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` (`DATABASE_URL`). Subject to strict `FORCE ROW LEVEL SECURITY` on all 10 tenant tables and denied access to Super Admin routines.
   - `taskflow_superadmin` (Dedicated Super Admin app role): `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` (`SUPERADMIN_DATABASE_URL` via isolated `NullPool` sessions). Holds **no** direct table `SELECT`/`INSERT`/`UPDATE`/`DELETE` grants on tenant tables and may execute **only** audited `tf_sa_*` Super Admin routines after application-layer `user.is_superadmin` authorization.
   - `taskflow_rls_fn` (Internal routine definer): `NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS`. Cannot establish client connections; owns strictly parameterized `SECURITY DEFINER` routines with pinned `SET search_path = pg_catalog, public`.

2. **Strict Fail-Closed Tenant Context (`SET LOCAL app.current_org_id`):**
   - Custom GUC bypasses (`app.rls_bypass`, `app.allow_global_audit_insert`) and `set_rls_bypass()` were **eliminated completely** because custom placeholder GUCs (`app.*`) are `USERSET` by any database role (including `NOBYPASSRLS` roles).
   - Policy definition on all 10 tenant tables (`0003_stage2_rls_hardening.py`):
     ```sql
     CREATE POLICY tenant_isolation ON <table>
     USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
     WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
     ```
     *(On `organizations`, matched against `id`.)*
   - **Fail-Closed Guarantee:** Calling `SET LOCAL app.rls_bypass = 'on'` has **zero effect**. Unset, empty, or invalid `app.current_org_id` returns zero rows on `SELECT` and rejects writes under `WITH CHECK`. `audit_events` further revokes `UPDATE, DELETE` from `taskflow_app`.

3. **Narrow `SECURITY DEFINER` Bootstrap & Privileged Routines:**
   - **Callable by `taskflow_app` (narrowly scoped, no arbitrary tenant reads):**
     - `tf_insert_global_audit_event(...)`: Inserts system/auth `audit_events` strictly with `organization_id = NULL`.
     - `tf_list_user_memberships(p_user_id)`: Returns active org memberships solely for `p_user_id`.
     - `tf_list_user_projects(p_user_id)`: Returns explicitly assigned projects solely for `p_user_id`.
     - `tf_lookup_org_invite_by_token_hash(p_token_hash)` / `tf_lookup_project_invite_by_token_hash(p_token_hash)`: Exact 64-char SHA-256 `token_hash` equality lookup; all subsequent writes bind `SET LOCAL app.current_org_id` under normal RLS.
   - **Callable ONLY by `taskflow_superadmin` (explicit `REVOKE ALL` from `PUBLIC` and `taskflow_app`):**
     - `tf_sa_org_slug_exists(p_slug)`: Returns boolean slug availability prior to organization creation.
     - `tf_sa_list_all_organizations()`: Returns top-level organization metadata after recording `SUPERADMIN_ORG_DIRECTORY_READ`.

4. **Connection Pool & Celery Safety:**
   - `taskflow_app` pooled sessions exit transactions cleanly via `commit`/`rollback` + `clear_tenant_context(session)`, guaranteeing zero cross-request context retention.
   - `superadmin_session_scope()` uses `NullPool` under `taskflow_superadmin`, never sharing physical connections with the `taskflow_app` pool.
   - Celery tasks (`execute_tenant_org_digest`) use `taskflow_app` (`NullPool`) with explicit `set_tenant_context(session, org_id)`.

## 3. Chosen Design Limitations & Mitigations
- **Targeted `user_id` Bootstrap Lookups:** `tf_list_user_memberships(p_user_id)` and `tf_list_user_projects(p_user_id)` are callable by `taskflow_app`; if an SQL injection allowed calling those functions with another UUID, only org/project membership metadata (never teams, issues, audit logs, or directory tables) would be returned. Mitigated by parameterized SQLAlchemy queries and JWT `current_user.id` binding.
- **Process-Level Credential Boundary:** Separating `taskflow_superadmin` into `SUPERADMIN_DATABASE_URL` protects against SQL/ORM/session bugs on `DATABASE_URL`, though in a monolithic process that holds both URLs in memory, host-level arbitrary code execution would still possess both secrets. Can be isolated further into a separate admin service if required later.

## 4. Tables Exempt from `organization_id` RLS
| Table | Isolation Mechanism | Justification |
| :--- | :--- | :--- |
| `system_foundation_markers` | Foundation metadata only | Global schema bootstrap marker; holds zero tenant or user data. |
| `users`, `user_sessions`, `password_reset_tokens` | Scoped by authenticated `user_id` / email | Authentication, session verification, and password resets occur prior to organization selection. |
