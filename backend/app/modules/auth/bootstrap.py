import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import getpass
import json
import logging
import os
from typing import Optional
import uuid
from jose import JWTError, jwt
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError
from app.core.security import create_access_token, hash_password
from app.database.session import superadmin_session_scope
from app.modules.auth.models import User

logger = logging.getLogger("taskflow.bootstrap")

BOOTSTRAP_TOKEN_PURPOSE = "superadmin_email_bootstrap"


def issue_bootstrap_verification_token(email: str, *, ttl_minutes: int = 15) -> str:
    """Issue a short-lived signed token proving verified email ownership for primary Super Admin bootstrap."""
    settings = get_settings()
    configured = settings.TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL
    normalized = email.strip().lower()
    if not configured or normalized != configured:
        raise ForbiddenError(
            "Verification tokens may only be issued for the configured bootstrap Super Admin email",
            code="bootstrap_email_mismatch",
        )
    now = datetime.now(timezone.utc)
    payload = {
        "sub": normalized,
        "purpose": BOOTSTRAP_TOKEN_PURPOSE,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def verify_bootstrap_verification_token(token: str, expected_email: str) -> str:
    """Validate signed bootstrap verification token and bind strictly to expected_email."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
        )
    except JWTError as exc:
        raise ForbiddenError(
            "Invalid or expired Super Admin bootstrap verification token",
            code="bootstrap_token_invalid",
        ) from exc

    if payload.get("purpose") != BOOTSTRAP_TOKEN_PURPOSE:
        raise ForbiddenError("Invalid bootstrap token purpose", code="bootstrap_token_invalid")

    sub = str(payload.get("sub", "")).strip().lower()
    if not sub or sub != expected_email.strip().lower():
        raise ForbiddenError(
            "Bootstrap verification token does not match configured email",
            code="bootstrap_email_mismatch",
        )
    return sub


async def bootstrap_primary_superadmin(
    db: AsyncSession,
    *,
    email: str,
    password: Optional[str] = None,
    full_name: str = "Primary Super Admin",
    verified_email_ownership: bool = False,
    verification_token: Optional[str] = None,
) -> tuple[User, bool]:
    """Securely activate or create the designated primary Super Admin identity.

    Rules enforced:
    - Never grants SUPER_ADMIN if TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL is unset or mismatches `email`.
    - Requires verified email ownership (explicit trusted `verified_email_ownership=True` or valid
      `verification_token`) when `BOOTSTRAP_SUPERADMIN_REQUIRE_VERIFIED_EMAIL` is enabled.
    - Never supplies a default/hardcoded password when creating the primary account for the first time.
    """
    settings = get_settings()
    configured = settings.TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL
    normalized = email.strip().lower()
    if not configured:
        raise ForbiddenError(
            "TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL is not configured",
            code="bootstrap_not_configured",
        )
    if normalized != configured:
        raise ForbiddenError(
            "Account email is not designated as primary bootstrap Super Admin",
            code="bootstrap_email_mismatch",
        )

    if settings.BOOTSTRAP_SUPERADMIN_REQUIRE_VERIFIED_EMAIL:
        if verification_token:
            verify_bootstrap_verification_token(verification_token, configured)
        elif not verified_email_ownership:
            raise ForbiddenError(
                "Verified email ownership is required before activating primary Super Admin privileges",
                code="bootstrap_email_unverified",
            )

    existing = (await db.execute(select(User).where(User.email == normalized))).scalar_one_or_none()
    created_new = False
    if existing is not None:
        existing.is_superadmin = True
        existing.is_active = True
        if full_name and not existing.full_name:
            existing.full_name = full_name.strip()
        user = existing
    else:
        if not password or len(password) < 12:
            raise AppError(
                "An explicit password of at least 12 characters is required for first-time Super Admin creation",
                code="bootstrap_password_required",
            )
        user = User(
            email=normalized,
            full_name=full_name.strip() or "Primary Super Admin",
            password_hash=hash_password(password),
            job_title="Primary Platform Super Administrator",
            is_active=True,
            is_superadmin=True,
            auth_provider="local",
        )
        db.add(user)
        created_new = True

    await db.commit()
    await db.refresh(user)

    # Record privileged activation through hardened PostgreSQL path when running against PostgreSQL
    dialect_name = db.bind.dialect.name if db.bind else ""
    if dialect_name == "postgresql":
        try:
            sa_token, _, _ = create_access_token(
                str(user.id), {"is_superadmin": True, "scope": "bootstrap"}
            )
            async with superadmin_session_scope() as sa_db:
                await sa_db.execute(
                    text(
                        "SELECT public.tf_sa_insert_global_audit_event("
                        ":token, 'USER_ACTIVATED', 'user', :rid, 'SUCCESS', NULL, 'bootstrap-cli', "
                        "CAST(:meta AS jsonb))"
                    ),
                    {
                        "token": sa_token,
                        "rid": str(user.id),
                        "meta": json.dumps(
                            {
                                "bootstrap": "primary_superadmin",
                                "created_new": created_new,
                            }
                        ),
                    },
                )
        except Exception as exc:
            logger.warning("Bootstrap audit logging skipped: %s", type(exc).__name__)

    return user, created_new


async def _run_cli(args: argparse.Namespace) -> None:
    settings = get_settings()
    target_email = (args.email or settings.TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL or "").strip().lower()
    if not target_email:
        raise RuntimeError("No target email supplied and TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL is unset")

    if args.issue_token:
        tok = issue_bootstrap_verification_token(target_email)
        print(f"Verification token (valid 15m): {tok}")
        return

    password = os.environ.get("TASKFLOW_BOOTSTRAP_SUPERADMIN_PASSWORD")
    if args.prompt_password and not password:
        p1 = getpass.getpass("Enter password for primary Super Admin (min 12 chars): ")
        p2 = getpass.getpass("Confirm password: ")
        if p1 != p2:
            raise RuntimeError("Passwords do not match")
        password = p1

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as db:
            user, created = await bootstrap_primary_superadmin(
                db,
                email=target_email,
                password=password,
                full_name=args.name,
                verified_email_ownership=bool(args.verify_existing),
                verification_token=args.verification_token,
            )
            action = "CREATED" if created else "ACTIVATED"
            print(f"PRIMARY SUPER_ADMIN {action}: user_id={user.id} is_superadmin={user.is_superadmin}")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="TaskFlow Primary Super Admin Secure Bootstrap")
    parser.add_argument("--email", help="Target email (must match TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL)")
    parser.add_argument("--name", default="Primary Super Admin", help="Display name if creating new account")
    parser.add_argument("--issue-token", action="store_true", help="Issue signed verification token for existing user")
    parser.add_argument("--verification-token", help="Signed email verification token")
    parser.add_argument(
        "--verify-existing",
        action="store_true",
        help="Explicitly attest verified email ownership from administrative CLI",
    )
    parser.add_argument(
        "--prompt-password",
        action="store_true",
        help="Prompt securely for initial password when creating account for the first time",
    )
    args = parser.parse_args()
    asyncio.run(_run_cli(args))


if __name__ == "__main__":
    main()
