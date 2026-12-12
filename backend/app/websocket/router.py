import uuid
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.permissions import OrgPermission, org_role_has_permission
from app.core.security import decode_access_token
from app.database.redis import get_redis
from app.database.session import clear_tenant_context, get_db, set_tenant_context
from app.modules.auth.models import User, UserSession
from app.modules.boards.models import Board, BoardMembership
from app.modules.organizations.models import OrganizationMembership
from app.modules.projects.models import Project, ProjectMembership
from app.websocket.manager import ws_manager

router = APIRouter(tags=["WebSockets"])


@router.websocket("/ws/subscribe")
async def subscribe_room(
    websocket: WebSocket,
    org_id: uuid.UUID = Query(...),
    channel: str = Query(..., description="directory | audit | user:me | project:<uuid> | board:<uuid>"),
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> None:
    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(str(payload["sub"]))
    except (JWTError, ValueError):
        await websocket.close(code=4401)
        return

    jti = payload.get("jti")
    sid = payload.get("sid")
    redis = await get_redis()
    if (jti and await redis.get(f"taskflow:revoked_jti:{jti}")) or (
        sid and await redis.get(f"taskflow:revoked_sid:{sid}")
    ):
        await websocket.close(code=4401)
        return

    effective_role = "MEMBER"
    try:
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None or not user.is_active:
            await websocket.close(code=4401)
            return

        if sid:
            sess = (
                await db.execute(
                    select(UserSession).where(
                        UserSession.id == uuid.UUID(str(sid)), UserSession.user_id == user.id
                    )
                )
            ).scalar_one_or_none()
            if sess is None or sess.revoked_at is not None:
                await websocket.close(code=4401)
                return

        await set_tenant_context(db, org_id)
        membership = (
            await db.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == org_id,
                    OrganizationMembership.user_id == user.id,
                    OrganizationMembership.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()

        if membership is None and not user.is_superadmin:
            await websocket.close(code=4403)
            return

        if membership is not None:
            effective_role = membership.role

        if channel == "user:me":
            allowed = user.is_superadmin or (membership is not None)
        elif channel == "directory":
            allowed = user.is_superadmin or (
                membership is not None
                and org_role_has_permission(membership.role, OrgPermission.VIEW_DIRECTORY)
            )
        elif channel == "audit":
            allowed = user.is_superadmin or (
                membership is not None
                and org_role_has_permission(membership.role, OrgPermission.VIEW_AUDIT_LOGS)
            )
        elif channel.startswith("project:"):
            try:
                proj_id = uuid.UUID(channel.split(":", 1)[1])
            except ValueError:
                await websocket.close(code=4400)
                return
            proj = (
                await db.execute(
                    select(Project).where(
                        Project.id == proj_id,
                        Project.organization_id == org_id,
                        Project.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if proj is None:
                await websocket.close(code=4404)
                return

            pm = (
                await db.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == proj_id,
                        ProjectMembership.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()

            if user.is_superadmin or (
                membership is not None and membership.role in ("ORG_OWNER", "ORG_ADMIN")
            ):
                allowed = True
                effective_role = "PROJECT_ADMIN"
            else:
                allowed = pm is not None
                if pm is not None:
                    effective_role = "GUEST" if (membership and membership.role == "GUEST") else pm.role
        elif channel.startswith("board:"):
            try:
                board_id = uuid.UUID(channel.split(":", 1)[1])
            except ValueError:
                await websocket.close(code=4400)
                return
            board = (
                await db.execute(
                    select(Board).where(
                        Board.id == board_id,
                        Board.organization_id == org_id,
                    )
                )
            ).scalar_one_or_none()
            if board is None:
                await websocket.close(code=4404)
                return

            pm = (
                await db.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == board.project_id,
                        ProjectMembership.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()

            if user.is_superadmin or (
                membership is not None and membership.role in ("ORG_OWNER", "ORG_ADMIN")
            ):
                allowed = True
                effective_role = "PROJECT_ADMIN"
            elif pm is None:
                allowed = False
            else:
                effective_role = "GUEST" if (membership and membership.role == "GUEST") else pm.role
                if board.visibility == "INTERNAL_ONLY" and effective_role == "GUEST":
                    allowed = False
                elif board.visibility == "PRIVATE" and effective_role not in ("PROJECT_ADMIN", "PROJECT_LEAD"):
                    bm = (
                        await db.execute(
                            select(BoardMembership).where(
                                BoardMembership.board_id == board.id,
                                BoardMembership.user_id == user.id,
                            )
                        )
                    ).scalar_one_or_none()
                    allowed = bm is not None
                else:
                    allowed = True
        else:
            await websocket.close(code=4400)
            return

        if not allowed:
            await websocket.close(code=4403)
            return
    finally:
        await clear_tenant_context(db)

    await ws_manager.ensure_pubsub_listener()
    resolved_channel = f"user:{user.id}" if channel == "user:me" else channel
    room_key = f"org:{org_id}:{resolved_channel}"
    await ws_manager.connect(room_key, websocket, role=effective_role)
    await websocket.send_json({"type": "subscribed", "room": room_key, "role": effective_role})
    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect(room_key, websocket)
