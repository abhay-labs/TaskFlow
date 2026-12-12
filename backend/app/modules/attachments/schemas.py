from datetime import datetime
from typing import Optional
import uuid
from pydantic import BaseModel, ConfigDict


class AttachmentUploaderSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: Optional[str] = None


class AttachmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    issue_id: uuid.UUID
    uploader_id: uuid.UUID
    uploader: Optional[AttachmentUploaderSummary] = None
    original_filename: str
    mime_type: str
    size_bytes: int
    checksum_sha256: str
    status: str
    can_delete: bool = False
    created_at: datetime
    updated_at: datetime


class AttachmentPresignedUrlRead(BaseModel):
    attachment_id: uuid.UUID
    download_url: str
    expires_in_seconds: int
    original_filename: str
    mime_type: str
    size_bytes: int


class AttachmentDeleteRead(BaseModel):
    id: uuid.UUID
    status: str
    deleted_at: datetime
