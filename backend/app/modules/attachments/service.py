from functools import partial
import logging
from typing import Optional
from urllib.parse import quote
import uuid
import anyio
from fastapi import Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError, NotFoundError
from app.core.middleware import enforce_rate_limit
from app.core.permissions import ProjectPermission
from app.database.base import utc_now
from app.integrations.storage import get_storage_backend
from app.modules.attachments.models import Attachment
from app.modules.attachments.schemas import (
    AttachmentDeleteRead,
    AttachmentPresignedUrlRead,
    AttachmentRead,
    AttachmentUploaderSummary,
)
from app.modules.attachments.validation import validate_upload_payload
from app.modules.issues.history import record_issue_history
from app.modules.issues.models import Issue
from app.modules.notifications.audit import record_audit_event
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.projects.dependencies import ProjectContext, load_project_context

logger = logging.getLogger("taskflow.attachments")


def build_content_disposition(filename: str) -> str:
    """Construct a safe RFC 6266 Content-Disposition attachment header."""
    ascii_fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in {'"', "\\", ";"} else "_" for ch in filename)
    encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback or 'download'}\"; filename*=UTF-8''{encoded}"


class AttachmentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _can_delete(pctx: ProjectContext, attachment: Attachment) -> bool:
        if pctx.effective_role in {"PROJECT_ADMIN", "PROJECT_LEAD"}:
            return True
        if pctx.effective_role == "DEVELOPER":
            return attachment.uploader_id == pctx.org_ctx.user.id
        return False

    @staticmethod
    def _serialize(attachment: Attachment, pctx: ProjectContext) -> AttachmentRead:
        hide_email = pctx.effective_role == "GUEST"
        uploader_summary = None
        if attachment.uploader is not None:
            uploader_summary = AttachmentUploaderSummary(
                id=attachment.uploader.id,
                full_name=attachment.uploader.full_name,
                email=None if hide_email else attachment.uploader.email,
            )
        return AttachmentRead(
            id=attachment.id,
            organization_id=attachment.organization_id,
            project_id=attachment.project_id,
            issue_id=attachment.issue_id,
            uploader_id=attachment.uploader_id,
            uploader=uploader_summary,
            original_filename=attachment.original_filename,
            mime_type=attachment.mime_type,
            size_bytes=attachment.size_bytes,
            checksum_sha256=attachment.checksum_sha256,
            status=attachment.status,
            can_delete=AttachmentService._can_delete(pctx, attachment),
            created_at=attachment.created_at,
            updated_at=attachment.updated_at,
        )

    async def _load_issue_or_404(self, org_id: uuid.UUID, issue_id: uuid.UUID) -> Issue:
        issue = (
            await self.db.execute(
                select(Issue).where(
                    Issue.id == issue_id,
                    Issue.organization_id == org_id,
                    Issue.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        return issue

    async def _read_upload_bounded(self, file: UploadFile, max_bytes: int) -> bytes:
        chunks: list[bytes] = []
        total = 0
        chunk_size = 256 * 1024
        while True:
            chunk = await file.read(chunk_size)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise AppError(
                    f"File exceeds maximum allowed size of {max_bytes} bytes",
                    code="attachment_too_large",
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                )
            chunks.append(chunk)
        return b"".join(chunks)

    async def upload_attachment(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        upload: UploadFile,
        *,
        request: Optional[Request] = None,
    ) -> AttachmentRead:
        settings = get_settings()
        issue = await self._load_issue_or_404(org_ctx.organization.id, issue_id)
        pctx = await load_project_context(
            org_ctx,
            issue.project_id,
            self.db,
            ProjectPermission.UPLOAD_ATTACHMENT,
        )
        if pctx.project.status != "ACTIVE" or issue.is_archived:
            raise AppError(
                "Cannot upload attachments to an archived project or issue",
                code="resource_archived",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        await enforce_rate_limit(
            f"upload:{org_ctx.user.id}:{org_ctx.organization.id}",
            settings.RATE_LIMIT_UPLOAD_PER_MIN,
            window_seconds=60,
        )

        data = await self._read_upload_bounded(upload, settings.MAX_UPLOAD_BYTES)
        validated = validate_upload_payload(
            raw_filename=upload.filename,
            declared_mime=upload.content_type,
            data=data,
            settings=settings,
        )

        att_id = uuid.uuid4()
        storage_key = (
            f"orgs/{org_ctx.organization.id}/projects/{issue.project_id}/"
            f"issues/{issue.id}/{uuid.uuid4().hex}{validated.extension}"
        )

        att = Attachment(
            id=att_id,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            uploader_id=org_ctx.user.id,
            original_filename=validated.original_filename,
            storage_key=storage_key,
            mime_type=validated.mime_type,
            size_bytes=validated.size_bytes,
            checksum_sha256=validated.checksum_sha256,
            status="PENDING",
        )
        self.db.add(att)
        await self.db.flush()

        storage = get_storage_backend()
        try:
            await anyio.to_thread.run_sync(
                storage.put_object, storage_key, data, validated.mime_type
            )
        except Exception as exc:
            logger.exception("Failed writing object %s to storage backend", storage_key)
            await self.db.rollback()
            raise AppError(
                "Failed to store attachment binary in object storage",
                code="storage_upload_failed",
                status_code=status.HTTP_502_BAD_GATEWAY,
            ) from exc

        att.status = "READY"
        await record_issue_history(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=org_ctx.user.id,
            event_type="ATTACHMENT_UPLOADED",
            field_name="attachments",
            old_value=None,
            new_value=validated.original_filename,
            visibility="EXTERNAL",
            metadata={
                "attachment_id": str(att.id),
                "mime_type": validated.mime_type,
                "size_bytes": validated.size_bytes,
            },
        )
        await record_audit_event(
            self.db,
            action="attachment.upload",
            resource_type="attachment",
            resource_id=str(att.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={
                "issue_id": str(issue.id),
                "project_id": str(issue.project_id),
                "filename": validated.original_filename,
                "mime_type": validated.mime_type,
                "size_bytes": validated.size_bytes,
            },
        )
        await self.db.flush()

        loaded = (
            await self.db.execute(
                select(Attachment)
                .options(selectinload(Attachment.uploader))
                .where(Attachment.id == att.id)
            )
        ).scalar_one()
        result = self._serialize(loaded, pctx)
        await self.db.commit()
        return result

    async def list_issue_attachments(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
    ) -> list[AttachmentRead]:
        issue = await self._load_issue_or_404(org_ctx.organization.id, issue_id)
        pctx = await load_project_context(
            org_ctx,
            issue.project_id,
            self.db,
            ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        )
        rows = (
            await self.db.execute(
                select(Attachment)
                .options(selectinload(Attachment.uploader))
                .where(
                    Attachment.organization_id == org_ctx.organization.id,
                    Attachment.issue_id == issue.id,
                    Attachment.status == "READY",
                )
                .order_by(Attachment.created_at.asc())
            )
        ).scalars().all()
        return [self._serialize(row, pctx) for row in rows]

    async def _load_authorized_attachment(
        self,
        org_ctx: OrganizationContext,
        attachment_id: uuid.UUID,
        *,
        permission: ProjectPermission,
    ) -> tuple[Attachment, ProjectContext, Issue]:
        att = (
            await self.db.execute(
                select(Attachment)
                .options(selectinload(Attachment.uploader))
                .where(
                    Attachment.id == attachment_id,
                    Attachment.organization_id == org_ctx.organization.id,
                    Attachment.status == "READY",
                )
            )
        ).scalar_one_or_none()
        if att is None:
            raise NotFoundError("Attachment not found", code="attachment_not_found")

        issue = await self._load_issue_or_404(org_ctx.organization.id, att.issue_id)
        pctx = await load_project_context(org_ctx, att.project_id, self.db, permission)
        return att, pctx, issue

    async def get_presigned_download_url(
        self,
        org_ctx: OrganizationContext,
        attachment_id: uuid.UUID,
    ) -> AttachmentPresignedUrlRead:
        settings = get_settings()
        att, _pctx, _issue = await self._load_authorized_attachment(
            org_ctx,
            attachment_id,
            permission=ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        )
        storage = get_storage_backend()
        exists = await anyio.to_thread.run_sync(storage.object_exists, att.storage_key)
        if not exists:
            raise NotFoundError(
                "Attachment binary is missing from object storage",
                code="attachment_object_missing",
            )
        url = await anyio.to_thread.run_sync(
            partial(
                storage.generate_presigned_download_url,
                att.storage_key,
                expires_seconds=settings.ATTACHMENT_PRESIGN_EXPIRY_SECONDS,
                filename=att.original_filename,
                content_type=att.mime_type,
            )
        )
        return AttachmentPresignedUrlRead(
            attachment_id=att.id,
            download_url=url,
            expires_in_seconds=settings.ATTACHMENT_PRESIGN_EXPIRY_SECONDS,
            original_filename=att.original_filename,
            mime_type=att.mime_type,
            size_bytes=att.size_bytes,
        )

    async def get_download_bytes(
        self,
        org_ctx: OrganizationContext,
        attachment_id: uuid.UUID,
    ) -> tuple[Attachment, bytes]:
        att, _pctx, _issue = await self._load_authorized_attachment(
            org_ctx,
            attachment_id,
            permission=ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        )
        storage = get_storage_backend()
        try:
            payload = await anyio.to_thread.run_sync(storage.get_object_bytes, att.storage_key)
        except Exception as exc:
            logger.warning("Failed fetching attachment object %s: %s", att.storage_key, type(exc).__name__)
            raise NotFoundError(
                "Attachment binary is missing from object storage",
                code="attachment_object_missing",
            ) from exc
        return att, payload

    async def delete_attachment(
        self,
        org_ctx: OrganizationContext,
        attachment_id: uuid.UUID,
        *,
        request: Optional[Request] = None,
    ) -> AttachmentDeleteRead:
        att, pctx, issue = await self._load_authorized_attachment(
            org_ctx,
            attachment_id,
            permission=ProjectPermission.DELETE_ATTACHMENT,
        )
        if not self._can_delete(pctx, att):
            raise ForbiddenError(
                "Developers can only delete attachments they uploaded",
                code="attachment_delete_forbidden",
            )
        if pctx.project.status != "ACTIVE" or issue.is_archived:
            raise AppError(
                "Cannot delete attachments on an archived project or issue",
                code="resource_archived",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        deleted_at = utc_now()
        att.status = "DELETED"
        att.deleted_at = deleted_at
        att.deleted_by_id = org_ctx.user.id

        await record_issue_history(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=org_ctx.user.id,
            event_type="ATTACHMENT_DELETED",
            field_name="attachments",
            old_value=att.original_filename,
            new_value=None,
            visibility="EXTERNAL",
            metadata={"attachment_id": str(att.id)},
        )
        await record_audit_event(
            self.db,
            action="attachment.delete",
            resource_type="attachment",
            resource_id=str(att.id),
            organization_id=org_ctx.organization.id,
            actor_id=org_ctx.user.id,
            request=request,
            metadata={
                "issue_id": str(issue.id),
                "project_id": str(issue.project_id),
                "filename": att.original_filename,
                "storage_key": att.storage_key,
            },
        )
        att_id = att.id
        org_id = att.organization_id
        await self.db.commit()

        try:
            from app.workers.tasks import dispatch_attachment_cleanup

            dispatch_attachment_cleanup(str(org_id), str(att_id))
        except Exception as exc:
            logger.warning("Failed dispatching attachment cleanup task for %s: %s", att_id, exc)

        return AttachmentDeleteRead(
            id=att_id,
            status="DELETED",
            deleted_at=deleted_at,
        )
