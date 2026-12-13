from datetime import date, datetime
from typing import Any, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, model_validator

IssueTypeLiteral = Literal["EPIC", "STORY", "TASK", "BUG", "SUBTASK"]
IssueStatusLiteral = Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]
IssuePriorityLiteral = Literal["LOWEST", "LOW", "MEDIUM", "HIGH", "HIGHEST"]
IssueLinkTypeLiteral = Literal["BLOCKS", "IS_BLOCKED_BY", "RELATES_TO", "DUPLICATES", "IS_DUPLICATED_BY"]
CustomFieldTypeLiteral = Literal["TEXT", "NUMBER", "DATE", "BOOLEAN", "SINGLE_SELECT", "MULTI_SELECT", "URL"]
IssueSortByLiteral = Literal["created_at", "updated_at", "priority", "due_date", "issue_key"]
SortDirLiteral = Literal["asc", "desc"]


class IssueUserSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    email: Optional[str] = None


class IssueLabelSummary(BaseModel):
    id: uuid.UUID
    name: str
    color: str


class IssueComponentSummary(BaseModel):
    id: uuid.UUID
    name: str


class CustomFieldDefinitionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    field_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    field_type: CustomFieldTypeLiteral
    description: Optional[str] = Field(default=None, max_length=500)
    is_required: bool = False
    options: list[str] = Field(default_factory=list)


class CustomFieldDefinitionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    field_type: Optional[CustomFieldTypeLiteral] = None
    is_required: Optional[bool] = None
    options: Optional[list[str]] = None
    is_archived: Optional[bool] = None


class CustomFieldDefinitionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    field_key: str
    field_type: str
    description: Optional[str] = None
    is_required: bool
    options: list[str] = []
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class IssueCustomFieldValueRead(BaseModel):
    field_id: uuid.UUID
    field_key: str
    field_name: str
    field_type: str
    is_required: bool
    value: Any = None


class IssueCustomFieldValuesPutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any] = Field(default_factory=dict)


class IssueCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=2, max_length=255)
    description: Optional[str] = Field(default=None, max_length=20000)
    issue_type: IssueTypeLiteral = "TASK"
    priority: IssuePriorityLiteral = "MEDIUM"
    assignee_id: Optional[uuid.UUID] = None
    reporter_id: Optional[uuid.UUID] = None
    parent_id: Optional[uuid.UUID] = None
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    original_estimate_minutes: Optional[int] = Field(default=None, ge=0, le=1000000)
    remaining_estimate_minutes: Optional[int] = Field(default=None, ge=0, le=1000000)
    label_ids: list[uuid.UUID] = Field(default_factory=list)
    component_ids: list[uuid.UUID] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    story_points: Optional[float] = Field(default=None, ge=0, le=1000)
    sprint_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("due_date cannot precede start_date")
        return self


class IssueUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: Optional[str] = Field(default=None, min_length=2, max_length=255)
    description: Optional[str] = Field(default=None, max_length=20000)
    issue_type: Optional[IssueTypeLiteral] = None
    status: Optional[str] = Field(default=None, min_length=2, max_length=40, pattern=r"^[A-Z][A-Z0-9_]{1,39}$")
    status_id: Optional[uuid.UUID] = None
    priority: Optional[IssuePriorityLiteral] = None
    assignee_id: Optional[uuid.UUID] = None
    reporter_id: Optional[uuid.UUID] = None
    parent_id: Optional[uuid.UUID] = None
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    original_estimate_minutes: Optional[int] = Field(default=None, ge=0, le=1000000)
    remaining_estimate_minutes: Optional[int] = Field(default=None, ge=0, le=1000000)
    time_spent_minutes: Optional[int] = Field(default=None, ge=0, le=1000000)
    story_points: Optional[float] = Field(default=None, ge=0, le=1000)
    sprint_id: Optional[uuid.UUID] = None
    expected_version: Optional[int] = Field(default=None, ge=1)
    label_ids: Optional[list[uuid.UUID]] = None
    component_ids: Optional[list[uuid.UUID]] = None


class IssueAssigneeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignee_id: Optional[uuid.UUID] = None
    expected_version: Optional[int] = Field(default=None, ge=1)


class IssueStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = Field(default=None, min_length=2, max_length=40, pattern=r"^[A-Z][A-Z0-9_]{1,39}$")
    status_id: Optional[uuid.UUID] = None
    expected_version: Optional[int] = Field(default=None, ge=1)

    @model_validator(mode="after")
    def require_status_target(self):
        if not self.status and self.status_id is None:
            raise ValueError("Either status or status_id must be provided")
        return self


class IssueSummaryRef(BaseModel):
    id: uuid.UUID
    issue_key: str
    issue_type: str
    status: str
    status_id: Optional[uuid.UUID] = None
    status_category: str = "TO_DO"
    priority: str
    sprint_id: Optional[uuid.UUID] = None
    story_points: Optional[float] = None
    rank_order: float = 1000.0
    version: int = 1
    summary: str


class IssueRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    project_key: str
    issue_number: int
    issue_key: str
    issue_type: str
    status: str
    status_id: Optional[uuid.UUID] = None
    status_category: str = "TO_DO"
    priority: str
    sprint_id: Optional[uuid.UUID] = None
    story_points: Optional[float] = None
    rank_order: float = 1000.0
    version: int = 1
    summary: str
    description: Optional[str] = None
    reporter_id: uuid.UUID
    reporter: Optional[IssueUserSummary] = None
    assignee_id: Optional[uuid.UUID] = None
    assignee: Optional[IssueUserSummary] = None
    parent_id: Optional[uuid.UUID] = None
    parent: Optional[IssueSummaryRef] = None
    children: list[IssueSummaryRef] = []
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    original_estimate_minutes: Optional[int] = None
    remaining_estimate_minutes: Optional[int] = None
    time_spent_minutes: int
    is_archived: bool
    archived_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    labels: list[IssueLabelSummary] = []
    components: list[IssueComponentSummary] = []
    custom_fields: list[IssueCustomFieldValueRead] = []
    created_at: datetime
    updated_at: datetime


class PaginatedIssuesRead(BaseModel):
    items: list[IssueRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class MyAssignedIssueRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    project_key: str
    project_name: str
    issue_number: int
    issue_key: str
    issue_type: str
    status: str
    status_id: Optional[uuid.UUID] = None
    status_category: str = "TO_DO"
    priority: str
    sprint_id: Optional[uuid.UUID] = None
    story_points: Optional[float] = None
    rank_order: float = 1000.0
    version: int = 1
    summary: str
    reporter_id: uuid.UUID
    assignee_id: Optional[uuid.UUID] = None
    due_date: Optional[date] = None
    updated_at: datetime
    created_at: datetime


class IssueLinkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_issue_id: uuid.UUID
    link_type: IssueLinkTypeLiteral


class IssueLinkRead(BaseModel):
    id: uuid.UUID
    link_type: str
    direction: Literal["OUTBOUND", "INBOUND"]
    related_issue: IssueSummaryRef
    created_at: datetime


class IssueHistoryRead(BaseModel):
    id: uuid.UUID
    issue_id: uuid.UUID
    actor_id: uuid.UUID
    actor_name: str
    event_type: str
    field_name: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    visibility: str
    metadata_json: dict[str, Any] = {}
    created_at: datetime


class PaginatedHistoryRead(BaseModel):
    items: list[IssueHistoryRead]
    total: int
    page: int
    page_size: int
    total_pages: int
