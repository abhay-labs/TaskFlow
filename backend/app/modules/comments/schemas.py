from datetime import datetime
from typing import Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field

CommentVisibilityLiteral = Literal["INTERNAL", "EXTERNAL"]


class CommentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=10000)
    visibility: CommentVisibilityLiteral = "INTERNAL"
    parent_comment_id: Optional[uuid.UUID] = None
    mention_user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=25)


class CommentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    visibility: Optional[CommentVisibilityLiteral] = None
    mention_user_ids: Optional[list[uuid.UUID]] = Field(default=None, max_length=25)


class CommentAuthorRead(BaseModel):
    id: uuid.UUID
    full_name: str


class CommentMentionRead(BaseModel):
    user_id: uuid.UUID
    full_name: str


class MentionCandidateRead(BaseModel):
    user_id: uuid.UUID
    full_name: str
    project_role: str
    job_title: Optional[str] = None
    disambiguator: str
    email: Optional[str] = None


class CommentRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    issue_id: uuid.UUID
    author_id: uuid.UUID
    author: CommentAuthorRead
    parent_comment_id: Optional[uuid.UUID] = None
    thread_depth: int = 0
    content: str
    visibility: str
    is_edited: bool
    edited_at: Optional[datetime] = None
    is_deleted: bool = False
    mentions: list[CommentMentionRead] = Field(default_factory=list)
    replies: list["CommentRead"] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


CommentRead.model_rebuild()


class PaginatedCommentsRead(BaseModel):
    items: list[CommentRead]
    total: int
    total_comments: int = 0
    page: int
    page_size: int
    total_pages: int
