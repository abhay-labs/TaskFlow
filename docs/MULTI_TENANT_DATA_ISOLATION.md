# TaskFlow — Multi-Tenant Data Isolation Strategy (PostgreSQL RLS + App Scoping)

## 1. Defense-in-Depth Architecture
TaskFlow enforces tenant isolation at both the **Application Layer** (FastAPI dependencies `require_org_access` / `require_project_access` + explicit `WHERE organization_id = :org_id` in repositories) and the **Database Layer** (**PostgreSQL Row-Level Security**).

## 2. PostgreSQL RLS Implementation Rules
1. **Dedicated Runtime Role (`NOBYPASSRLS`):**
   - Migrations and DDL run under `taskflow` / `taskflow_migrator` (table owner).
   - FastAPI and Celery workers connect as `taskflow_app` created with `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`.
   - All 10 tenant-scoped tables enable **`ENABLE ROW LEVEL SECURITY`** AND **`FORCE ROW LEVEL SECURITY`** (`organizations`, `organization_settings`, `organization_memberships`, `organization_invitations`, `teams`, `team_members`, `projects`, `project_memberships`, `project_invitations`, `audit_events`).
2. **Fail-Closed Transaction-Scoped Context (`SET LOCAL`):**
   - Never use session-level `SET` on pooled connections.
   - Inside every tenant-scoped DB transaction (`set_tenant_context` in `app/database/session.py`), execute:
     ```sql
     SELECT set_config('app.rls_bypass', '', true);
     SELECT set_config('app.current_org_id', :org_id, true);
     ```
     (`is_local = true` equals `SET LOCAL`, automatically resetting on `COMMIT`/`ROLLBACK`.)
   - Policy definition implemented in `0002_stage2_identity_orgs_teams_rls.py`:
     ```sql
     CREATE POLICY tenant_isolation ON <table>
     USING (
       current_setting('app.rls_bypass', true) = 'on'
       OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
     )
     WITH CHECK (
       current_setting('app.rls_bypass', true) = 'on'
       OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
     );
     ```
     *(Using `NULLIF(..., '')::uuid` directly avoids PostgreSQL eager cast errors on empty strings during `OR` planning; `audit_events` permits global system auth inserts with `organization_id IS NULL` only when `app.allow_global_audit_insert = 'on'`, while `REVOKE UPDATE, DELETE ON audit_events FROM taskflow_app` makes audit logs append-only.)*
   - **Fail-Closed Guarantee:** If `app.current_org_id` is unset, empty, or invalid UUID, queries return zero rows on `SELECT` and fail `WITH CHECK` on `INSERT`/`UPDATE`/`DELETE`.
3. **Connection Pool Reuse Safety:**
   - Every async SQLAlchemy session exits its transaction cleanly (`commit`/`rollback`) and `get_db()` executes `clear_tenant_context(session)` (`SET LOCAL` empty strings), guaranteeing `app.current_org_id` never leaks to the next pooled request. Tenant DTOs/refreshes run before `commit()` so no post-commit `SELECT` happens without `SET LOCAL`.
   - Verified via `test_postgres_rls_connection_pool_reuse_and_superadmin_bypass` on real PostgreSQL `taskflow_test` (`pool_size=1, max_overflow=0`, identical `pg_backend_pid()` across Org A -> unset -> Org B).
4. **Celery Workers & Administrative Operations:**
   - **Celery Tasks:** Implemented in `app/workers/tasks.py` (`execute_tenant_org_digest` / `tenant_org_digest_task`), binding `set_tenant_context(session, org_id)` under `taskflow_app` (`NOBYPASSRLS`) and clearing context in `finally`.
   - **Super Admin / Cross-Org Operations:** Handled via `set_rls_bypass(db, True)` (`app.rls_bypass = 'on'`) strictly inside audited cross-org methods (`list_organizations_for_user`, `list_user_memberships`, `accept_invitation`, etc.) and cleared immediately afterward.

## 3. Tables Exempt from `organization_id` RLS (Explicit Justification)
| Table | Isolation Mechanism | Justification |
| :--- | :--- | :--- |
| `system_foundation_markers` | Foundation metadata only | Global schema bootstrap marker; holds zero tenant or user data. |
| `users`, `user_sessions`, `password_reset_tokens` | Scoped by `user_id` (`get_current_user` / email) | A user may belong to multiple organizations; login/refresh happens before choosing an organization context. |
| `organizations` | RLS on `id` (`org_tenant_isolation`) + `Membership` join | Accessible when `app.current_org_id = id` or explicit `app.rls_bypass = 'on'` during Super Admin org management / user org listing. |
| `organization_invitations`, `project_invitations` | RLS on `organization_id` + token-hash lookup under scoped `set_rls_bypass` | Invitee is not yet a member of the target organization when previewing/accepting an invitation token; email matching and single-use `accepted_at` prevent misuse. |
