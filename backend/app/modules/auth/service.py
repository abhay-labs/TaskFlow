from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.exceptions import AppError, ConflictError, NotFoundError, UnauthorizedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.database.redis import get_redis
from app.modules.auth.models import User, UserSession
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import LoginRequest, RegisterRequest
from app.modules.notifications.audit import record_audit_event


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = AuthRepository(db)
        self.settings = get_settings()

    async def register(
        self, payload: RegisterRequest, request: Optional[Request] = None
    ) -> tuple[User, str, str]:
        existing = await self.repo.get_user_by_email(payload.email)
        if existing is not None:
            raise ConflictError("An account with this email already exists", code="email_exists")

        user = await self.repo.create_user(
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            job_title=payload.job_title,
        )
        access_token, refresh_token, session_row = await self._issue_session_tokens(user, request)
        await record_audit_event(
            self.db,
            action="USER_REGISTERED",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            request=request,
            metadata={"session_id": str(session_row.id)},
            access_token=access_token,
        )
        await self.db.commit()
        await self.db.refresh(user)
        return user, access_token, refresh_token

    async def login(
        self, payload: LoginRequest, request: Optional[Request] = None
    ) -> tuple[User, str, str]:
        user = await self.repo.get_user_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            await record_audit_event(
                self.db,
                action="LOGIN_FAILED",
                resource_type="auth",
                actor_id=user.id if user else None,
                outcome="FAILURE",
                request=request,
                metadata={"reason": "invalid_credentials"},
            )
            await self.db.commit()
            raise UnauthorizedError("Invalid email or password", code="invalid_credentials")

        if not user.is_active:
            await record_audit_event(
                self.db,
                action="LOGIN_BLOCKED",
                resource_type="user",
                resource_id=str(user.id),
                actor_id=user.id,
                outcome="DENIED",
                request=request,
                metadata={"reason": "account_deactivated"},
            )
            await self.db.commit()
            raise UnauthorizedError("Account is deactivated", code="account_disabled")

        access_token, refresh_token, session_row = await self._issue_session_tokens(user, request)
        await record_audit_event(
            self.db,
            action="LOGIN_SUCCESS",
            resource_type="user_session",
            resource_id=str(session_row.id),
            actor_id=user.id,
            request=request,
            access_token=access_token,
        )
        await self.db.commit()
        return user, access_token, refresh_token

    async def refresh(
        self, raw_refresh_token: Optional[str], request: Optional[Request] = None
    ) -> tuple[User, str, str]:
        if not raw_refresh_token:
            raise UnauthorizedError("Refresh token missing", code="missing_refresh_token")

        rec = await self.repo.get_session_by_hash(hash_token(raw_refresh_token))
        if rec is None:
            raise UnauthorizedError("Invalid refresh token", code="invalid_refresh_token")

        now = datetime.now(timezone.utc)
        expires_at = (
            rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
        )

        # Reuse detection: revokes entire session family immediately
        if rec.revoked_at is not None:
            await self.repo.revoke_session_family(rec.family_id)
            await record_audit_event(
                self.db,
                action="REFRESH_TOKEN_REUSE_DETECTED",
                resource_type="user_session",
                resource_id=str(rec.id),
                actor_id=rec.user_id,
                outcome="DENIED",
                request=request,
            )
            await self.db.commit()
            raise UnauthorizedError(
                "Refresh token reuse detected; session family revoked",
                code="refresh_token_reused",
            )

        if expires_at <= now:
            raise UnauthorizedError("Refresh token expired", code="refresh_token_expired")

        user = await self.repo.get_user_by_id(rec.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Account is inactive", code="account_disabled")

        new_raw_refresh = generate_opaque_token()
        new_expires = now + timedelta(days=self.settings.REFRESH_TOKEN_EXPIRE_DAYS)
        new_session = await self.repo.create_session(
            user_id=user.id,
            refresh_token_hash=hash_token(new_raw_refresh),
            expires_at=new_expires,
            family_id=rec.family_id,
            ip_address=request.client.host if (request and request.client) else rec.ip_address,
            user_agent=request.headers.get("user-agent") if request else rec.user_agent,
        )
        rec.revoked_at = now
        rec.replaced_by_id = new_session.id

        access_token, _, _ = create_access_token(
            str(user.id),
            {"sid": str(new_session.id), "is_superadmin": user.is_superadmin},
        )
        await self.db.commit()
        return user, access_token, new_raw_refresh

    async def logout(
        self,
        raw_refresh_token: Optional[str],
        raw_access_token: Optional[str],
        request: Optional[Request] = None,
    ) -> None:
        actor_id: Optional[uuid.UUID] = None
        if raw_refresh_token:
            rec = await self.repo.get_session_by_hash(hash_token(raw_refresh_token))
            if rec is not None:
                actor_id = rec.user_id
                await self.repo.revoke_session_family(rec.family_id)

        if raw_access_token:
            try:
                payload = decode_access_token(raw_access_token)
                actor_id = actor_id or uuid.UUID(payload["sub"])
                jti = payload.get("jti")
                exp = payload.get("exp")
                if jti and exp:
                    ttl = max(1, int(exp - datetime.now(timezone.utc).timestamp()))
                    redis = await get_redis()
                    await redis.setex(f"taskflow:revoked_jti:{jti}", ttl, "1")
            except Exception:
                pass

        if actor_id is not None:
            await record_audit_event(
                self.db,
                action="LOGOUT",
                resource_type="auth",
                actor_id=actor_id,
                request=request,
            )
        await self.db.commit()

    async def change_password(
        self,
        user: User,
        current_password: str,
        new_password: str,
        request: Optional[Request] = None,
    ) -> None:
        if not verify_password(current_password, user.password_hash):
            await record_audit_event(
                self.db,
                action="PASSWORD_CHANGE_FAILED",
                resource_type="user",
                resource_id=str(user.id),
                actor_id=user.id,
                outcome="FAILURE",
                request=request,
            )
            await self.db.commit()
            raise UnauthorizedError("Current password is incorrect", code="invalid_password")

        user.password_hash = hash_password(new_password)
        await record_audit_event(
            self.db,
            action="PASSWORD_CHANGED",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            request=request,
        )
        await self.repo.revoke_all_user_sessions(user.id)
        await self.db.commit()

    async def request_password_reset(
        self, email: str, request: Optional[Request] = None
    ) -> Optional[str]:
        user = await self.repo.get_user_by_email(email)
        if user is None or not user.is_active:
            return None

        raw_token = generate_opaque_token()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)
        await self.repo.create_password_reset_token(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
        )
        await record_audit_event(
            self.db,
            action="PASSWORD_RESET_REQUESTED",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            request=request,
        )
        await self.db.commit()
        if self.settings.APP_ENV in ("development", "test"):
            return raw_token
        return None

    async def reset_password(
        self, raw_token: str, new_password: str, request: Optional[Request] = None
    ) -> None:
        rec = await self.repo.get_password_reset_token(hash_token(raw_token))
        if rec is None or rec.used_at is not None:
            raise AppError("Invalid or already used password reset token", code="invalid_reset_token")

        now = datetime.now(timezone.utc)
        expires_at = (
            rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
        )
        if expires_at <= now:
            raise AppError("Password reset token has expired", code="expired_reset_token")

        user = await self.repo.get_user_by_id(rec.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("User account is not active")

        user.password_hash = hash_password(new_password)
        rec.used_at = now
        await self.repo.revoke_all_user_sessions(user.id)
        await record_audit_event(
            self.db,
            action="PASSWORD_RESET_COMPLETED",
            resource_type="user",
            resource_id=str(user.id),
            actor_id=user.id,
            request=request,
        )
        await self.db.commit()

    async def list_sessions(self, user_id: uuid.UUID) -> list[UserSession]:
        return await self.repo.list_user_sessions(user_id)

    async def revoke_session(
        self, user: User, session_id: uuid.UUID, request: Optional[Request] = None
    ) -> None:
        session_row = await self.repo.get_session_by_id(session_id, user.id)
        if session_row is None:
            raise NotFoundError("Session not found", code="session_not_found")
        await record_audit_event(
            self.db,
            action="SESSION_REVOKED",
            resource_type="user_session",
            resource_id=str(session_id),
            actor_id=user.id,
            request=request,
        )
        await self.repo.revoke_session_family(session_row.family_id)
        redis = await get_redis()
        await redis.setex(
            f"taskflow:revoked_sid:{session_row.id}",
            self.settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "1",
        )
        await self.db.commit()

    async def _issue_session_tokens(
        self, user: User, request: Optional[Request]
    ) -> tuple[str, str, UserSession]:
        raw_refresh = generate_opaque_token()
        expires_at = datetime.now(timezone.utc) + timedelta(
            days=self.settings.REFRESH_TOKEN_EXPIRE_DAYS
        )
        session_row = await self.repo.create_session(
            user_id=user.id,
            refresh_token_hash=hash_token(raw_refresh),
            expires_at=expires_at,
            ip_address=request.client.host if (request and request.client) else None,
            user_agent=request.headers.get("user-agent") if request else None,
        )
        access_token, _, _ = create_access_token(
            str(user.id),
            {"sid": str(session_row.id), "is_superadmin": user.is_superadmin},
        )
        return access_token, raw_refresh, session_row
