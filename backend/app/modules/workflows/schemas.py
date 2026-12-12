from datetime import datetime
from typing import Any, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field

StatusCategoryLiteral = Literal["TO_DO", "IN_PROGRESS", "DONE"]


class WorkflowStatusCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    status_key: str = Field(min_length=2, max_length=40, pattern=r"^[A-Z][A-Z0-9_]{1,39}$")
    category: StatusCategoryLiteral = "TO_DO"
    color: str = Field(default="#64748b", pattern=r"^#[0-9A-Fa-f]{6}$")
    position: int = Field(default=0, ge=0, le=1000)
    is_initial: bool = False


class WorkflowStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    category: Optional[StatusCategoryLiteral] = None
    color: Optional[str] = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    position: Optional[int] = Field(default=None, ge=0, le=1000)
    is_initial: Optional[bool] = None


class WorkflowStatusRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    workflow_id: uuid.UUID
    name: str
    status_key: str
    category: str
    color: str
    position: int
    is_initial: bool
    created_at: datetime
    updated_at: datetime


class WorkflowTransitionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    from_status_id: Optional[uuid.UUID] = None
    to_status_id: uuid.UUID
    allowed_roles: list[str] = Field(default_factory=lambda: ["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"])
    required_fields: list[str] = Field(default_factory=list)
    conditions: dict[str, Any] = Field(default_factory=dict)
    validation_message: Optional[str] = Field(default=None, max_length=255)
    position: int = Field(default=0, ge=0, le=1000)


class WorkflowTransitionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    from_status_id: Optional[uuid.UUID] = None
    to_status_id: Optional[uuid.UUID] = None
    allowed_roles: Optional[list[str]] = None
    required_fields: Optional[list[str]] = None
    conditions: Optional[dict[str, Any]] = None
    validation_message: Optional[str] = Field(default=None, max_length=255)
    position: Optional[int] = Field(default=None, ge=0, le=1000)


class WorkflowTransitionRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    workflow_id: uuid.UUID
    name: str
    from_status_id: Optional[uuid.UUID] = None
    to_status_id: uuid.UUID
    allowed_roles: list[str]
    required_fields: list[str]
    conditions: dict[str, Any]
    validation_message: Optional[str] = None
    position: int
    created_at: datetime
    updated_at: datetime


class WorkflowCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    is_default: bool = False
    statuses: list[WorkflowStatusCreateRequest] = Field(default_factory=list)


class WorkflowUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    is_default: Optional[bool] = None


class WorkflowRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: Optional[str] = None
    is_default: bool
    is_archived: bool
    statuses: list[WorkflowStatusRead] = []
    transitions: list[WorkflowTransitionRead] = []
    created_at: datetime
    updated_at: datetime


class AvailableTransitionRead(BaseModel):
    transition_id: uuid.UUID
    name: str
    to_status: WorkflowStatusRead
    allowed: bool
    reason: Optional[str] = None
