import asyncio
import os
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import get_settings
from app.modules.auth.bootstrap import bootstrap_primary_superadmin


async def seed_initial_superadmin() -> tuple[str, str, bool]:
    """Idempotently bootstrap the configured primary SUPER_ADMIN user.

    Never embeds or assigns a default password in production, and never silently
    assigns a default password for first-time primary Super Admin creation unless
    explicitly supplied via `TASKFLOW_BOOTSTRAP_SUPERADMIN_PASSWORD` (or
    `TASKFLOW_SEED_PASSWORD` in non-production dev).
    """
    settings = get_settings()
    if settings.APP_ENV == "production" and not os.environ.get("TASKFLOW_ALLOW_PROD_SEED"):
        raise RuntimeError(
            "Refusing to run seed in production without TASKFLOW_ALLOW_PROD_SEED=1"
        )

    email = (
        os.environ.get("TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL")
        or settings.TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL
        or os.environ.get("TASKFLOW_SEED_EMAIL")
        or ""
    ).strip().lower()
    if not email:
        raise RuntimeError(
            "TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL must be configured before running bootstrap seed"
        )

    password = os.environ.get("TASKFLOW_BOOTSTRAP_SUPERADMIN_PASSWORD") or os.environ.get(
        "TASKFLOW_SEED_PASSWORD"
    )
    full_name = os.environ.get("TASKFLOW_SEED_NAME", "Primary Super Admin").strip()

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as db:
            user, created = await bootstrap_primary_superadmin(
                db,
                email=email,
                password=password,
                full_name=full_name,
                verified_email_ownership=True,
            )
            return user.email, user.full_name, created
    finally:
        await engine.dispose()


def main() -> None:
    email, full_name, created = asyncio.run(seed_initial_superadmin())
    status_label = "created" if created else "already present (verified superadmin)"
    print(f"SUPER_ADMIN {status_label}: {email} ({full_name})")


if __name__ == "__main__":
    main()
