from datetime import datetime, timezone
from typing import Optional
import uuid
from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.auth.models import PasswordResetToken, User, UserSession


class AuthRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_user_by_email(self, email: str) -> Optional[User]:
        stmt = select(User).where(User.email == email.strip().lower())
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_user_by_id(self, user_id: uuid.UUID) -> Optional[User]:
        stmt = select(User).where(User.id == user_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def create_user(
        self,
        *,
        email: str,
        full_name: str,
        password_hash: str,
        job_title: Optional[str] = None,
        is_superadmin: bool = False,
    ) -> User:
        user = User(
            email=email.strip().lower(),
            full_name=full_name.strip(),
            password_hash=password_hash,
            job_title=job_title.strip() if job_title else None,
            is_superadmin=is_superadmin,
        )
        self.db.add(user)
        await self.db.flush()
        return user

    async def create_session(
        self,
        *,
        user_id: uuid.UUID,
        refresh_token_hash: str,
        expires_at: datetime,
        family_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> UserSession:
        session_row = UserSession(
            user_id=user_id,
            family_id=family_id or uuid.uuid4(),
            refresh_token_hash=refresh_token_hash,
            expires_at=expires_at,
            ip_address=ip_address,
            user_agent=user_agent[:255] if user_agent else None,
        )
        self.db.add(session_row)
        await self.db.flush()
        return session_row

    async def get_session_by_hash(self, token_hash: str) -> Optional[UserSession]:
        stmt = select(UserSession).where(UserSession.refresh_token_hash == token_hash)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_session_by_id(
        self, session_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[UserSession]:
        stmt = select(UserSession).where(
            UserSession.id == session_id, UserSession.user_id == user_id
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_user_sessions(self, user_id: uuid.UUID) -> list[UserSession]:
        stmt = (
            select(UserSession)
            .where(UserSession.user_id == user_id)
            .order_by(desc(UserSession.created_at))
            .limit(25)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def revoke_session_family(self, family_id: uuid.UUID) -> None:
        now = datetime.now(timezone.utc)
        stmt = (
            update(UserSession)
            .where(UserSession.family_id == family_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self.db.execute(stmt)

    async def revoke_all_user_sessions(
        self, user_id: uuid.UUID, except_family_id: Optional[uuid.UUID] = None
    ) -> None:
        now = datetime.now(timezone.utc)
        stmt = update(UserSession).where(
            UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
        )
        if except_family_id is not None:
            stmt = stmt.where(UserSession.family_id != except_family_id)
        await self.db.execute(stmt.values(revoked_at=now))

    async def create_password_reset_token(
        self, user_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> PasswordResetToken:
        rec = PasswordResetToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
        self.db.add(rec)
        await self.db.flush()
        return rec

    async def get_password_reset_token(self, token_hash: str) -> Optional[PasswordResetToken]:
        stmt = select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
        return (await self.db.execute(stmt)).scalar_one_or_none()
