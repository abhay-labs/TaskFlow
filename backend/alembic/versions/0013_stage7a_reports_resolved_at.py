"""Stage 7A: add resolved_at to issues, analytics indexes, and verifiable history backfill.

Revision ID: 0013_stage7a_reports
Revises: 0012_stage5e_jwt_keyring
Create Date: 2026-12-13 18:38:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0013_stage7a_reports"
down_revision: Union[str, None] = "0012_stage5e_jwt_keyring"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("issues", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_issues_org_proj_active_created",
        "issues",
        ["organization_id", "project_id", "deleted_at", "is_archived", "created_at"],
    )
    op.create_index(
        "ix_issues_org_proj_resolved",
        "issues",
        ["organization_id", "project_id", "resolved_at"],
    )
    op.create_index(
        "ix_issue_history_org_issue_evt_created",
        "issue_history",
        ["organization_id", "issue_id", "event_type", "created_at"],
    )

    # Carefully backfill resolved_at ONLY for currently-DONE issues that have an actual
    # historical STATUS_CHANGED transition into a DONE-category workflow status.
    # Never invent timestamps when reliable historical evidence is unavailable.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            WITH current_done_issues AS (
                SELECT i.id AS issue_id, i.project_id
                FROM public.issues i
                LEFT JOIN public.workflow_statuses ws_direct
                    ON ws_direct.id = i.status_id
                LEFT JOIN public.workflows wf_def
                    ON wf_def.project_id = i.project_id AND wf_def.is_default IS TRUE
                LEFT JOIN public.workflow_statuses ws_key
                    ON i.status_id IS NULL
                    AND ws_key.workflow_id = wf_def.id
                    AND ws_key.status_key = i.status
                WHERE COALESCE(ws_direct.category, ws_key.category) = 'DONE'
            ),
            verified_resolutions AS (
                SELECT
                    cdi.issue_id,
                    MAX(ih.created_at) AS verified_resolved_at
                FROM current_done_issues cdi
                JOIN public.issue_history ih
                    ON ih.issue_id = cdi.issue_id
                   AND ih.event_type = 'STATUS_CHANGED'
                WHERE EXISTS (
                    SELECT 1
                    FROM public.workflows w
                    JOIN public.workflow_statuses ws
                        ON ws.workflow_id = w.id
                    WHERE w.project_id = cdi.project_id
                      AND ws.status_key = ih.new_value
                      AND ws.category = 'DONE'
                )
                GROUP BY cdi.issue_id
            )
            UPDATE public.issues AS tgt
            SET resolved_at = vr.verified_resolved_at
            FROM verified_resolutions vr
            WHERE tgt.id = vr.issue_id;
            """
        )


def downgrade() -> None:
    op.drop_index("ix_issue_history_org_issue_evt_created", table_name="issue_history")
    op.drop_index("ix_issues_org_proj_resolved", table_name="issues")
    op.drop_index("ix_issues_org_proj_active_created", table_name="issues")
    op.drop_column("issues", "resolved_at")
