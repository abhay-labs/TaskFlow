"""Stage 5B: Threaded comments and project-scoped comment mentions with PostgreSQL FORCE RLS.

Revision ID: 0008_stage5b_comments_mentions
Revises: 0007_stage5a_attachments
Create Date: 2026-12-12 18:45:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0008_stage5b_comments_mentions"
down_revision: Union[str, None] = "0007_stage5a_attachments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend issue_comments safely with parent_comment_id and thread_depth (backfilling existing rows to depth 0)
    with op.batch_alter_table("issue_comments") as batch_op:
        batch_op.add_column(sa.Column("parent_comment_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.add_column(
            sa.Column("thread_depth", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.create_foreign_key(
            "fk_issue_comments_parent_comment_id",
            "issue_comments",
            ["parent_comment_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_issue_comments_depth_bounds",
            "thread_depth >= 0 AND thread_depth <= 4",
        )
        batch_op.create_check_constraint(
            "ck_issue_comments_no_self_parent",
            "parent_comment_id IS NULL OR parent_comment_id <> id",
        )
        batch_op.create_check_constraint(
            "ck_issue_comments_depth_parent_consistency",
            "(parent_comment_id IS NULL AND thread_depth = 0) OR (parent_comment_id IS NOT NULL AND thread_depth >= 1)",
        )
    op.create_index("ix_issue_comments_parent_comment_id", "issue_comments", ["parent_comment_id"])
    op.create_index(
        "ix_issue_comments_issue_parent_created",
        "issue_comments",
        ["issue_id", "parent_comment_id", "created_at"],
    )

    # 2. Create comment_mentions table
    op.create_table(
        "comment_mentions",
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
            "comment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("issue_comments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mentioned_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mentioning_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("comment_id", "mentioned_user_id", name="uq_comment_mentions_comment_user"),
    )
    op.create_index("ix_comment_mentions_org_id", "comment_mentions", ["organization_id"])
    op.create_index("ix_comment_mentions_project_id", "comment_mentions", ["project_id"])
    op.create_index("ix_comment_mentions_issue_id", "comment_mentions", ["issue_id"])
    op.create_index("ix_comment_mentions_comment_id", "comment_mentions", ["comment_id"])
    op.create_index("ix_comment_mentions_mentioned_user_id", "comment_mentions", ["mentioned_user_id"])
    op.create_index("ix_comment_mentions_mentioning_user_id", "comment_mentions", ["mentioning_user_id"])
    op.create_index(
        "ix_comment_mentions_org_user_created",
        "comment_mentions",
        ["organization_id", "mentioned_user_id", "created_at"],
    )
    op.create_index(
        "ix_comment_mentions_issue_comment",
        "comment_mentions",
        ["issue_id", "comment_id"],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE public.comment_mentions ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE public.comment_mentions FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.comment_mentions;")
        op.execute(
            """
            CREATE POLICY tenant_isolation ON public.comment_mentions
            USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
            WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
            """
        )
        op.execute("REVOKE ALL ON TABLE public.comment_mentions FROM PUBLIC, taskflow_superadmin;")
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.comment_mentions TO taskflow_app;")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("REVOKE ALL ON TABLE public.comment_mentions FROM taskflow_app;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.comment_mentions;")

    op.drop_index("ix_comment_mentions_issue_comment", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_org_user_created", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_mentioning_user_id", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_mentioned_user_id", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_comment_id", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_issue_id", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_project_id", table_name="comment_mentions")
    op.drop_index("ix_comment_mentions_org_id", table_name="comment_mentions")
    op.drop_table("comment_mentions")

    op.drop_index("ix_issue_comments_issue_parent_created", table_name="issue_comments")
    op.drop_index("ix_issue_comments_parent_comment_id", table_name="issue_comments")
    with op.batch_alter_table("issue_comments") as batch_op:
        batch_op.drop_constraint("ck_issue_comments_depth_parent_consistency", type_="check")
        batch_op.drop_constraint("ck_issue_comments_no_self_parent", type_="check")
        batch_op.drop_constraint("ck_issue_comments_depth_bounds", type_="check")
        batch_op.drop_constraint("fk_issue_comments_parent_comment_id", type_="foreignkey")
        batch_op.drop_column("thread_depth")
        batch_op.drop_column("parent_comment_id")
