from typing import Literal, Union
import uuid
from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.session import get_db
from app.modules.attachments.schemas import (
    AttachmentDeleteRead,
    AttachmentPresignedUrlRead,
    AttachmentRead,
)
from app.modules.attachments.service import AttachmentService, build_content_disposition
from app.modules.organizations.dependencies import OrganizationContext, require_org_access

router = APIRouter(tags=["Attachments"])


@router.post(
    "/organizations/{org_id}/issues/{issue_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_issue_attachment(
    issue_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AttachmentRead:
    service = AttachmentService(db)
    return await service.upload_attachment(org_ctx, issue_id, file, request=request)


@router.get(
    "/organizations/{org_id}/issues/{issue_id}/attachments",
    response_model=list[AttachmentRead],
)
async def list_issue_attachments(
    issue_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> list[AttachmentRead]:
    service = AttachmentService(db)
    return await service.list_issue_attachments(org_ctx, issue_id)


@router.get(
    "/organizations/{org_id}/attachments/{attachment_id}/presigned-url",
    response_model=AttachmentPresignedUrlRead,
)
async def get_attachment_presigned_url(
    attachment_id: uuid.UUID,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AttachmentPresignedUrlRead:
    service = AttachmentService(db)
    return await service.get_presigned_download_url(org_ctx, attachment_id)


@router.get(
    "/organizations/{org_id}/attachments/{attachment_id}/download",
    response_model=None,
)
async def download_attachment(
    attachment_id: uuid.UUID,
    mode: Literal["stream", "presigned"] = Query(default="stream"),
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> Union[Response, AttachmentPresignedUrlRead]:
    service = AttachmentService(db)
    if mode == "presigned":
        return await service.get_presigned_download_url(org_ctx, attachment_id)

    att, payload = await service.get_download_bytes(org_ctx, attachment_id)
    return Response(
        content=payload,
        media_type=att.mime_type,
        headers={
            "Content-Disposition": build_content_disposition(att.original_filename),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete(
    "/organizations/{org_id}/attachments/{attachment_id}",
    response_model=AttachmentDeleteRead,
)
async def delete_attachment(
    attachment_id: uuid.UUID,
    request: Request,
    org_ctx: OrganizationContext = Depends(require_org_access()),
    db: AsyncSession = Depends(get_db),
) -> AttachmentDeleteRead:
    service = AttachmentService(db)
    return await service.delete_attachment(org_ctx, attachment_id, request=request)
