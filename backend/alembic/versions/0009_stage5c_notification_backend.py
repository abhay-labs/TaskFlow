"""Stage 5C: Notification outbox, notifications inbox, preferences, RLS, and worker org discovery.

Revision ID: 0009_stage5c_notifications
Revises: 0008_stage5b_comments_mentions
Create Date: 2026-12-12 20:30:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0009_stage5c_notifications"
down_revision: Union[str, None] = "0008_stage5b_comments_mentions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAGE5C_RLS_TABLES = [
    "notification_outbox",
    "notifications",
    "notification_preferences",
]


def upgrade() -> None:
    # 1. Transactional Notification Outbox
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("aggregate_type", sa.String(length=40), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=180), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_notification_outbox_idem"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED', 'DEAD_LETTER')",
            name="ck_notification_outbox_status_valid",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_notification_outbox_attempt_nonneg"),
    )
    op.create_index("ix_notification_outbox_org_id", "notification_outbox", ["organization_id"])
    op.create_index("ix_notification_outbox_event_type", "notification_outbox", ["event_type"])
    op.create_index("ix_notification_outbox_actor_id", "notification_outbox", ["actor_user_id"])
    op.create_index("ix_notification_outbox_poll", "notification_outbox", ["status", "available_at"])
    op.create_index(
        "ix_notification_outbox_org_status",
        "notification_outbox",
        ["organization_id", "status", "created_at"],
    )

    # 2. Notifications Inbox Table
    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipient_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.String(length=500), nullable=False),
        sa.Column("resource_type", sa.String(length=40), nullable=False),
        sa.Column("resource_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "project_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "issue_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("issues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "comment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("issue_comments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("visibility", sa.String(length=20), nullable=False, server_default="EXTERNAL"),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=180), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("recipient_user_id", "idempotency_key", name="uq_notifications_recipient_idem"),
    )
    op.create_index("ix_notifications_org_id", "notifications", ["organization_id"])
    op.create_index("ix_notifications_recipient_user_id", "notifications", ["recipient_user_id"])
    op.create_index("ix_notifications_actor_user_id", "notifications", ["actor_user_id"])
    op.create_index("ix_notifications_event_type", "notifications", ["event_type"])
    op.create_index("ix_notifications_project_id", "notifications", ["project_id"])
    op.create_index("ix_notifications_issue_id", "notifications", ["issue_id"])
    op.create_index(
        "ix_notifications_org_recipient_read_created",
        "notifications",
        ["organization_id", "recipient_user_id", "is_read", "created_at"],
    )

    # 3. Per-User Notification Preferences
    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("preferences_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_notification_prefs_org_user"),
    )
    op.create_index("ix_notification_prefs_org_id", "notification_preferences", ["organization_id"])
    op.create_index("ix_notification_prefs_user_id", "notification_preferences", ["user_id"])

    if op.get_bind().dialect.name == "postgresql":
        for tbl in STAGE5C_RLS_TABLES:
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

        # Grant strictly SELECT on notification_outbox + least-privilege UUID discovery ONLY to taskflow_superadmin
        op.execute("GRANT SELECT ON public.notification_outbox TO taskflow_rls_fn;")
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.tf_worker_pending_outbox_orgs(p_stale_before TIMESTAMPTZ)
            RETURNS TABLE (organization_id UUID)
            LANGUAGE sql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
                SELECT DISTINCT o.organization_id
                FROM public.notification_outbox o
                WHERE (o.status IN ('PENDING', 'FAILED') AND o.available_at <= pg_catalog.clock_timestamp())
                   OR (
                       o.status = 'PROCESSING'
                       AND (
                           o.locked_at IS NULL
                           OR o.locked_at < COALESCE(
                               p_stale_before,
                               pg_catalog.clock_timestamp() - interval '300 seconds'
                           )
                       )
                   );
            $$;
            """
        )
        op.execute("ALTER FUNCTION public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ) OWNER TO taskflow_rls_fn;")
        op.execute("REVOKE ALL ON FUNCTION public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ) FROM PUBLIC, taskflow_app;")
        op.execute("GRANT EXECUTE ON FUNCTION public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ) TO taskflow_superadmin;")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.tf_worker_pending_outbox_orgs(TIMESTAMPTZ);")
        op.execute("REVOKE SELECT ON public.notification_outbox FROM taskflow_rls_fn;")
        for tbl in reversed(STAGE5C_RLS_TABLES):
            op.execute(f"REVOKE ALL ON TABLE public.{tbl} FROM taskflow_app;")
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{tbl};")

    op.drop_index("ix_notification_prefs_user_id", table_name="notification_preferences")
    op.drop_index("ix_notification_prefs_org_id", table_name="notification_preferences")
    op.drop_table("notification_preferences")

    op.drop_index("ix_notifications_org_recipient_read_created", table_name="notifications")
    op.drop_index("ix_notifications_issue_id", table_name="notifications")
    op.drop_index("ix_notifications_project_id", table_name="notifications")
    op.drop_index("ix_notifications_event_type", table_name="notifications")
    op.drop_index("ix_notifications_actor_user_id", table_name="notifications")
    op.drop_index("ix_notifications_recipient_user_id", table_name="notifications")
    op.drop_index("ix_notifications_org_id", table_name="notifications")
    op.drop_table("notifications")

    op.drop_index("ix_notification_outbox_org_status", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_poll", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_actor_id", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_event_type", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_org_id", table_name="notification_outbox")
    op.drop_table("notification_outbox")
