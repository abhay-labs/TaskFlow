from datetime import datetime, timezone
import math
from typing import Optional
import uuid
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ForbiddenError, NotFoundError
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.modules.comments.models import IssueComment
from app.modules.comments.schemas import (
    CommentAuthorRead,
    CommentCreateRequest,
    CommentRead,
    CommentUpdateRequest,
    PaginatedCommentsRead,
)
from app.modules.issues.history import record_issue_history
from app.modules.issues.models import Issue
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.projects.dependencies import ProjectContext, load_project_context
from app.websocket.publisher import publish_realtime_event


class CommentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _resolve_issue_and_pctx(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        permission: ProjectPermission,
    ) -> tuple[Issue, ProjectContext]:
        issue = (
            await self.db.execute(
                select(Issue).where(
                    Issue.id == issue_id,
                    Issue.organization_id == org_ctx.organization.id,
                    Issue.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if issue is None:
            raise NotFoundError("Issue not found", code="issue_not_found")
        pctx = await load_project_context(org_ctx, issue.project_id, self.db, permission)
        return issue, pctx

    @staticmethod
    def _to_read(comment: IssueComment) -> CommentRead:
        return CommentRead(
            id=comment.id,
            organization_id=comment.organization_id,
            project_id=comment.project_id,
            issue_id=comment.issue_id,
            author_id=comment.author_id,
            author=CommentAuthorRead(
                id=comment.author.id,
                full_name=comment.author.full_name,
            ),
            content=comment.content,
            visibility=comment.visibility,
            is_edited=comment.is_edited,
            edited_at=comment.edited_at,
            created_at=comment.created_at,
            updated_at=comment.updated_at,
        )

    async def list_comments(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedCommentsRead:
        issue, pctx = await self._resolve_issue_and_pctx(
            org_ctx, issue_id, ProjectPermission.VIEW_PROJECT
        )
        can_view_internal = project_role_has_permission(
            pctx.effective_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        )

        filters = [
            IssueComment.issue_id == issue.id,
            IssueComment.organization_id == org_ctx.organization.id,
            IssueComment.is_deleted.is_(False),
        ]
        # Critical Guest boundary: server-side exclusion of INTERNAL comments
        if not can_view_internal:
            filters.append(IssueComment.visibility == "EXTERNAL")

        total = int(
            (await self.db.execute(select(func.count(IssueComment.id)).where(*filters))).scalar_one()
        )
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        rows = (
            await self.db.execute(
                select(IssueComment)
                .options(selectinload(IssueComment.author))
                .where(*filters)
                .order_by(IssueComment.created_at.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()

        return PaginatedCommentsRead(
            items=[self._to_read(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def add_comment(
        self,
        org_ctx: OrganizationContext,
        issue_id: uuid.UUID,
        payload: CommentCreateRequest,
    ) -> CommentRead:
        issue, pctx = await self._resolve_issue_and_pctx(
            org_ctx, issue_id, ProjectPermission.ADD_COMMENT
        )
        if pctx.project.is_archived or issue.is_archived:
            raise AppError("Archived project or issue does not accept new comments", code="record_archived")

        clean_content = payload.content.strip()
        if not clean_content:
            raise AppError("Comment content cannot be empty", code="empty_comment")

        visibility = payload.visibility
        if pctx.effective_role == "GUEST":
            if visibility == "INTERNAL":
                raise ForbiddenError(
                    "External guests cannot post INTERNAL comments",
                    code="guest_internal_comments_denied",
                )
            visibility = "EXTERNAL"

        comment = IssueComment(
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            author_id=org_ctx.user.id,
            content=clean_content,
            visibility=visibility,
        )
        self.db.add(comment)
        await self.db.flush()

        await record_issue_history(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=org_ctx.user.id,
            event_type="COMMENT_CREATED",
            field_name="comment",
            new_value=visibility,
            visibility=visibility,
            metadata={"comment_id": str(comment.id), "visibility": visibility},
        )
        loaded = (
            await self.db.execute(
                select(IssueComment)
                .options(selectinload(IssueComment.author))
                .where(IssueComment.id == comment.id)
            )
        ).scalar_one()
        out = self._to_read(loaded)
        await self.db.commit()
        await publish_realtime_event(
            event_type="COMMENT_CREATED",
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            visibility=visibility,
            payload={
                "issue_id": str(issue.id),
                "issue_key": issue.issue_key,
                "comment_id": str(out.id),
                "visibility": visibility,
                "author_name": out.author.full_name,
            },
        )
        return out

    async def update_comment(
        self,
        org_ctx: OrganizationContext,
        comment_id: uuid.UUID,
        payload: CommentUpdateRequest,
    ) -> CommentRead:
        comment = (
            await self.db.execute(
                select(IssueComment)
                .options(selectinload(IssueComment.author))
                .where(
                    IssueComment.id == comment_id,
                    IssueComment.organization_id == org_ctx.organization.id,
                    IssueComment.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if comment is None:
            raise NotFoundError("Comment not found", code="comment_not_found")

        pctx = await load_project_context(org_ctx, comment.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")

        can_view_internal = project_role_has_permission(
            pctx.effective_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        )
        if comment.visibility == "INTERNAL" and not can_view_internal:
            raise ForbiddenError("Cannot access internal comments", code="guest_internal_comments_denied")

        is_author = comment.author_id == org_ctx.user.id
        is_moderator = project_role_has_permission(pctx.effective_role, ProjectPermission.MODERATE_COMMENTS)
        if not is_author and not is_moderator:
            raise ForbiddenError("Only the comment author or a moderator can edit this comment")

        if payload.visibility is not None:
            if pctx.effective_role == "GUEST" and payload.visibility == "INTERNAL":
                raise ForbiddenError(
                    "External guests cannot escalate comment visibility to INTERNAL",
                    code="guest_visibility_escalation_denied",
                )
            comment.visibility = payload.visibility

        if payload.content is not None:
            cleaned = payload.content.strip()
            if not cleaned:
                raise AppError("Comment content cannot be empty", code="empty_comment")
            comment.content = cleaned

        comment.is_edited = True
        comment.edited_at = datetime.now(timezone.utc)

        await record_issue_history(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=comment.project_id,
            issue_id=comment.issue_id,
            actor_id=org_ctx.user.id,
            event_type="COMMENT_EDITED",
            field_name="comment",
            new_value=comment.visibility,
            visibility=comment.visibility,
            metadata={"comment_id": str(comment.id), "visibility": comment.visibility},
        )
        out = self._to_read(comment)
        await self.db.commit()
        return out

    async def delete_comment(
        self,
        org_ctx: OrganizationContext,
        comment_id: uuid.UUID,
    ) -> None:
        comment = (
            await self.db.execute(
                select(IssueComment).where(
                    IssueComment.id == comment_id,
                    IssueComment.organization_id == org_ctx.organization.id,
                    IssueComment.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if comment is None:
            raise NotFoundError("Comment not found", code="comment_not_found")

        pctx = await load_project_context(org_ctx, comment.project_id, self.db, ProjectPermission.VIEW_PROJECT)
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")

        can_view_internal = project_role_has_permission(
            pctx.effective_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        )
        if comment.visibility == "INTERNAL" and not can_view_internal:
            raise ForbiddenError("Cannot access internal comments", code="guest_internal_comments_denied")

        is_author = comment.author_id == org_ctx.user.id
        is_moderator = project_role_has_permission(pctx.effective_role, ProjectPermission.MODERATE_COMMENTS)
        if not is_author and not is_moderator:
            raise ForbiddenError("Only the comment author or a moderator can delete this comment")

        comment.is_deleted = True
        comment.deleted_at = datetime.now(timezone.utc)
        comment.deleted_by_id = org_ctx.user.id

        await record_issue_history(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=comment.project_id,
            issue_id=comment.issue_id,
            actor_id=org_ctx.user.id,
            event_type="COMMENT_DELETED",
            field_name="comment",
            old_value=comment.visibility,
            visibility=comment.visibility,
            metadata={"comment_id": str(comment.id), "visibility": comment.visibility},
        )
        await self.db.commit()
