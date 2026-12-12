"""Stage 5A: Attachments metadata table with PostgreSQL ENABLE & FORCE RLS.

Revision ID: 0007_stage5a_attachments
Revises: 0006_stage4_agile_boards
Create Date: 2026-12-12 16:05:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0007_stage5a_attachments"
down_revision: Union[str, None] = "0006_stage4_agile_boards"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attachments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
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
            "issue_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("issues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "uploader_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "deleted_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("storage_key", name="uq_attachments_storage_key"),
        sa.CheckConstraint("size_bytes > 0", name="ck_attachments_size_pos"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'READY', 'DELETED', 'PURGED')",
            name="ck_attachments_status_valid",
        ),
    )
    op.create_index("ix_attachments_org_id", "attachments", ["organization_id"])
    op.create_index("ix_attachments_project_id", "attachments", ["project_id"])
    op.create_index("ix_attachments_issue_id", "attachments", ["issue_id"])
    op.create_index("ix_attachments_uploader_id", "attachments", ["uploader_id"])
    op.create_index(
        "ix_attachments_issue_status",
        "attachments",
        ["organization_id", "issue_id", "status", "created_at"],
    )
    op.create_index(
        "ix_attachments_status_created",
        "attachments",
        ["status", "created_at"],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE public.attachments ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE public.attachments FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.attachments;")
        op.execute(
            """
            CREATE POLICY tenant_isolation ON public.attachments
            USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
            WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
            """
        )
        op.execute("REVOKE ALL ON TABLE public.attachments FROM PUBLIC, taskflow_superadmin;")
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.attachments TO taskflow_app;")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("REVOKE ALL ON TABLE public.attachments FROM taskflow_app;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.attachments;")
    op.drop_index("ix_attachments_status_created", table_name="attachments")
    op.drop_index("ix_attachments_issue_status", table_name="attachments")
    op.drop_index("ix_attachments_uploader_id", table_name="attachments")
    op.drop_index("ix_attachments_issue_id", table_name="attachments")
    op.drop_index("ix_attachments_project_id", table_name="attachments")
    op.drop_index("ix_attachments_org_id", table_name="attachments")
    op.drop_table("attachments")
