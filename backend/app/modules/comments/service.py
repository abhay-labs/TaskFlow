from datetime import datetime, timezone
import math
from typing import Optional
import uuid
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import AppError, ForbiddenError, NotFoundError
from app.core.permissions import ProjectPermission, project_role_has_permission
from app.modules.comments.mentions import validate_mention_targets
from app.modules.comments.models import CommentMention, IssueComment
from app.modules.comments.schemas import (
    CommentAuthorRead,
    CommentCreateRequest,
    CommentMentionRead,
    CommentRead,
    CommentUpdateRequest,
    PaginatedCommentsRead,
)
from app.modules.issues.history import record_issue_history
from app.modules.notifications.outbox import (
    build_outbox_idempotency_key,
    enqueue_notification_outbox,
)
from app.modules.automation.outbox import (
    build_automation_idempotency_key,
    enqueue_automation_outbox,
)
from app.workers.tasks import dispatch_automation_outbox, dispatch_notification_outbox
from app.modules.issues.models import Issue
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.projects.dependencies import ProjectContext, load_project_context
from app.websocket.publisher import publish_realtime_event

MAX_THREAD_DEPTH = 4
TOMBSTONE_TEXT = "[Comment deleted]"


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
    def _to_read(
        comment: IssueComment, *, replies: Optional[list[CommentRead]] = None
    ) -> CommentRead:
        if comment.is_deleted:
            content_out = TOMBSTONE_TEXT
            mentions_out: list[CommentMentionRead] = []
            author_out = CommentAuthorRead(id=comment.author_id, full_name="Deleted User")
        else:
            content_out = comment.content
            mentions_out = [
                CommentMentionRead(
                    user_id=m.mentioned_user_id,
                    full_name=m.mentioned_user.full_name if m.mentioned_user else "Member",
                )
                for m in (comment.mentions or [])
            ]
            author_out = CommentAuthorRead(
                id=comment.author.id,
                full_name=comment.author.full_name,
            )

        return CommentRead(
            id=comment.id,
            organization_id=comment.organization_id,
            project_id=comment.project_id,
            issue_id=comment.issue_id,
            author_id=comment.author_id,
            author=author_out,
            parent_comment_id=comment.parent_comment_id,
            thread_depth=comment.thread_depth,
            content=content_out,
            visibility=comment.visibility,
            is_edited=comment.is_edited if not comment.is_deleted else False,
            edited_at=comment.edited_at if not comment.is_deleted else None,
            is_deleted=comment.is_deleted,
            mentions=mentions_out,
            replies=replies if replies is not None else [],
            created_at=comment.created_at,
            updated_at=comment.updated_at,
        )

    async def _load_comment_full(self, comment_id: uuid.UUID) -> IssueComment:
        return (
            await self.db.execute(
                select(IssueComment)
                .execution_options(populate_existing=True)
                .options(
                    selectinload(IssueComment.author),
                    selectinload(IssueComment.mentions).selectinload(CommentMention.mentioned_user),
                )
                .where(IssueComment.id == comment_id)
            )
        ).scalar_one()

    async def get_comment(
        self, org_ctx: OrganizationContext, comment_id: uuid.UUID
    ) -> CommentRead:
        comment = (
            await self.db.execute(
                select(IssueComment)
                .join(Issue, Issue.id == IssueComment.issue_id)
                .options(
                    selectinload(IssueComment.author),
                    selectinload(IssueComment.mentions).selectinload(CommentMention.mentioned_user),
                )
                .where(
                    IssueComment.id == comment_id,
                    IssueComment.organization_id == org_ctx.organization.id,
                    Issue.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if comment is None:
            raise NotFoundError("Comment not found", code="comment_not_found")

        pctx = await load_project_context(
            org_ctx, comment.project_id, self.db, ProjectPermission.VIEW_PROJECT
        )
        can_view_internal = project_role_has_permission(
            pctx.effective_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        )
        if comment.visibility == "INTERNAL" and not can_view_internal:
            raise ForbiddenError(
                "External guests cannot access internal comments",
                code="guest_internal_comments_denied",
            )
        return self._to_read(comment)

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

        vis_filters = [
            IssueComment.issue_id == issue.id,
            IssueComment.organization_id == org_ctx.organization.id,
        ]
        # Critical Guest boundary: server-side exclusion of INTERNAL comments & replies
        if not can_view_internal:
            vis_filters.append(IssueComment.visibility == "EXTERNAL")

        root_filters = [*vis_filters, IssueComment.parent_comment_id.is_(None)]
        total_roots = int(
            (await self.db.execute(select(func.count(IssueComment.id)).where(*root_filters))).scalar_one()
        )
        total_comments = int(
            (await self.db.execute(select(func.count(IssueComment.id)).where(*vis_filters))).scalar_one()
        )
        total_pages = max(1, math.ceil(total_roots / page_size)) if total_roots > 0 else 1

        root_rows = (
            await self.db.execute(
                select(IssueComment)
                .options(
                    selectinload(IssueComment.author),
                    selectinload(IssueComment.mentions).selectinload(CommentMention.mentioned_user),
                )
                .where(*root_filters)
                .order_by(IssueComment.created_at.asc(), IssueComment.id.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()

        if not root_rows:
            return PaginatedCommentsRead(
                items=[],
                total=total_roots,
                total_comments=total_comments,
                page=page,
                page_size=page_size,
                total_pages=total_pages,
            )

        descendant_rows = (
            await self.db.execute(
                select(IssueComment)
                .options(
                    selectinload(IssueComment.author),
                    selectinload(IssueComment.mentions).selectinload(CommentMention.mentioned_user),
                )
                .where(*vis_filters, IssueComment.parent_comment_id.is_not(None))
                .order_by(IssueComment.created_at.asc(), IssueComment.id.asc())
            )
        ).scalars().all()

        children_map: dict[uuid.UUID, list[IssueComment]] = {}
        for row in descendant_rows:
            if row.parent_comment_id is not None:
                children_map.setdefault(row.parent_comment_id, []).append(row)

        def build_tree(node: IssueComment, visited: set[uuid.UUID]) -> CommentRead:
            if node.id in visited:
                return self._to_read(node, replies=[])
            visited.add(node.id)
            child_nodes = [
                build_tree(child, visited) for child in children_map.get(node.id, [])
            ]
            return self._to_read(node, replies=child_nodes)

        items = [build_tree(root, set()) for root in root_rows]
        return PaginatedCommentsRead(
            items=items,
            total=total_roots,
            total_comments=total_comments,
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
            raise AppError(
                "Archived project or issue does not accept new comments",
                code="record_archived",
            )

        clean_content = payload.content.strip()
        if not clean_content:
            raise AppError("Comment content cannot be empty", code="empty_comment")

        parent_comment: Optional[IssueComment] = None
        computed_depth = 0
        visibility = payload.visibility
        can_view_internal = project_role_has_permission(
            pctx.effective_role, ProjectPermission.VIEW_INTERNAL_COMMENTS
        )

        if payload.parent_comment_id is not None:
            parent_stmt = select(IssueComment).where(
                IssueComment.id == payload.parent_comment_id,
                IssueComment.organization_id == org_ctx.organization.id,
            )
            if self.db.bind and self.db.bind.dialect.name == "postgresql":
                parent_stmt = parent_stmt.with_for_update(read=True)
            parent_comment = (await self.db.execute(parent_stmt)).scalar_one_or_none()
            if parent_comment is None:
                raise NotFoundError("Parent comment not found", code="parent_comment_not_found")
            if parent_comment.project_id != issue.project_id or parent_comment.issue_id != issue.id:
                raise AppError(
                    "Parent comment must belong to the same issue and project",
                    code="invalid_parent_comment",
                )
            if parent_comment.visibility == "INTERNAL" and not can_view_internal:
                raise ForbiddenError(
                    "External guests cannot access or reply to INTERNAL comments",
                    code="guest_internal_comments_denied",
                )
            if parent_comment.is_deleted:
                raise AppError(
                    "Cannot post replies to a deleted comment",
                    code="parent_comment_deleted",
                )

            computed_depth = parent_comment.thread_depth + 1
            if computed_depth > MAX_THREAD_DEPTH:
                raise AppError(
                    f"Maximum comment reply depth of {MAX_THREAD_DEPTH} exceeded",
                    code="max_comment_depth_exceeded",
                )

            # Reply strictly inherits parent's visibility; reject explicit mismatch
            if "visibility" in payload.model_fields_set and payload.visibility != parent_comment.visibility:
                if pctx.effective_role == "GUEST" and payload.visibility == "INTERNAL":
                    raise ForbiddenError(
                        "External guests cannot post INTERNAL comments",
                        code="guest_internal_comments_denied",
                    )
                raise AppError(
                    "Replies must inherit their parent comment visibility",
                    code="reply_visibility_mismatch",
                )
            visibility = parent_comment.visibility
        else:
            if pctx.effective_role == "GUEST":
                if visibility == "INTERNAL":
                    raise ForbiddenError(
                        "External guests cannot post INTERNAL comments",
                        code="guest_internal_comments_denied",
                    )
                visibility = "EXTERNAL"

        mentioned_users = await validate_mention_targets(
            self.db,
            org_ctx.organization.id,
            pctx.project,
            visibility,
            payload.mention_user_ids,
        )

        comment = IssueComment(
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            author_id=org_ctx.user.id,
            parent_comment_id=parent_comment.id if parent_comment else None,
            thread_depth=computed_depth,
            content=clean_content,
            visibility=visibility,
        )
        self.db.add(comment)
        await self.db.flush()

        for target_user in mentioned_users:
            self.db.add(
                CommentMention(
                    organization_id=org_ctx.organization.id,
                    project_id=issue.project_id,
                    issue_id=issue.id,
                    comment_id=comment.id,
                    mentioned_user_id=target_user.id,
                    mentioning_user_id=org_ctx.user.id,
                )
            )
        await self.db.flush()

        history_event = "COMMENT_REPLIED" if parent_comment is not None else "COMMENT_CREATED"
        await record_issue_history(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            issue_id=issue.id,
            actor_id=org_ctx.user.id,
            event_type=history_event,
            field_name="comment",
            new_value=visibility,
            visibility=visibility,
            metadata={
                "comment_id": str(comment.id),
                "parent_comment_id": str(parent_comment.id) if parent_comment else None,
                "thread_depth": computed_depth,
                "visibility": visibility,
                "mention_count": len(mentioned_users),
            },
        )
        loaded = await self._load_comment_full(comment.id)
        out = self._to_read(loaded)
        mentioned_id_strs = [str(u.id) for u in mentioned_users]
        mentioned_id_set = {u.id for u in mentioned_users}

        enqueued_outbox = False
        if mentioned_id_strs:
            await enqueue_notification_outbox(
                self.db,
                organization_id=org_ctx.organization.id,
                event_type="COMMENT_MENTIONED",
                aggregate_type="issue_comment",
                aggregate_id=comment.id,
                actor_user_id=org_ctx.user.id,
                payload={
                    "project_id": str(issue.project_id),
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "comment_id": str(comment.id),
                    "mentioned_user_ids": mentioned_id_strs,
                    "visibility": visibility,
                },
                idempotency_key=build_outbox_idempotency_key(
                    "COMMENT_MENTIONED", "issue_comment", comment.id, "create"
                ),
            )
            enqueued_outbox = True

        if parent_comment is not None:
            reply_targets = {
                uid
                for uid in (parent_comment.author_id, issue.assignee_id, issue.reporter_id)
                if uid is not None and uid != org_ctx.user.id and uid not in mentioned_id_set
            }
            if reply_targets:
                await enqueue_notification_outbox(
                    self.db,
                    organization_id=org_ctx.organization.id,
                    event_type="COMMENT_REPLIED",
                    aggregate_type="issue_comment",
                    aggregate_id=comment.id,
                    actor_user_id=org_ctx.user.id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "comment_id": str(comment.id),
                        "parent_comment_id": str(parent_comment.id),
                        "parent_author_id": str(parent_comment.author_id),
                        "visibility": visibility,
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "COMMENT_REPLIED", "issue_comment", comment.id
                    ),
                )
                enqueued_outbox = True
        else:
            comment_targets = {
                uid
                for uid in (issue.assignee_id, issue.reporter_id)
                if uid is not None and uid != org_ctx.user.id and uid not in mentioned_id_set
            }
            if comment_targets:
                await enqueue_notification_outbox(
                    self.db,
                    organization_id=org_ctx.organization.id,
                    event_type="COMMENT_CREATED",
                    aggregate_type="issue_comment",
                    aggregate_id=comment.id,
                    actor_user_id=org_ctx.user.id,
                    payload={
                        "project_id": str(issue.project_id),
                        "issue_id": str(issue.id),
                        "issue_key": issue.issue_key,
                        "comment_id": str(comment.id),
                        "visibility": visibility,
                    },
                    idempotency_key=build_outbox_idempotency_key(
                        "COMMENT_CREATED", "issue_comment", comment.id
                    ),
                )
                enqueued_outbox = True

        await enqueue_automation_outbox(
            self.db,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            event_type="COMMENT_CREATED",
            aggregate_type="issue_comment",
            aggregate_id=comment.id,
            actor_user_id=org_ctx.user.id,
            payload={
                "issue_id": str(issue.id),
                "comment_id": str(comment.id),
                "comment_visibility": visibility,
            },
            idempotency_key=build_automation_idempotency_key(
                "COMMENT_CREATED", "issue_comment", comment.id
            ),
        )
        await self.db.commit()
        if enqueued_outbox:
            dispatch_notification_outbox(org_ctx.organization.id)
        dispatch_automation_outbox(org_ctx.organization.id)

        await publish_realtime_event(
            event_type=history_event,
            organization_id=org_ctx.organization.id,
            project_id=issue.project_id,
            visibility=visibility,
            payload={
                "issue_id": str(issue.id),
                "issue_key": issue.issue_key,
                "comment_id": str(out.id),
                "parent_comment_id": str(out.parent_comment_id) if out.parent_comment_id else None,
                "thread_depth": out.thread_depth,
                "visibility": visibility,
                "author_id": str(out.author_id),
                "author_name": out.author.full_name,
            },
        )
        if mentioned_id_strs:
            await publish_realtime_event(
                event_type="COMMENT_MENTIONED",
                organization_id=org_ctx.organization.id,
                project_id=issue.project_id,
                visibility=visibility,
                payload={
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "comment_id": str(out.id),
                    "mentioned_user_ids": mentioned_id_strs,
                    "visibility": visibility,
                    "author_id": str(out.author_id),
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

        if payload.visibility is not None and payload.visibility != comment.visibility:
            if pctx.effective_role == "GUEST" and payload.visibility == "INTERNAL":
                raise ForbiddenError(
                    "External guests cannot escalate comment visibility to INTERNAL",
                    code="guest_visibility_escalation_denied",
                )
            if comment.parent_comment_id is not None:
                raise AppError(
                    "Reply visibility is locked to its parent comment",
                    code="reply_visibility_locked",
                )
            reply_count = int(
                (
                    await self.db.execute(
                        select(func.count(IssueComment.id)).where(
                            IssueComment.parent_comment_id == comment.id
                        )
                    )
                ).scalar_one()
            )
            if reply_count > 0:
                raise AppError(
                    "Cannot change visibility of a comment that already has replies",
                    code="comment_has_replies",
                )
            if payload.visibility == "INTERNAL" and payload.mention_user_ids is None:
                existing_mention_ids = list(
                    (
                        await self.db.execute(
                            select(CommentMention.mentioned_user_id).where(
                                CommentMention.comment_id == comment.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if existing_mention_ids:
                    await validate_mention_targets(
                        self.db,
                        org_ctx.organization.id,
                        pctx.project,
                        "INTERNAL",
                        existing_mention_ids,
                    )
            comment.visibility = payload.visibility

        if payload.content is not None:
            cleaned = payload.content.strip()
            if not cleaned:
                raise AppError("Comment content cannot be empty", code="empty_comment")
            comment.content = cleaned

        newly_mentioned_ids: list[str] = []
        if payload.mention_user_ids is not None:
            existing_ids = set(
                (
                    await self.db.execute(
                        select(CommentMention.mentioned_user_id).where(
                            CommentMention.comment_id == comment.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            validated_users = await validate_mention_targets(
                self.db,
                org_ctx.organization.id,
                pctx.project,
                comment.visibility,
                payload.mention_user_ids,
            )
            await self.db.execute(
                delete(CommentMention).where(CommentMention.comment_id == comment.id)
            )
            for target_user in validated_users:
                self.db.add(
                    CommentMention(
                        organization_id=org_ctx.organization.id,
                        project_id=comment.project_id,
                        issue_id=comment.issue_id,
                        comment_id=comment.id,
                        mentioned_user_id=target_user.id,
                        mentioning_user_id=org_ctx.user.id,
                    )
                )
                if target_user.id not in existing_ids:
                    newly_mentioned_ids.append(str(target_user.id))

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
        loaded = await self._load_comment_full(comment.id)
        out = self._to_read(loaded)
        if newly_mentioned_ids:
            await enqueue_notification_outbox(
                self.db,
                organization_id=org_ctx.organization.id,
                event_type="COMMENT_MENTIONED",
                aggregate_type="issue_comment",
                aggregate_id=comment.id,
                actor_user_id=org_ctx.user.id,
                payload={
                    "project_id": str(out.project_id),
                    "issue_id": str(out.issue_id),
                    "comment_id": str(out.id),
                    "mentioned_user_ids": newly_mentioned_ids,
                    "visibility": out.visibility,
                },
                idempotency_key=build_outbox_idempotency_key(
                    "COMMENT_MENTIONED",
                    "issue_comment",
                    comment.id,
                    "edit",
                    comment.edited_at.isoformat(),
                    ",".join(sorted(newly_mentioned_ids)),
                ),
            )
        await self.db.commit()
        if newly_mentioned_ids:
            dispatch_notification_outbox(org_ctx.organization.id)

        await publish_realtime_event(
            event_type="COMMENT_UPDATED",
            organization_id=org_ctx.organization.id,
            project_id=out.project_id,
            visibility=out.visibility,
            payload={
                "issue_id": str(out.issue_id),
                "comment_id": str(out.id),
                "parent_comment_id": str(out.parent_comment_id) if out.parent_comment_id else None,
                "visibility": out.visibility,
                "is_edited": True,
                "author_id": str(out.author_id),
                "author_name": out.author.full_name,
            },
        )
        if newly_mentioned_ids:
            await publish_realtime_event(
                event_type="COMMENT_MENTIONED",
                organization_id=org_ctx.organization.id,
                project_id=out.project_id,
                visibility=out.visibility,
                payload={
                    "issue_id": str(out.issue_id),
                    "comment_id": str(out.id),
                    "mentioned_user_ids": newly_mentioned_ids,
                    "visibility": out.visibility,
                    "author_id": str(out.author_id),
                    "author_name": out.author.full_name,
                },
            )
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

        # Preserve thread structure via safe tombstone while scrubbing sensitive original text & mentions
        comment.is_deleted = True
        comment.content = TOMBSTONE_TEXT
        comment.deleted_at = datetime.now(timezone.utc)
        comment.deleted_by_id = org_ctx.user.id
        await self.db.execute(
            delete(CommentMention).where(CommentMention.comment_id == comment.id)
        )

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
        c_id = comment.id
        p_id = comment.parent_comment_id
        proj_id = comment.project_id
        issue_id = comment.issue_id
        vis = comment.visibility
        await self.db.commit()

        await publish_realtime_event(
            event_type="COMMENT_DELETED",
            organization_id=org_ctx.organization.id,
            project_id=proj_id,
            visibility=vis,
            payload={
                "issue_id": str(issue_id),
                "comment_id": str(c_id),
                "parent_comment_id": str(p_id) if p_id else None,
                "visibility": vis,
                "is_deleted": True,
            },
        )
