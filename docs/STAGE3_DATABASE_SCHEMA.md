# TaskFlow — Stage 3 Database Schema & RLS Policies (`0005_stage3_projects_issues`)

## 1. Altered Tables
- **`projects`:** Added `lead_id` (FK `users.id`), `category`, `visibility`, `status`, `start_date`, `target_date`, `created_by_id` (FK `users.id`), `next_issue_number` (`INTEGER NOT NULL DEFAULT 0`), `archived_at` (`TIMESTAMPTZ NULL`), plus indexes `ix_projects_lead_id` and `ix_projects_org_status`.
  - **Atomic Issue Numbering:** Executed via `UPDATE projects SET next_issue_number = next_issue_number + 1 WHERE id = :pid AND organization_id = :org_id AND deleted_at IS NULL AND is_archived = false RETURNING next_issue_number, key` so concurrent inserts serialize safely at the PostgreSQL row lock without collisions.

## 2. New Tenant-Isolated Tables (All Enable & Force RLS)
| Table | Purpose | Unique / Check Constraints | Indexes |
| :--- | :--- | :--- | :--- |
| `labels` | Project labels | `UNIQUE(project_id, name)`, `uq_labels_project_lower_name` | `(organization_id, project_id)` |
| `components` | Project components | `UNIQUE(project_id, name)`, `uq_components_project_lower_name` | `(organization_id, project_id)` |
| `issues` | Work items | `UNIQUE(organization_id, issue_key)`, `UNIQUE(project_id, issue_number)`, `parent_id <> id`, non-negative estimates | `ix_issues_org_project_status`, `assignee`, `parent`, `due`, `updated`, GIN `ix_issues_fts_idx` |
| `issue_links` | Non-hierarchical links | `source_issue_id <> target_issue_id`, `UNIQUE(source_issue_id, target_issue_id, link_type)` | `ix_issue_links_source`, `ix_issue_links_target` |
| `issue_labels` | Issue ↔ Label M:N | `UNIQUE(issue_id, label_id)` | `issue_id`, `label_id` |
| `issue_components` | Issue ↔ Component M:N | `UNIQUE(issue_id, component_id)` | `issue_id`, `component_id` |
| `custom_field_definitions` | Typed custom field schema | `UNIQUE(project_id, field_key)` | `(organization_id, project_id, is_archived)` |
| `issue_custom_field_values` | Typed custom field values | `UNIQUE(issue_id, field_id)` | `(organization_id, project_id)`, `issue_id`, `field_id` |
| `issue_comments` | `INTERNAL`/`EXTERNAL` comments | Soft-delete flags | `(issue_id, visibility, created_at)` |
| `issue_history` | Append-only audit timeline | `UPDATE`/`DELETE` revoked from `taskflow_app` & `taskflow_superadmin` | `(issue_id, created_at)`, `(organization_id, project_id)` |

## 3. PostgreSQL Row-Level Security Policy Applied to All 10 Tables
```sql
ALTER TABLE public.<table> ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.<table> FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.<table>
USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
```
No `app.rls_bypass` GUC exists; missing or invalid `app.current_org_id` fails closed.

## 4. New `SECURITY DEFINER` Function (`public.tf_list_my_issues`)
- **Justification:** Supports cross-organization `GET /api/v1/users/me/issues?scope=...` (assigned/reported/all) without weakening table RLS or trusting caller-supplied UUIDs.
- **Security Controls:** Owned by `taskflow_rls_fn` (`NOLOGIN BYPASSRLS`), pinned `SET search_path = pg_catalog, public, internal_security`, cryptographically verifies `p_access_token` via `internal_security.verify_access_token_jwt`, requires `organizations.status = 'ACTIVE'`, `organization_memberships.status = 'ACTIVE'`, and project membership (`ORG_OWNER`/`ORG_ADMIN` or explicit `project_memberships`). `EXECUTE` granted strictly to `taskflow_app` (`REVOKE ALL FROM PUBLIC, taskflow_superadmin`).
