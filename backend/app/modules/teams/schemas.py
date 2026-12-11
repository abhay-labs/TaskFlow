from datetime import datetime
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field

TeamRoleLiteral = Literal["LEAD", "MEMBER"]


class TeamCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    department: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    lead_id: Optional[uuid.UUID] = None


class TeamUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    department: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    lead_id: Optional[uuid.UUID] = None
    is_archived: Optional[bool] = None


class TeamMemberAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    role: TeamRoleLiteral = "MEMBER"


class TeamMemberRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: EmailStr
    full_name: str
    job_title: Optional[str] = None
    role: str
    joined_at: datetime


class TeamRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    department: Optional[str] = None
    description: Optional[str] = None
    lead_id: Optional[uuid.UUID] = None
    is_archived: bool
    member_count: int = 0
    created_at: datetime
    updated_at: datetime


class TeamDetailRead(TeamRead):
    members: list[TeamMemberRead] = []
