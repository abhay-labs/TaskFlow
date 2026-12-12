"""Stage 3: Project settings, atomic issue numbering, core issue engine, hierarchy, links, labels, components, custom fields, comments, append-only history, FTS, and RLS.

Revision ID: 0005_stage3_projects_issues
Revises: 0004_stage2_fn_auth_hardening
Create Date: 2026-12-12 13:15:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0005_stage3_projects_issues"
down_revision: Union[str, None] = "0004_stage2_fn_auth_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAGE3_MUTABLE_RLS_TABLES = [
    "labels",
    "components",
    "issues",
    "issue_links",
    "issue_labels",
    "issue_components",
    "custom_field_definitions",
    "issue_custom_field_values",
    "issue_comments",
]
STAGE3_ALL_RLS_TABLES = STAGE3_MUTABLE_RLS_TABLES + ["issue_history"]


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. Extend Stage 2 projects table with Stage 3 lifecycle & atomic counter fields (batch_alter works on PG & SQLite)
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(sa.Column("lead_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.add_column(
            sa.Column("category", sa.String(length=40), nullable=False, server_default="SOFTWARE")
        )
        batch_op.add_column(
            sa.Column("visibility", sa.String(length=20), nullable=False, server_default="PRIVATE")
        )
        batch_op.add_column(
            sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE")
        )
        batch_op.add_column(sa.Column("start_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("target_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.add_column(
            sa.Column("next_issue_number", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_projects_lead_id", "users", ["lead_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_projects_created_by_id", "users", ["created_by_id"], ["id"], ondelete="SET NULL"
        )
    op.create_index("ix_projects_lead_id", "projects", ["lead_id"])
    op.create_index("ix_projects_org_status", "projects", ["organization_id", "status", "is_archived"])

    # 2. Labels
    op.create_table(
        "labels",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("color", sa.String(length=20), nullable=False, server_default="#6366f1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_labels_project_name"),
    )
    op.create_index("ix_labels_org_id", "labels", ["organization_id"])
    op.create_index("ix_labels_project_id", "labels", ["project_id"])
    op.create_index("ix_labels_org_project", "labels", ["organization_id", "project_id"])

    # 3. Components
    op.create_table(
        "components",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("lead_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_components_project_name"),
    )
    op.create_index("ix_components_org_id", "components", ["organization_id"])
    op.create_index("ix_components_project_id", "components", ["project_id"])
    op.create_index("ix_components_org_project", "components", ["organization_id", "project_id"])

    # 4. Issues
    op.create_table(
        "issues",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_number", sa.Integer(), nullable=False),
        sa.Column("issue_key", sa.String(length=24), nullable=False),
        sa.Column("issue_type", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="OPEN"),
        sa.Column("priority", sa.String(length=20), nullable=False, server_default="MEDIUM"),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("reporter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assignee_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("parent_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="SET NULL"), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("original_estimate_minutes", sa.Integer(), nullable=True),
        sa.Column("remaining_estimate_minutes", sa.Integer(), nullable=True),
        sa.Column("time_spent_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "issue_key", name="uq_issues_org_key"),
        sa.UniqueConstraint("project_id", "issue_number", name="uq_issues_project_number"),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_issues_no_self_parent"),
        sa.CheckConstraint("original_estimate_minutes IS NULL OR original_estimate_minutes >= 0", name="ck_issues_orig_est_nonneg"),
        sa.CheckConstraint("remaining_estimate_minutes IS NULL OR remaining_estimate_minutes >= 0", name="ck_issues_rem_est_nonneg"),
        sa.CheckConstraint("time_spent_minutes >= 0", name="ck_issues_time_spent_nonneg"),
    )
    op.create_index("ix_issues_org_id", "issues", ["organization_id"])
    op.create_index("ix_issues_project_id", "issues", ["project_id"])
    op.create_index("ix_issues_issue_key", "issues", ["issue_key"])
    op.create_index("ix_issues_reporter_id", "issues", ["reporter_id"])
    op.create_index("ix_issues_assignee_id", "issues", ["assignee_id"])
    op.create_index("ix_issues_parent_id", "issues", ["parent_id"])
    op.create_index("ix_issues_org_project_status", "issues", ["organization_id", "project_id", "status", "is_archived"])
    op.create_index("ix_issues_project_assignee", "issues", ["project_id", "assignee_id"])
    op.create_index("ix_issues_project_parent", "issues", ["project_id", "parent_id"])
    op.create_index("ix_issues_project_due", "issues", ["project_id", "due_date"])
    op.create_index("ix_issues_project_updated", "issues", ["project_id", "updated_at"])

    # 5. Issue Links
    op.create_table(
        "issue_links",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("link_type", sa.String(length=24), nullable=False),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source_issue_id <> target_issue_id", name="ck_issue_links_no_self"),
        sa.UniqueConstraint("source_issue_id", "target_issue_id", "link_type", name="uq_issue_link_pair"),
    )
    op.create_index("ix_issue_links_org_id", "issue_links", ["organization_id"])
    op.create_index("ix_issue_links_source", "issue_links", ["source_issue_id"])
    op.create_index("ix_issue_links_target", "issue_links", ["target_issue_id"])

    # 6. Issue Labels & Issue Components
    op.create_table(
        "issue_labels",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label_id", sa.Uuid(as_uuid=True), sa.ForeignKey("labels.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("issue_id", "label_id", name="uq_issue_label_pair"),
    )
    op.create_index("ix_issue_labels_org_id", "issue_labels", ["organization_id"])
    op.create_index("ix_issue_labels_issue_id", "issue_labels", ["issue_id"])
    op.create_index("ix_issue_labels_label_id", "issue_labels", ["label_id"])

    op.create_table(
        "issue_components",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("component_id", sa.Uuid(as_uuid=True), sa.ForeignKey("components.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("issue_id", "component_id", name="uq_issue_component_pair"),
    )
    op.create_index("ix_issue_components_org_id", "issue_components", ["organization_id"])
    op.create_index("ix_issue_components_issue_id", "issue_components", ["issue_id"])
    op.create_index("ix_issue_components_component_id", "issue_components", ["component_id"])

    # 7. Custom Field Definitions & Typed Issue Values
    op.create_table(
        "custom_field_definitions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("field_key", sa.String(length=64), nullable=False),
        sa.Column("field_type", sa.String(length=24), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("options_json", sa.JSON(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
    )
    op.create_index("ix_custom_field_defs_org_id", "custom_field_definitions", ["organization_id"])
    op.create_index("ix_custom_field_defs_project_id", "custom_field_definitions", ["project_id"])
    op.create_index(
        "ix_custom_fields_org_project",
        "custom_field_definitions",
        ["organization_id", "project_id", "is_archived"],
    )

    op.create_table(
        "issue_custom_field_values",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_id", sa.Uuid(as_uuid=True), sa.ForeignKey("custom_field_definitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("value_number", sa.Float(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("value_boolean", sa.Boolean(), nullable=True),
        sa.Column("value_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("issue_id", "field_id", name="uq_issue_custom_field_value"),
    )
    op.create_index("ix_issue_cfv_org_id", "issue_custom_field_values", ["organization_id"])
    op.create_index("ix_issue_cfv_project_id", "issue_custom_field_values", ["project_id"])
    op.create_index("ix_issue_cfv_issue_id", "issue_custom_field_values", ["issue_id"])
    op.create_index("ix_issue_cfv_field_id", "issue_custom_field_values", ["field_id"])
    op.create_index("ix_issue_cfv_org_project", "issue_custom_field_values", ["organization_id", "project_id"])

    # 8. Issue Comments
    op.create_table(
        "issue_comments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("visibility", sa.String(length=20), nullable=False, server_default="INTERNAL"),
        sa.Column("is_edited", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_issue_comments_org_id", "issue_comments", ["organization_id"])
    op.create_index("ix_issue_comments_project_id", "issue_comments", ["project_id"])
    op.create_index("ix_issue_comments_issue_id", "issue_comments", ["issue_id"])
    op.create_index("ix_issue_comments_author_id", "issue_comments", ["author_id"])
    op.create_index(
        "ix_issue_comments_issue_vis_created",
        "issue_comments",
        ["issue_id", "visibility", "created_at"],
    )

    # 9. Issue History (Append-Only)
    op.create_table(
        "issue_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("field_name", sa.String(length=60), nullable=True),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("visibility", sa.String(length=20), nullable=False, server_default="EXTERNAL"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_issue_history_org_id", "issue_history", ["organization_id"])
    op.create_index("ix_issue_history_project_id", "issue_history", ["project_id"])
    op.create_index("ix_issue_history_issue_id", "issue_history", ["issue_id"])
    op.create_index("ix_issue_history_actor_id", "issue_history", ["actor_id"])
    op.create_index("ix_issue_history_event_type", "issue_history", ["event_type"])
    op.create_index("ix_issue_history_issue_created", "issue_history", ["issue_id", "created_at"])
    op.create_index("ix_issue_history_org_project", "issue_history", ["organization_id", "project_id"])

    if dialect != "postgresql":
        return

    # 10. PostgreSQL case-insensitive uniqueness + GIN Full-Text Search index
    op.execute(
        "CREATE UNIQUE INDEX uq_labels_project_lower_name ON public.labels (project_id, lower(name));"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_components_project_lower_name ON public.components (project_id, lower(name));"
    )
    op.execute(
        """
        CREATE INDEX ix_issues_fts_idx ON public.issues
        USING GIN (to_tsvector('english', coalesce(issue_key, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(description, '')));
        """
    )

    # 11. Fail-closed PostgreSQL Row-Level Security on ALL 10 new tenant tables
    for tbl in STAGE3_ALL_RLS_TABLES:
        op.execute(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE public.{tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{tbl};")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON public.{tbl}
            USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
            WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
            """
        )

    # 12. Strict role privileges (`taskflow_app` vs `taskflow_superadmin` vs `PUBLIC`)
    for tbl in STAGE3_MUTABLE_RLS_TABLES:
        op.execute(f"REVOKE ALL ON TABLE public.{tbl} FROM PUBLIC, taskflow_superadmin;")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{tbl} TO taskflow_app;")

    # Append-only immutability at DB grant layer for `issue_history`
    op.execute("REVOKE ALL ON TABLE public.issue_history FROM PUBLIC, taskflow_app, taskflow_superadmin;")
    op.execute("GRANT SELECT, INSERT ON TABLE public.issue_history TO taskflow_app;")

    # 13. Tightly scoped JWT-bound SECURITY DEFINER routine for cross-org `GET /api/v1/users/me/issues`
    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO taskflow_rls_fn;")
    op.execute("GRANT SELECT ON public.issues TO taskflow_rls_fn;")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_list_my_issues(
            p_access_token TEXT,
            p_scope VARCHAR(20) DEFAULT 'assigned'
        )
        RETURNS TABLE (
            issue_id UUID,
            organization_id UUID,
            project_id UUID,
            project_key VARCHAR(10),
            project_name VARCHAR(120),
            issue_number INT,
            issue_key VARCHAR(24),
            issue_type VARCHAR(20),
            status VARCHAR(20),
            priority VARCHAR(20),
            summary VARCHAR(255),
            reporter_id UUID,
            assignee_id UUID,
            due_date DATE,
            updated_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        STABLE
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_user_id UUID;
            v_scope VARCHAR(20);
        BEGIN
            SELECT v.user_id INTO v_user_id
            FROM internal_security.verify_access_token_jwt(p_access_token) v;

            v_scope := COALESCE(lower(p_scope), 'assigned');
            IF v_scope NOT IN ('assigned', 'reported', 'all') THEN
                RAISE EXCEPTION 'Invalid issue scope filter' USING ERRCODE = '22023';
            END IF;

            RETURN QUERY
            SELECT
                i.id,
                i.organization_id,
                i.project_id,
                p.key,
                p.name,
                i.issue_number,
                i.issue_key,
                i.issue_type,
                i.status,
                i.priority,
                i.summary,
                i.reporter_id,
                i.assignee_id,
                i.due_date,
                i.updated_at,
                i.created_at
            FROM public.issues i
            JOIN public.projects p ON p.id = i.project_id AND p.organization_id = i.organization_id
            JOIN public.organizations o ON o.id = i.organization_id
            JOIN public.organization_memberships om
                ON om.organization_id = o.id AND om.user_id = v_user_id AND om.status = 'ACTIVE'
            LEFT JOIN public.project_memberships pm
                ON pm.project_id = p.id AND pm.user_id = v_user_id
            WHERE o.deleted_at IS NULL
              AND o.status = 'ACTIVE'
              AND p.deleted_at IS NULL
              AND p.is_archived = false
              AND i.deleted_at IS NULL
              AND i.is_archived = false
              AND (
                  pm.id IS NOT NULL
                  OR om.role IN ('ORG_OWNER', 'ORG_ADMIN')
              )
              AND (
                  (v_scope = 'assigned' AND i.assignee_id = v_user_id)
                  OR (v_scope = 'reported' AND i.reporter_id = v_user_id)
                  OR (v_scope = 'all' AND (i.assignee_id = v_user_id OR i.reporter_id = v_user_id))
              )
            ORDER BY i.updated_at DESC
            LIMIT 200;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_list_my_issues(TEXT, VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_list_my_issues(TEXT, VARCHAR) FROM PUBLIC, taskflow_superadmin;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_my_issues(TEXT, VARCHAR) TO taskflow_app;")
    op.execute("REVOKE CREATE ON SCHEMA public FROM taskflow_rls_fn;")


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.tf_list_my_issues(TEXT, VARCHAR);")
        op.execute("REVOKE SELECT ON public.issues FROM taskflow_rls_fn;")
        op.execute("DROP INDEX IF EXISTS public.ix_issues_fts_idx;")
        op.execute("DROP INDEX IF EXISTS public.uq_components_project_lower_name;")
        op.execute("DROP INDEX IF EXISTS public.uq_labels_project_lower_name;")

    op.drop_table("issue_history")
    op.drop_table("issue_comments")
    op.drop_table("issue_custom_field_values")
    op.drop_table("custom_field_definitions")
    op.drop_table("issue_components")
    op.drop_table("issue_labels")
    op.drop_table("issue_links")
    op.drop_table("issues")
    op.drop_table("components")
    op.drop_table("labels")

    op.drop_index("ix_projects_org_status", table_name="projects")
    op.drop_index("ix_projects_lead_id", table_name="projects")
    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_constraint("fk_projects_created_by_id", type_="foreignkey")
        batch_op.drop_constraint("fk_projects_lead_id", type_="foreignkey")
        batch_op.drop_column("archived_at")
        batch_op.drop_column("next_issue_number")
        batch_op.drop_column("created_by_id")
        batch_op.drop_column("target_date")
        batch_op.drop_column("start_date")
        batch_op.drop_column("status")
        batch_op.drop_column("visibility")
        batch_op.drop_column("category")
        batch_op.drop_column("lead_id")
