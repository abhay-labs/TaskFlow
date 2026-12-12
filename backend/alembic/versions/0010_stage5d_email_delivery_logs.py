"""Stage 5D: Email delivery logs table, idempotency constraints, and PostgreSQL FORCE RLS.

Revision ID: 0010_stage5d_email_delivery
Revises: 0009_stage5c_notifications
Create Date: 2026-12-12 22:25:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0010_stage5d_email_delivery"
down_revision: Union[str, None] = "0009_stage5c_notifications"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "email_delivery_logs",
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
            "notification_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("notifications.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "actor_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.Column("email_type", sa.String(length=60), nullable=False),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("payload_context_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error_code", sa.String(length=120), nullable=True),
        sa.Column("provider_message_id", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=220), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_email_delivery_logs_idem"),
        sa.UniqueConstraint("notification_id", name="uq_email_delivery_logs_notification"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SENT', 'FAILED', 'DEAD_LETTER')",
            name="ck_email_delivery_logs_status_valid",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_email_delivery_logs_attempts_nonneg"),
    )
    op.create_index("ix_email_delivery_logs_org_id", "email_delivery_logs", ["organization_id"])
    op.create_index("ix_email_delivery_logs_recipient_user_id", "email_delivery_logs", ["recipient_user_id"])
    op.create_index("ix_email_delivery_logs_notification_id", "email_delivery_logs", ["notification_id"])
    op.create_index("ix_email_delivery_logs_email_type", "email_delivery_logs", ["email_type"])
    op.create_index(
        "ix_email_delivery_logs_org_status",
        "email_delivery_logs",
        ["organization_id", "status", "created_at"],
    )
    op.create_index(
        "ix_email_delivery_logs_org_created",
        "email_delivery_logs",
        ["organization_id", "created_at"],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE public.email_delivery_logs ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE public.email_delivery_logs FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.email_delivery_logs;")
        op.execute(
            """
            CREATE POLICY tenant_isolation ON public.email_delivery_logs
            USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
            WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
            """
        )
        op.execute("REVOKE ALL ON TABLE public.email_delivery_logs FROM PUBLIC, taskflow_superadmin;")
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.email_delivery_logs TO taskflow_app;")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("REVOKE ALL ON TABLE public.email_delivery_logs FROM taskflow_app;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.email_delivery_logs;")

    op.drop_index("ix_email_delivery_logs_org_created", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_org_status", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_email_type", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_notification_id", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_recipient_user_id", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_org_id", table_name="email_delivery_logs")
    op.drop_table("email_delivery_logs")
