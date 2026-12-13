"""Stage 7D: automation rules, transactional outbox, execution history, RLS, and worker discovery.

Revision ID: 0014_stage7d_automation
Revises: 0013_stage7a_reports
Create Date: 2026-12-13 18:57:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0014_stage7d_automation"
down_revision: Union[str, None] = "0013_stage7a_reports"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAGE7D_RLS_TABLES = (
    "automation_rules",
    "automation_outbox",
    "automation_executions",
)


def upgrade() -> None:
    op.create_table(
        "automation_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(140), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("priority_order", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("trigger_event", sa.String(60), nullable=False),
        sa.Column("condition_json", sa.JSON(), nullable=False),
        sa.Column("actions_json", sa.JSON(), nullable=False),
        sa.Column("execution_scope", sa.String(24), nullable=False, server_default="ALL_ISSUES"),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("disabled_reason", sa.String(255), nullable=True),
        sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "trigger_event IN ('ISSUE_CREATED', 'ISSUE_UPDATED', 'ISSUE_STATUS_CHANGED', "
            "'ISSUE_ASSIGNED', 'ISSUE_PRIORITY_CHANGED', 'ISSUE_DUE_DATE_CHANGED', 'COMMENT_CREATED')",
            name="ck_automation_rules_trigger_valid",
        ),
        sa.CheckConstraint(
            "execution_scope IN ('ALL_ISSUES', 'EXTERNAL_ONLY')",
            name="ck_automation_rules_scope_valid",
        ),
        sa.CheckConstraint("consecutive_failures >= 0", name="ck_automation_rules_failures_nonneg"),
    )
    op.create_index("ix_automation_rules_org_id", "automation_rules", ["organization_id"])
    op.create_index("ix_automation_rules_project_id", "automation_rules", ["project_id"])
    op.create_index(
        "ix_automation_rules_match",
        "automation_rules",
        ["organization_id", "trigger_event", "is_enabled", "priority_order"],
    )
    op.create_index("ix_automation_rules_org_proj", "automation_rules", ["organization_id", "project_id"])

    op.create_table(
        "automation_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("aggregate_type", sa.String(40), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("idempotency_key", sa.String(180), nullable=False, unique=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("causation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("visited_rule_ids_json", sa.JSON(), nullable=False),
        sa.Column("source_type", sa.String(20), nullable=False, server_default="USER"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED', 'DEAD_LETTER')",
            name="ck_automation_outbox_status_valid",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_automation_outbox_attempt_nonneg"),
        sa.CheckConstraint("depth >= 0", name="ck_automation_outbox_depth_nonneg"),
    )
    op.create_index("ix_automation_outbox_org_id", "automation_outbox", ["organization_id"])
    op.create_index("ix_automation_outbox_project_id", "automation_outbox", ["project_id"])
    op.create_index("ix_automation_outbox_event_type", "automation_outbox", ["event_type"])
    op.create_index("ix_automation_outbox_actor_id", "automation_outbox", ["actor_user_id"])
    op.create_index("ix_automation_outbox_poll", "automation_outbox", ["status", "available_at"])
    op.create_index(
        "ix_automation_outbox_org_status",
        "automation_outbox",
        ["organization_id", "status", "created_at"],
    )

    op.create_table(
        "automation_executions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("automation_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "outbox_event_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("automation_outbox.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "issue_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("issues.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("correlation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actions_summary_json", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('SUCCEEDED', 'PARTIAL_FAILURE', 'FAILED', 'SKIPPED_CONDITION', "
            "'BLOCKED_DEPTH', 'BLOCKED_LOOP', 'BLOCKED_RATE_LIMIT', 'DEAD_LETTER')",
            name="ck_automation_exec_status_valid",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "rule_id",
            "outbox_event_id",
            name="uq_automation_exec_org_rule_event",
        ),
    )
    op.create_index("ix_automation_exec_org_id", "automation_executions", ["organization_id"])
    op.create_index("ix_automation_exec_project_id", "automation_executions", ["project_id"])
    op.create_index("ix_automation_exec_rule_id", "automation_executions", ["rule_id"])
    op.create_index("ix_automation_exec_outbox_id", "automation_executions", ["outbox_event_id"])
    op.create_index("ix_automation_exec_issue_id", "automation_executions", ["issue_id"])
    op.create_index(
        "ix_automation_exec_rule_created",
        "automation_executions",
        ["rule_id", "created_at"],
    )
    op.create_index(
        "ix_automation_exec_org_created",
        "automation_executions",
        ["organization_id", "created_at"],
    )

    if op.get_bind().dialect.name == "postgresql":
        for tbl in STAGE7D_RLS_TABLES:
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
            op.execute(f"REVOKE ALL ON TABLE public.{tbl} FROM PUBLIC, taskflow_superadmin;")
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{tbl} TO taskflow_app;")

        # Least-privilege SECURITY DEFINER UUID discovery ONLY for taskflow_superadmin
        op.execute("GRANT SELECT ON public.automation_outbox TO taskflow_rls_fn;")
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.tf_worker_pending_automation_orgs(p_stale_before TIMESTAMPTZ)
            RETURNS TABLE (organization_id UUID)
            LANGUAGE sql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
                SELECT DISTINCT o.organization_id
                FROM public.automation_outbox o
                WHERE (o.status IN ('PENDING', 'FAILED') AND o.available_at <= pg_catalog.clock_timestamp())
                   OR (
                       o.status = 'PROCESSING'
                       AND (
                           o.locked_at IS NULL
                           OR o.locked_at < COALESCE(
                               p_stale_before,
                               pg_catalog.clock_timestamp() - interval '120 seconds'
                           )
                       )
                   );
            $$;
            """
        )
        op.execute(
            "ALTER FUNCTION public.tf_worker_pending_automation_orgs(TIMESTAMPTZ) OWNER TO taskflow_rls_fn;"
        )
        op.execute(
            "REVOKE ALL ON FUNCTION public.tf_worker_pending_automation_orgs(TIMESTAMPTZ) FROM PUBLIC, taskflow_app;"
        )
        op.execute(
            "GRANT EXECUTE ON FUNCTION public.tf_worker_pending_automation_orgs(TIMESTAMPTZ) TO taskflow_superadmin;"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.tf_worker_pending_automation_orgs(TIMESTAMPTZ);")
        op.execute("REVOKE SELECT ON public.automation_outbox FROM taskflow_rls_fn;")
        for tbl in reversed(STAGE7D_RLS_TABLES):
            op.execute(f"REVOKE ALL ON TABLE public.{tbl} FROM taskflow_app;")
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{tbl};")

    op.drop_index("ix_automation_exec_org_created", table_name="automation_executions")
    op.drop_index("ix_automation_exec_rule_created", table_name="automation_executions")
    op.drop_index("ix_automation_exec_issue_id", table_name="automation_executions")
    op.drop_index("ix_automation_exec_outbox_id", table_name="automation_executions")
    op.drop_index("ix_automation_exec_rule_id", table_name="automation_executions")
    op.drop_index("ix_automation_exec_project_id", table_name="automation_executions")
    op.drop_index("ix_automation_exec_org_id", table_name="automation_executions")
    op.drop_table("automation_executions")

    op.drop_index("ix_automation_outbox_org_status", table_name="automation_outbox")
    op.drop_index("ix_automation_outbox_poll", table_name="automation_outbox")
    op.drop_index("ix_automation_outbox_actor_id", table_name="automation_outbox")
    op.drop_index("ix_automation_outbox_event_type", table_name="automation_outbox")
    op.drop_index("ix_automation_outbox_project_id", table_name="automation_outbox")
    op.drop_index("ix_automation_outbox_org_id", table_name="automation_outbox")
    op.drop_table("automation_outbox")

    op.drop_index("ix_automation_rules_org_proj", table_name="automation_rules")
    op.drop_index("ix_automation_rules_match", table_name="automation_rules")
    op.drop_index("ix_automation_rules_project_id", table_name="automation_rules")
    op.drop_index("ix_automation_rules_org_id", table_name="automation_rules")
    op.drop_table("automation_rules")
