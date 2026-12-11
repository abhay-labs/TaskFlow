import uuid
from typing import Optional
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import decode_access_token
from app.database.redis import get_redis
from app.database.session import get_db
from app.modules.auth.models import User, UserSession

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Authentication token missing", code="missing_token")

    token = credentials.credentials
    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(str(payload["sub"]))
    except (JWTError, ValueError):
        raise UnauthorizedError("Invalid or expired access token", code="invalid_token")

    jti = payload.get("jti")
    sid = payload.get("sid")
    redis = await get_redis()

    if jti and await redis.get(f"taskflow:revoked_jti:{jti}"):
        raise UnauthorizedError("Access token has been revoked", code="token_revoked")
    if sid and await redis.get(f"taskflow:revoked_sid:{sid}"):
        raise UnauthorizedError("Session has been revoked", code="session_revoked")

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise UnauthorizedError("User account is unavailable or deactivated", code="account_disabled")

    if sid:
        try:
            session_id = uuid.UUID(str(sid))
        except ValueError:
            raise UnauthorizedError("Invalid session claim", code="invalid_token")
        session_row = (
            await db.execute(
                select(UserSession).where(
                    UserSession.id == session_id,
                    UserSession.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if session_row is None or session_row.revoked_at is not None:
            raise UnauthorizedError("Session has been revoked", code="session_revoked")
        request.state.session_id = session_id

    request.state.access_token = token
    return user


async def require_superadmin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_superadmin:
        raise ForbiddenError("Super Admin privileges are required", code="superadmin_required")
    return current_user
