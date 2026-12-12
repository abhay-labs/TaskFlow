from datetime import date, datetime
from typing import Optional
import uuid
from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class Sprint(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Scrum sprint tied to a SCRUM board (`UNIQUE(board_id) WHERE status = 'ACTIVE'`)."""

    __tablename__ = "sprints"
    __table_args__ = (
        Index("ix_sprints_org_board_status", "organization_id", "board_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    board_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("boards.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    goal: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PLANNED", nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    sprint_issue_records: Mapped[list["SprintIssue"]] = relationship(
        back_populates="sprint", cascade="all, delete-orphan"
    )


class SprintIssue(Base, UUIDPrimaryKeyMixin):
    """Historical allocation & completion snapshot of issues in sprints."""

    __tablename__ = "sprint_issues"
    __table_args__ = (
        UniqueConstraint("sprint_id", "issue_id", name="uq_sprint_issue_pair"),
        Index("ix_sprint_issues_org_sprint", "organization_id", "sprint_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    sprint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sprints.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome_status_key: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    outcome_category: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    story_points_snapshot: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    sprint: Mapped["Sprint"] = relationship(back_populates="sprint_issue_records")
    issue = relationship("Issue")
