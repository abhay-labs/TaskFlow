from datetime import date, datetime
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.modules.issues.schemas import IssueRead

SprintStatusLiteral = Literal["PLANNED", "ACTIVE", "COMPLETED", "CANCELLED"]
IncompleteActionLiteral = Literal["BACKLOG", "MOVE_TO_SPRINT"]


class SprintCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    goal: Optional[str] = Field(default=None, max_length=2000)
    start_date: Optional[date] = None
    end_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date cannot precede start_date")
        return self


class SprintUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    goal: Optional[str] = Field(default=None, max_length=2000)
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class SprintStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: Optional[date] = None
    end_date: Optional[date] = None
    goal: Optional[str] = Field(default=None, max_length=2000)


class SprintCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incomplete_action: IncompleteActionLiteral = "BACKLOG"
    target_sprint_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def validate_target(self):
        if self.incomplete_action == "MOVE_TO_SPRINT" and self.target_sprint_id is None:
            raise ValueError("target_sprint_id is required when incomplete_action is MOVE_TO_SPRINT")
        return self


class SprintAllocateIssuesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sprint_id: Optional[uuid.UUID] = None
    issue_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class SprintStatisticsRead(BaseModel):
    sprint_id: uuid.UUID
    total_issues: int
    completed_issues: int
    incomplete_issues: int
    total_story_points: float
    completed_story_points: float
    remaining_story_points: float
    completion_percent: float


class SprintRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    board_id: uuid.UUID
    name: str
    goal: Optional[str] = None
    status: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    issue_count: int = 0
    total_story_points: float = 0.0
    completed_story_points: float = 0.0
    issues: list[IssueRead] = []
    created_at: datetime
    updated_at: datetime


class SprintBacklogOverviewRead(BaseModel):
    board_id: uuid.UUID
    project_id: uuid.UUID
    sprints: list[SprintRead] = []
    backlog_issues: list[IssueRead] = []
    completed_sprints: list[SprintRead] = []


class SprintCompleteResponse(BaseModel):
    sprint: SprintRead
    statistics: SprintStatisticsRead
    moved_incomplete_count: int
    moved_to_sprint_id: Optional[uuid.UUID] = None
