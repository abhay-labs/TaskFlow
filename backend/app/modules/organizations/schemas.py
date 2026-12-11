from datetime import datetime
from typing import Any, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field

OrgRoleLiteral = Literal["ORG_OWNER", "ORG_ADMIN", "MEMBER", "GUEST"]
OrgInviteRoleLiteral = Literal["ORG_ADMIN", "MEMBER", "GUEST"]
OrgStatusLiteral = Literal["ACTIVE", "SUSPENDED"]
MemberStatusLiteral = Literal["ACTIVE", "SUSPENDED"]


class OrganizationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    description: Optional[str] = Field(default=None, max_length=1000)
    owner_user_id: Optional[uuid.UUID] = None


class OrganizationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)


class OrganizationStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: OrgStatusLiteral


class OrganizationSettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    organization_id: uuid.UUID
    allow_guest_invites: bool
    require_mfa_oidc: bool
    default_member_role: str
    settings_json: dict[str, Any]
    updated_at: datetime


class OrganizationSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_guest_invites: Optional[bool] = None
    require_mfa_oidc: Optional[bool] = None
    default_member_role: Optional[Literal["MEMBER", "GUEST"]] = None
    settings_json: Optional[dict[str, Any]] = None


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: Optional[str] = None
    status: str
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime
    my_role: Optional[str] = None


class OrganizationMemberRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    email: EmailStr
    full_name: str
    job_title: Optional[str] = None
    is_active: bool
    role: str
    status: str
    joined_at: datetime


class PaginatedOrgMembersResponse(BaseModel):
    items: list[OrganizationMemberRead]
    total: int
    page: int
    page_size: int


class OrganizationMemberAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    role: OrgInviteRoleLiteral = "MEMBER"


class OrganizationMemberUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Optional[OrgInviteRoleLiteral] = None
    status: Optional[MemberStatusLiteral] = None


class OwnershipTransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_owner_user_id: uuid.UUID


class OrganizationInviteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: OrgInviteRoleLiteral = "MEMBER"
    team_id: Optional[uuid.UUID] = None
    expires_in_hours: int = Field(default=72, ge=1, le=336)


class OrganizationInviteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    email: EmailStr
    role: str
    team_id: Optional[uuid.UUID] = None
    expires_at: datetime
    accepted_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime
    invitation_token: Optional[str] = None


class AcceptOrgInviteResponse(BaseModel):
    message: str
    organization_id: uuid.UUID
    organization_name: str
    role: str


class RoleMatrixEntry(BaseModel):
    role: str
    permissions: list[str]


class OrganizationPermissionsResponse(BaseModel):
    organization_id: uuid.UUID
    my_role: Optional[str] = None
    my_permissions: list[str]
    org_roles: list[RoleMatrixEntry]
    project_roles: list[RoleMatrixEntry]
