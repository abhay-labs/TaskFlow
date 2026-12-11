"""Stage 1 foundation baseline migration

Revision ID: 0001_foundation
Revises:
Create Date: 2026-12-11 22:34:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0001_foundation"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Baseline metadata table tracking TaskFlow schema bootstrap without business tables yet.
    op.create_table(
        "system_foundation_markers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("marker_key", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("system_foundation_markers")
