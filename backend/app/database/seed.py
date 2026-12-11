import asyncio
import os
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import get_settings
from app.core.security import hash_password
from app.modules.auth.models import User


async def seed_initial_superadmin() -> tuple[str, str, bool]:
    """Idempotently create an initial SUPER_ADMIN user in the configured PostgreSQL database.

    Returns (email, full_name, created_new).
    """
    settings = get_settings()
    if settings.APP_ENV == "production" and not os.environ.get("TASKFLOW_ALLOW_PROD_SEED"):
        raise RuntimeError("Refusing to run default dev seed in production without TASKFLOW_ALLOW_PROD_SEED=1")

    email = os.environ.get("TASKFLOW_SEED_EMAIL", "admin@taskflow.io").strip().lower()
    password = os.environ.get("TASKFLOW_SEED_PASSWORD", "TaskFlowAdmin123")
    full_name = os.environ.get("TASKFLOW_SEED_NAME", "TaskFlow Super Admin").strip()

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as db:
            existing = (
                await db.execute(select(User).where(User.email == email))
            ).scalar_one_or_none()
            if existing is not None:
                changed = False
                if not existing.is_superadmin:
                    existing.is_superadmin = True
                    changed = True
                if not existing.is_active:
                    existing.is_active = True
                    changed = True
                if changed:
                    await db.commit()
                return email, existing.full_name, False

            user = User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(password),
                job_title="Platform Super Administrator",
                is_active=True,
                is_superadmin=True,
                auth_provider="local",
            )
            db.add(user)
            await db.commit()
            return email, full_name, True
    finally:
        await engine.dispose()


def main() -> None:
    email, full_name, created = asyncio.run(seed_initial_superadmin())
    status_label = "created" if created else "already present (verified superadmin)"
    print(f"SUPER_ADMIN {status_label}: {email} ({full_name})")


if __name__ == "__main__":
    main()
