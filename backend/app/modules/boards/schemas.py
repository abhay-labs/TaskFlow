from datetime import date, datetime
from typing import Any, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field
from app.modules.issues.schemas import IssueRead
from app.modules.workflows.schemas import WorkflowRead

BoardTypeLiteral = Literal["KANBAN", "SCRUM"]
BoardVisibilityLiteral = Literal["PROJECT", "INTERNAL_ONLY", "PRIVATE"]
BoardMemberRoleLiteral = Literal["ADMIN", "EDITOR", "VIEWER"]


class BoardColumnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    wip_limit: Optional[int] = Field(default=None, ge=1, le=500)
    status_ids: list[uuid.UUID] = Field(default_factory=list)
    position: Optional[int] = Field(default=None, ge=0, le=100)


class BoardColumnUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    wip_limit: Optional[int] = Field(default=None, ge=1, le=500)
    clear_wip_limit: bool = False
    status_ids: Optional[list[uuid.UUID]] = None
    position: Optional[int] = Field(default=None, ge=0, le=100)


class BoardColumnsReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column_ids: list[uuid.UUID] = Field(min_length=1)


class BoardColumnRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    board_id: uuid.UUID
    name: str
    position: int
    wip_limit: Optional[int] = None
    status_ids: list[uuid.UUID] = []
    created_at: datetime
    updated_at: datetime


class BoardCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    board_type: BoardTypeLiteral = "KANBAN"
    workflow_id: Optional[uuid.UUID] = None
    visibility: BoardVisibilityLiteral = "PROJECT"
    is_default: bool = False
    filter_config: dict[str, Any] = Field(default_factory=dict)
    columns: Optional[list[BoardColumnInput]] = None


class BoardUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    workflow_id: Optional[uuid.UUID] = None
    visibility: Optional[BoardVisibilityLiteral] = None
    is_default: Optional[bool] = None
    filter_config: Optional[dict[str, Any]] = None


class BoardRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: Optional[str] = None
    board_type: str
    workflow_id: Optional[uuid.UUID] = None
    visibility: str
    filter_config: dict[str, Any] = {}
    is_default: bool
    is_archived: bool
    columns: list[BoardColumnRead] = []
    created_at: datetime
    updated_at: datetime


class BoardMemberAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    role: BoardMemberRoleLiteral = "EDITOR"


class BoardMemberRead(BaseModel):
    id: uuid.UUID
    board_id: uuid.UUID
    user_id: uuid.UUID
    full_name: str
    email: Optional[str] = None
    role: str
    joined_at: datetime


class BoardWarningRead(BaseModel):
    code: str
    column_id: uuid.UUID
    column_name: str
    current_count: int
    wip_limit: int
    message: str


class BoardSprintSummary(BaseModel):
    id: uuid.UUID
    name: str
    goal: Optional[str] = None
    status: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class BoardColumnIssuesRead(BaseModel):
    column: BoardColumnRead
    issue_count: int
    wip_exceeded: bool
    issues: list[IssueRead] = []


class BoardViewRead(BaseModel):
    board: BoardRead
    workflow: WorkflowRead
    columns: list[BoardColumnIssuesRead] = []
    warnings: list[BoardWarningRead] = []
    active_sprint: Optional[BoardSprintSummary] = None
    planned_sprints: list[BoardSprintSummary] = []


class BoardMoveIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issue_id: uuid.UUID
    target_column_id: uuid.UUID
    target_status_id: Optional[uuid.UUID] = None
    before_issue_id: Optional[uuid.UUID] = None
    after_issue_id: Optional[uuid.UUID] = None
    sprint_id: Optional[uuid.UUID] = None
    expected_version: Optional[int] = Field(default=None, ge=1)


class BoardMoveIssueResponse(BaseModel):
    issue: IssueRead
    target_column_id: uuid.UUID
    warnings: list[BoardWarningRead] = []
    column_counts: dict[str, int] = {}


class BacklogReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issue_id: uuid.UUID
    before_issue_id: Optional[uuid.UUID] = None
    after_issue_id: Optional[uuid.UUID] = None
    sprint_id: Optional[uuid.UUID] = None


class BacklogReorderResponse(BaseModel):
    issue_id: uuid.UUID
    rank_order: float
    version: int
