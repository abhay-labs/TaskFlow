from datetime import datetime
from typing import Any, Optional
import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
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

AUTOMATION_TRIGGERS: tuple[str, ...] = (
    "ISSUE_CREATED",
    "ISSUE_UPDATED",
    "ISSUE_STATUS_CHANGED",
    "ISSUE_ASSIGNED",
    "ISSUE_PRIORITY_CHANGED",
    "ISSUE_DUE_DATE_CHANGED",
    "COMMENT_CREATED",
)

AUTOMATION_EXECUTION_STATUSES: tuple[str, ...] = (
    "SUCCEEDED",
    "PARTIAL_FAILURE",
    "FAILED",
    "SKIPPED_CONDITION",
    "BLOCKED_DEPTH",
    "BLOCKED_LOOP",
    "BLOCKED_RATE_LIMIT",
    "DEAD_LETTER",
)


class AutomationRule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Organization- or Project-scoped declarative automation rule."""

    __tablename__ = "automation_rules"
    __table_args__ = (
        CheckConstraint(
            "trigger_event IN ('ISSUE_CREATED', 'ISSUE_UPDATED', 'ISSUE_STATUS_CHANGED', "
            "'ISSUE_ASSIGNED', 'ISSUE_PRIORITY_CHANGED', 'ISSUE_DUE_DATE_CHANGED', 'COMMENT_CREATED')",
            name="ck_automation_rules_trigger_valid",
        ),
        CheckConstraint(
            "execution_scope IN ('ALL_ISSUES', 'EXTERNAL_ONLY')",
            name="ck_automation_rules_scope_valid",
        ),
        CheckConstraint("consecutive_failures >= 0", name="ck_automation_rules_failures_nonneg"),
        Index(
            "ix_automation_rules_match",
            "organization_id",
            "trigger_event",
            "is_enabled",
            "priority_order",
        ),
        Index("ix_automation_rules_org_proj", "organization_id", "project_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority_order: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    trigger_event: Mapped[str] = mapped_column(String(60), nullable=False)
    condition_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    actions_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    execution_scope: Mapped[str] = mapped_column(String(24), default="ALL_ISSUES", nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    disabled_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    last_triggered_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    executions: Mapped[list["AutomationExecution"]] = relationship(
        back_populates="rule", cascade="all, delete-orphan"
    )


class AutomationOutbox(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Transactional outbox carrying domain events + causal loop/depth lineage for automation."""

    __tablename__ = "automation_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED', 'DEAD_LETTER')",
            name="ck_automation_outbox_status_valid",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_automation_outbox_attempt_nonneg"),
        CheckConstraint("depth >= 0", name="ck_automation_outbox_depth_nonneg"),
        Index("ix_automation_outbox_poll", "status", "available_at"),
        Index("ix_automation_outbox_org_status", "organization_id", "status", "created_at"),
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
    event_type: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(40), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(180), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    correlation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    causation_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    visited_rule_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    source_type: Mapped[str] = mapped_column(String(20), default="USER", nullable=False)


class AutomationExecution(Base, UUIDPrimaryKeyMixin):
    """Per-rule execution history, failure diagnostics, and idempotency log."""

    __tablename__ = "automation_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SUCCEEDED', 'PARTIAL_FAILURE', 'FAILED', 'SKIPPED_CONDITION', "
            "'BLOCKED_DEPTH', 'BLOCKED_LOOP', 'BLOCKED_RATE_LIMIT', 'DEAD_LETTER')",
            name="ck_automation_exec_status_valid",
        ),
        UniqueConstraint(
            "organization_id",
            "rule_id",
            "outbox_event_id",
            name="uq_automation_exec_org_rule_event",
        ),
        Index("ix_automation_exec_rule_created", "rule_id", "created_at"),
        Index("ix_automation_exec_org_created", "organization_id", "created_at"),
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
    rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automation_rules.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    outbox_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automation_outbox.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    issue_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actions_summary_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    rule: Mapped["AutomationRule"] = relationship(back_populates="executions")
