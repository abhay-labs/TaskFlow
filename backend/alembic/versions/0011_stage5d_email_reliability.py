"""Stage 5D reliability hardening: email_delivery_logs lease, backoff, indexes, and RLS discovery fn.

Revision ID: 0011_stage5d_email_reliability
Revises: 0010_stage5d_email_delivery
Create Date: 2026-12-12 22:55:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0011_stage5d_email_reliability"
down_revision: Union[str, None] = "0010_stage5d_email_delivery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "email_delivery_logs",
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.add_column(
        "email_delivery_logs",
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_index(
        "ix_email_delivery_logs_poll",
        "email_delivery_logs",
        ["status", "available_at"],
    )
    op.create_index(
        "ix_email_delivery_logs_processing_lock",
        "email_delivery_logs",
        ["status", "locked_at"],
    )
    op.create_index(
        "ix_email_delivery_logs_org_poll",
        "email_delivery_logs",
        ["organization_id", "status", "available_at"],
    )

    if op.get_bind().dialect.name == "postgresql":
        # Grant strictly SELECT to SECURITY DEFINER owner role; never directly to taskflow_superadmin
        op.execute("GRANT SELECT ON public.email_delivery_logs TO taskflow_rls_fn;")
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.tf_worker_pending_email_logs_orgs(p_stale_before TIMESTAMPTZ)
            RETURNS TABLE (organization_id UUID)
            LANGUAGE sql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
                SELECT DISTINCT e.organization_id
                FROM public.email_delivery_logs e
                WHERE (
                    e.status IN ('PENDING', 'FAILED')
                    AND e.available_at <= pg_catalog.clock_timestamp()
                    AND COALESCE(e.last_error_code, '') NOT IN (
                        'email_notifications_disabled',
                        'smtp_unconfigured'
                    )
                )
                   OR (
                       e.status = 'PROCESSING'
                       AND (
                           e.locked_at IS NULL
                           OR e.locked_at < COALESCE(
                               p_stale_before,
                               pg_catalog.clock_timestamp() - interval '120 seconds'
                           )
                       )
                   );
            $$;
            """
        )
        op.execute(
            "ALTER FUNCTION public.tf_worker_pending_email_logs_orgs(TIMESTAMPTZ) OWNER TO taskflow_rls_fn;"
        )
        op.execute(
            "REVOKE ALL ON FUNCTION public.tf_worker_pending_email_logs_orgs(TIMESTAMPTZ) "
            "FROM PUBLIC, taskflow_app;"
        )
        op.execute(
            "GRANT EXECUTE ON FUNCTION public.tf_worker_pending_email_logs_orgs(TIMESTAMPTZ) "
            "TO taskflow_superadmin;"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.tf_worker_pending_email_logs_orgs(TIMESTAMPTZ);")
        op.execute("REVOKE SELECT ON public.email_delivery_logs FROM taskflow_rls_fn;")

    op.drop_index("ix_email_delivery_logs_org_poll", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_processing_lock", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_poll", table_name="email_delivery_logs")
    op.drop_column("email_delivery_logs", "locked_at")
    op.drop_column("email_delivery_logs", "available_at")
