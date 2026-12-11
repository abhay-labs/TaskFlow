# TaskFlow — Multi-Tenant Data Isolation Strategy (PostgreSQL RLS + App Scoping)

## 1. Defense-in-Depth Architecture
TaskFlow enforces tenant isolation at both the **Application Layer** (FastAPI dependencies + explicit `WHERE organization_id = :org_id` in repositories) and the **Database Layer** (**PostgreSQL Row-Level Security**).

## 2. PostgreSQL RLS Implementation Rules
1. **Dedicated Runtime Role (`NOBYPASSRLS`):**
   - Migrations and DDL run under `taskflow_migrator` (table owner).
   - FastAPI and Celery workers connect as `taskflow_app` created with `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`.
   - All tenant-scoped tables enable **`ENABLE ROW LEVEL SECURITY`** AND **`FORCE ROW LEVEL SECURITY`**.
2. **Fail-Closed Transaction-Scoped Context (`SET LOCAL`):**
   - Never use session-level `SET` on pooled connections.
   - Inside every tenant-scoped DB transaction (`TenantSession`), execute:
     ```sql
     SELECT set_config('app.current_org_id', :org_id, true);
     ```
     (`is_local = true` equals `SET LOCAL`, automatically resetting on `COMMIT`/`ROLLBACK`.)
   - Policy definition on tenant-scoped tables:
     ```sql
     CREATE POLICY tenant_isolation_policy ON <table>
     USING (
       NULLIF(current_setting('app.current_org_id', true), '') IS NOT NULL
       AND organization_id = current_setting('app.current_org_id', true)::uuid
     )
     WITH CHECK (
       NULLIF(current_setting('app.current_org_id', true), '') IS NOT NULL
       AND organization_id = current_setting('app.current_org_id', true)::uuid
     );
     ```
   - **Fail-Closed Guarantee:** If `app.current_org_id` is unset, empty, or invalid UUID, queries return zero rows on `SELECT` and fail `WITH CHECK` on `INSERT`/`UPDATE`/`DELETE`.
3. **Connection Pool Reuse Safety:**
   - Every async SQLAlchemy session exits its transaction cleanly (`commit`/`rollback` on close), guaranteeing `app.current_org_id` never leaks to the next pooled request.
   - Automated tests explicitly verify pooled connection reuse across Org A → Org B → unset-context requests.
4. **Celery Workers & Administrative Operations:**
   - **Celery Tasks:** Every tenant task accepts `organization_id: str` and opens a `TenantSession(org_id)` setting `SET LOCAL app.current_org_id` before any query.
   - **Super Admin / Cross-Org Operations:** Handled via an explicit scoped bypass policy (`current_setting('app.rls_bypass', true) = 'on'`) permitted only inside audited Super Admin service methods (e.g., organization creation or global user lookup).

## 3. Tables Exempt from `organization_id` RLS (Explicit Justification)
| Table | Isolation Mechanism | Justification |
| :--- | :--- | :--- |
| `system_foundation_markers` | Foundation metadata only | Global schema bootstrap marker; holds zero tenant or user data. |
| `users`, `user_sessions`, `password_reset_tokens` | Scoped by `user_id` (`auth.uid`) | A user may belong to multiple organizations; login/refresh happens before choosing an organization context. |
| `organizations` | Scoped by `Membership` join or `is_superadmin` | Pre-selection listing requires reading organizations the user belongs to; creation is restricted to Super Admins. |
| `invitations` (acceptance lookup by token) | Token-hash match + user email verification | Invitee is not yet a member of the target organization when accepting an invitation token. |
