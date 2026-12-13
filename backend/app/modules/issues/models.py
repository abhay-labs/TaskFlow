from datetime import date, datetime
from typing import Any, Optional
import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class Issue(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Core work item supporting Epic/Story/Task/Bug/Subtask hierarchy."""

    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("organization_id", "issue_key", name="uq_issues_org_key"),
        UniqueConstraint("project_id", "issue_number", name="uq_issues_project_number"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_issues_no_self_parent"),
        CheckConstraint(
            "original_estimate_minutes IS NULL OR original_estimate_minutes >= 0",
            name="ck_issues_orig_est_nonneg",
        ),
        CheckConstraint(
            "remaining_estimate_minutes IS NULL OR remaining_estimate_minutes >= 0",
            name="ck_issues_rem_est_nonneg",
        ),
        CheckConstraint("time_spent_minutes >= 0", name="ck_issues_time_spent_nonneg"),
        CheckConstraint("story_points IS NULL OR story_points >= 0", name="ck_issues_story_points_nonneg"),
        Index("ix_issues_org_project_status", "organization_id", "project_id", "status", "is_archived"),
        Index("ix_issues_project_assignee", "project_id", "assignee_id"),
        Index("ix_issues_project_parent", "project_id", "parent_id"),
        Index("ix_issues_project_due", "project_id", "due_date"),
        Index("ix_issues_project_updated", "project_id", "updated_at"),
        Index("ix_issues_project_sprint_rank", "project_id", "sprint_id", "rank_order"),
        Index(
            "ix_issues_org_proj_active_created",
            "organization_id",
            "project_id",
            "deleted_at",
            "is_archived",
            "created_at",
        ),
        Index("ix_issues_org_proj_resolved", "organization_id", "project_id", "resolved_at"),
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
    issue_number: Mapped[int] = mapped_column(Integer, nullable=False)
    issue_key: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    issue_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="OPEN", nullable=False)
    status_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflow_statuses.id", use_alter=True, name="fk_issues_status_id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    sprint_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sprints.id", use_alter=True, name="fk_issues_sprint_id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    priority: Mapped[str] = mapped_column(String(20), default="MEDIUM", nullable=False)
    story_points: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_order: Mapped[float] = mapped_column(Float, default=1000.0, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    reporter_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    assignee_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )

    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    original_estimate_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    remaining_estimate_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    time_spent_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    updated_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    project = relationship("Project")
    workflow_status = relationship("WorkflowStatus", foreign_keys=[status_id])
    reporter = relationship("User", foreign_keys=[reporter_id])
    assignee = relationship("User", foreign_keys=[assignee_id])
    created_by = relationship("User", foreign_keys=[created_by_id])
    updated_by = relationship("User", foreign_keys=[updated_by_id])
    parent: Mapped[Optional["Issue"]] = relationship(
        "Issue", remote_side="Issue.id", back_populates="children", foreign_keys=[parent_id]
    )
    children: Mapped[list["Issue"]] = relationship(
        "Issue", back_populates="parent", foreign_keys=[parent_id]
    )
    label_links: Mapped[list["IssueLabel"]] = relationship(
        back_populates="issue", cascade="all, delete-orphan"
    )
    component_links: Mapped[list["IssueComponent"]] = relationship(
        back_populates="issue", cascade="all, delete-orphan"
    )
    custom_field_values: Mapped[list["IssueCustomFieldValue"]] = relationship(
        back_populates="issue", cascade="all, delete-orphan"
    )


class IssueLink(Base, UUIDPrimaryKeyMixin):
    """Canonical non-hierarchical relationships between two issues."""

    __tablename__ = "issue_links"
    __table_args__ = (
        CheckConstraint("source_issue_id <> target_issue_id", name="ck_issue_links_no_self"),
        UniqueConstraint("source_issue_id", "target_issue_id", "link_type", name="uq_issue_link_pair"),
        Index("ix_issue_links_source", "source_issue_id"),
        Index("ix_issue_links_target", "target_issue_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    source_issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
    )
    link_type: Mapped[str] = mapped_column(String(24), nullable=False)
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    source_issue = relationship("Issue", foreign_keys=[source_issue_id])
    target_issue = relationship("Issue", foreign_keys=[target_issue_id])


class IssueLabel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "issue_labels"
    __table_args__ = (
        UniqueConstraint("issue_id", "label_id", name="uq_issue_label_pair"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    label_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("labels.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    issue = relationship("Issue", back_populates="label_links")
    label = relationship("Label")


class IssueComponent(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "issue_components"
    __table_args__ = (
        UniqueConstraint("issue_id", "component_id", name="uq_issue_component_pair"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    component_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("components.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    issue = relationship("Issue", back_populates="component_links")
    component = relationship("Component")


class CustomFieldDefinition(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "custom_field_definitions"
    __table_args__ = (
        UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
        Index("ix_custom_fields_org_project", "organization_id", "project_id", "is_archived"),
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
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    field_key: Mapped[str] = mapped_column(String(64), nullable=False)
    field_type: Mapped[str] = mapped_column(String(24), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    options_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class IssueCustomFieldValue(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Typed custom field storage per issue/field (no unvalidated arbitrary blobs)."""

    __tablename__ = "issue_custom_field_values"
    __table_args__ = (
        UniqueConstraint("issue_id", "field_id", name="uq_issue_custom_field_value"),
        Index("ix_issue_cfv_org_project", "organization_id", "project_id"),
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
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    field_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("custom_field_definitions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    value_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    value_number: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    value_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    value_boolean: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    value_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)

    issue = relationship("Issue", back_populates="custom_field_values")
    field = relationship("CustomFieldDefinition")


class IssueHistory(Base, UUIDPrimaryKeyMixin):
    """Append-only issue activity/audit timeline (`UPDATE`/`DELETE` revoked on PostgreSQL)."""

    __tablename__ = "issue_history"
    __table_args__ = (
        Index("ix_issue_history_issue_created", "issue_id", "created_at"),
        Index("ix_issue_history_org_project", "organization_id", "project_id"),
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
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    field_name: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    visibility: Mapped[str] = mapped_column(String(20), default="EXTERNAL", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    actor = relationship("User", foreign_keys=[actor_id])
