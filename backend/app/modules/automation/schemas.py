from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional, Union
import uuid
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.modules.issues.schemas import IssuePriorityLiteral

TriggerEventLiteral = Literal[
    "ISSUE_CREATED",
    "ISSUE_UPDATED",
    "ISSUE_STATUS_CHANGED",
    "ISSUE_ASSIGNED",
    "ISSUE_PRIORITY_CHANGED",
    "ISSUE_DUE_DATE_CHANGED",
    "COMMENT_CREATED",
]

ConditionFieldLiteral = Literal[
    "issue_type",
    "priority",
    "status_key",
    "status_category",
    "assignee_id",
    "reporter_id",
    "story_points",
    "due_date",
    "labels",
    "comment_visibility",
    "old_status_key",
    "new_status_key",
    "old_priority",
    "new_priority",
]

ConditionOperatorLiteral = Literal[
    "eq",
    "neq",
    "in",
    "not_in",
    "contains",
    "is_empty",
    "is_not_empty",
    "changed_to",
    "changed_from",
    "gt",
    "gte",
    "lt",
    "lte",
]

ExecutionScopeLiteral = Literal["ALL_ISSUES", "EXTERNAL_ONLY"]

MAX_CONDITION_AST_DEPTH = 3
MAX_CONDITION_PREDICATES = 20
MAX_RULE_ACTIONS = 5


class ConditionPredicate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["predicate"] = "predicate"
    field: ConditionFieldLiteral
    op: ConditionOperatorLiteral
    value: Optional[Union[str, int, float, bool, list[str]]] = None

    @model_validator(mode="after")
    def validate_operator_value(self) -> "ConditionPredicate":
        if self.op in {"is_empty", "is_not_empty"}:
            return self
        if self.op in {"in", "not_in"} and not isinstance(self.value, list):
            raise ValueError(f"Operator '{self.op}' requires a list value")
        if self.op in {"gt", "gte", "lt", "lte"} and self.value is None:
            raise ValueError(f"Operator '{self.op}' requires a numeric or date comparison value")
        if self.op in {"eq", "neq", "contains", "changed_to", "changed_from"} and self.value is None:
            raise ValueError(f"Operator '{self.op}' requires a non-null value")
        return self


class ConditionGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["group"] = "group"
    op: Literal["AND", "OR"] = "AND"
    rules: list[Union["ConditionGroup", ConditionPredicate]] = Field(default_factory=list)


ConditionGroup.model_rebuild()


def count_condition_ast(node: ConditionGroup, depth: int = 1) -> tuple[int, int]:
    """Return (max_depth_seen, predicate_count) enforcing bounded AST complexity."""
    if depth > MAX_CONDITION_AST_DEPTH:
        raise ValueError(f"Condition AST exceeds maximum depth of {MAX_CONDITION_AST_DEPTH}")
    max_depth = depth
    predicates = 0
    for child in node.rules:
        if isinstance(child, ConditionPredicate):
            predicates += 1
        else:
            d, p = count_condition_ast(child, depth + 1)
            max_depth = max(max_depth, d)
            predicates += p
    if predicates > MAX_CONDITION_PREDICATES:
        raise ValueError(f"Condition AST exceeds maximum of {MAX_CONDITION_PREDICATES} predicates")
    return max_depth, predicates


class UpdateFieldsAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["UPDATE_FIELDS"] = "UPDATE_FIELDS"
    priority: Optional[IssuePriorityLiteral] = None
    story_points: Optional[float] = Field(default=None, ge=0, le=1000)
    due_date: Optional[date] = None
    due_in_days: Optional[int] = Field(default=None, ge=0, le=365)
    add_label_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    remove_label_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_has_update(self) -> "UpdateFieldsAction":
        if (
            self.priority is None
            and self.story_points is None
            and self.due_date is None
            and self.due_in_days is None
            and not self.add_label_ids
            and not self.remove_label_ids
        ):
            raise ValueError("UPDATE_FIELDS action requires at least one field modification")
        if self.due_date is not None and self.due_in_days is not None:
            raise ValueError("Specify either due_date or due_in_days, not both")
        return self


class ChangeStatusAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["CHANGE_STATUS"] = "CHANGE_STATUS"
    target_status_key: Optional[str] = Field(
        default=None, min_length=2, max_length=40, pattern=r"^[A-Z][A-Z0-9_]{1,39}$"
    )
    target_status_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def validate_target(self) -> "ChangeStatusAction":
        if self.target_status_key is None and self.target_status_id is None:
            raise ValueError("CHANGE_STATUS action requires target_status_key or target_status_id")
        return self


class AssignIssueAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["ASSIGN_ISSUE"] = "ASSIGN_ISSUE"
    mode: Literal["USER", "REPORTER", "UNASSIGN"] = "USER"
    assignee_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def validate_mode(self) -> "AssignIssueAction":
        if self.mode == "USER" and self.assignee_id is None:
            raise ValueError("assignee_id is required when mode is USER")
        if self.mode != "USER" and self.assignee_id is not None:
            raise ValueError("assignee_id is only allowed when mode is USER")
        return self


class AddCommentAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["ADD_COMMENT"] = "ADD_COMMENT"
    content: str = Field(min_length=1, max_length=4000)
    visibility: Literal["INTERNAL", "EXTERNAL"] = "INTERNAL"


class SendNotificationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["SEND_NOTIFICATION"] = "SEND_NOTIFICATION"
    recipient_mode: Literal["ASSIGNEE", "REPORTER", "PROJECT_ADMINS", "USER"] = "ASSIGNEE"
    user_id: Optional[uuid.UUID] = None
    message: str = Field(min_length=1, max_length=400)
    visibility: Literal["INTERNAL", "EXTERNAL"] = "INTERNAL"

    @model_validator(mode="after")
    def validate_user_target(self) -> "SendNotificationAction":
        if self.recipient_mode == "USER" and self.user_id is None:
            raise ValueError("user_id is required when recipient_mode is USER")
        return self


AutomationAction = Annotated[
    Union[
        UpdateFieldsAction,
        ChangeStatusAction,
        AssignIssueAction,
        AddCommentAction,
        SendNotificationAction,
    ],
    Field(discriminator="type"),
]


class AutomationRuleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=140)
    description: Optional[str] = Field(default=None, max_length=2000)
    is_enabled: bool = True
    priority_order: int = Field(default=100, ge=1, le=10000)
    trigger_event: TriggerEventLiteral
    condition: ConditionGroup = Field(default_factory=ConditionGroup)
    actions: list[AutomationAction] = Field(min_length=1, max_length=MAX_RULE_ACTIONS)
    execution_scope: ExecutionScopeLiteral = "ALL_ISSUES"

    @model_validator(mode="after")
    def validate_rule_ast_and_safety(self) -> "AutomationRuleCreateRequest":
        count_condition_ast(self.condition)
        return self


class AutomationRuleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=140)
    description: Optional[str] = Field(default=None, max_length=2000)
    is_enabled: Optional[bool] = None
    priority_order: Optional[int] = Field(default=None, ge=1, le=10000)
    trigger_event: Optional[TriggerEventLiteral] = None
    condition: Optional[ConditionGroup] = None
    actions: Optional[list[AutomationAction]] = Field(default=None, min_length=1, max_length=MAX_RULE_ACTIONS)
    execution_scope: Optional[ExecutionScopeLiteral] = None

    @model_validator(mode="after")
    def validate_partial_ast(self) -> "AutomationRuleUpdateRequest":
        if self.condition is not None:
            count_condition_ast(self.condition)
        return self


class AutomationRuleToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enabled: bool


class AutomationRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    name: str
    description: Optional[str] = None
    is_enabled: bool
    priority_order: int
    trigger_event: str
    condition_json: dict[str, Any]
    actions_json: list[dict[str, Any]]
    execution_scope: str
    consecutive_failures: int
    disabled_reason: Optional[str] = None
    last_triggered_at: Optional[datetime] = None
    created_by_id: Optional[uuid.UUID] = None
    updated_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime


class AutomationExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    rule_id: uuid.UUID
    rule_name: Optional[str] = None
    rule_scope: Optional[Literal["PROJECT", "ORGANIZATION"]] = None
    outbox_event_id: Optional[uuid.UUID] = None
    issue_id: Optional[uuid.UUID] = None
    correlation_id: uuid.UUID
    depth: int
    status: str
    attempt_count: int
    duration_ms: int
    actions_summary_json: list[dict[str, Any]]
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime


class PaginatedExecutionsRead(BaseModel):
    items: list[AutomationExecutionRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class AutomationRetryResponse(BaseModel):
    queued: bool
    outbox_id: uuid.UUID
    execution_id: uuid.UUID
