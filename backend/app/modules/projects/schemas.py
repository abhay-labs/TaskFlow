from datetime import date, datetime
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
from app.modules.auth.schemas import _validate_password_strength

ProjectRoleLiteral = Literal["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER", "VIEWER", "GUEST"]
ProjectInviteRoleLiteral = Literal["PROJECT_LEAD", "DEVELOPER", "VIEWER", "GUEST"]
ProjectCategoryLiteral = Literal["SOFTWARE", "MARKETING", "OPERATIONS", "CLIENT_DELIVERY", "GENERAL"]
ProjectVisibilityLiteral = Literal["PRIVATE", "ORGANIZATION"]
ProjectStatusLiteral = Literal["ACTIVE", "ARCHIVED"]


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=10, pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    name: str = Field(min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    lead_id: Optional[uuid.UUID] = None
    category: ProjectCategoryLiteral = "SOFTWARE"
    visibility: ProjectVisibilityLiteral = "PRIVATE"
    start_date: Optional[date] = None
    target_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date and self.target_date and self.target_date < self.start_date:
            raise ValueError("target_date cannot precede start_date")
        return self


class ProjectUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Optional[str] = Field(default=None, min_length=2, max_length=10, pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    lead_id: Optional[uuid.UUID] = None
    category: Optional[ProjectCategoryLiteral] = None
    visibility: Optional[ProjectVisibilityLiteral] = None
    start_date: Optional[date] = None
    target_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date and self.target_date and self.target_date < self.start_date:
            raise ValueError("target_date cannot precede start_date")
        return self


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    key: str
    name: str
    description: Optional[str] = None
    lead_id: Optional[uuid.UUID] = None
    lead_name: Optional[str] = None
    category: str = "SOFTWARE"
    visibility: str = "PRIVATE"
    status: str = "ACTIVE"
    start_date: Optional[date] = None
    target_date: Optional[date] = None
    created_by_id: Optional[uuid.UUID] = None
    next_issue_number: int = 0
    is_archived: bool
    archived_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    my_project_role: Optional[str] = None
    my_permissions: list[str] = []


class ProjectStatisticsRead(BaseModel):
    project_id: uuid.UUID
    total_issues: int
    open_issues: int
    in_progress_issues: int
    resolved_issues: int
    closed_issues: int
    archived_issues: int
    overdue_issues: int
    member_count: int
    by_type: dict[str, int]
    by_priority: dict[str, int]


class LabelCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50)
    color: str = Field(default="#6366f1", pattern=r"^#[0-9A-Fa-f]{6}$")


class LabelUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    color: Optional[str] = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")


class LabelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    color: str
    created_at: datetime
    updated_at: datetime


class ComponentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=1000)
    lead_id: Optional[uuid.UUID] = None


class ComponentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=1000)
    lead_id: Optional[uuid.UUID] = None
    is_archived: Optional[bool] = None


class ComponentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: Optional[str] = None
    lead_id: Optional[uuid.UUID] = None
    lead_name: Optional[str] = None
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class AssignedProjectRead(ProjectRead):
    organization_name: str
    organization_slug: str
    org_role: str


class ProjectMemberAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    role: ProjectRoleLiteral = "DEVELOPER"


class ProjectMemberUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: ProjectRoleLiteral


class ProjectMemberRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    email: EmailStr
    full_name: str
    role: str
    joined_at: datetime


class ProjectInviteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: ProjectInviteRoleLiteral = "GUEST"
    expires_in_hours: int = Field(default=72, ge=1, le=336)


class ProjectInviteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    email: EmailStr
    role: str
    expires_at: datetime
    accepted_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime
    invitation_token: Optional[str] = None


class ProjectInvitePreviewResponse(BaseModel):
    project_id: uuid.UUID
    project_name: str
    project_key: str
    organization_id: uuid.UUID
    organization_name: str
    invited_email: EmailStr
    role: str
    account_exists: bool
    expired: bool
    already_accepted: bool
    revoked: bool


class ProjectInviteAcceptRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    job_title: Optional[str] = Field(default=None, max_length=120)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class ProjectInviteAcceptResponse(BaseModel):
    message: str
    organization_id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    role: str
