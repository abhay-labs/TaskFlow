from datetime import datetime
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field

CommentVisibilityLiteral = Literal["INTERNAL", "EXTERNAL"]


class CommentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=10000)
    visibility: CommentVisibilityLiteral = "INTERNAL"


class CommentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    visibility: Optional[CommentVisibilityLiteral] = None


class CommentAuthorRead(BaseModel):
    id: uuid.UUID
    full_name: str


class CommentRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    issue_id: uuid.UUID
    author_id: uuid.UUID
    author: CommentAuthorRead
    content: str
    visibility: str
    is_edited: bool
    edited_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class PaginatedCommentsRead(BaseModel):
    items: list[CommentRead]
    total: int
    page: int
    page_size: int
    total_pages: int
