import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import sys
from typing import Any, Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import PreviousJWTKey, Settings, get_settings


def compute_keyring_digest(kid: str, secret: str) -> str:
    """Compute a non-reversible domain-separated SHA-256 digest for safe DB sync checks."""
    payload = f"taskflow-keyring-v1|{kid}|{secret}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _unexpired_previous_keys(settings: Settings) -> list[PreviousJWTKey]:
    now = datetime.now(timezone.utc)
    return [
        k
        for k in settings.parsed_previous_jwt_keys()
        if k.expires_at is None or k.expires_at > now
    ]


async def check_postgres_jwt_sync(
    db: AsyncSession,
    settings: Optional[Settings] = None,
) -> tuple[bool, str]:
    """Verify via least-privilege SECURITY DEFINER RPC that DB keys/policy match FastAPI Settings."""
    dialect_name = db.bind.dialect.name if db.bind else ""
    if dialect_name != "postgresql":
        return True, "skipped_non_postgres"

    cfg = settings or get_settings()
    active_kid = cfg.JWT_KEY_ID
    active_digest = compute_keyring_digest(active_kid, cfg.JWT_SECRET_KEY)
    prev_keys = _unexpired_previous_keys(cfg)
    verify_kids = [k.kid for k in prev_keys]
    verify_digests = [compute_keyring_digest(k.kid, k.secret) for k in prev_keys]

    row = (
        await db.execute(
            text(
                "SELECT is_synchronized, status_code "
                "FROM public.tf_check_jwt_keyring_status("
                ":active_kid, :active_digest, :issuer, :audience, "
                "CAST(:verify_kids AS text[]), CAST(:verify_digests AS text[]))"
            ),
            {
                "active_kid": active_kid,
                "active_digest": active_digest,
                "issuer": cfg.JWT_ISSUER,
                "audience": cfg.JWT_AUDIENCE,
                "verify_kids": verify_kids,
                "verify_digests": verify_digests,
            },
        )
    ).first()
    if row is None:
        return False, "missing_sync_status"
    return bool(row[0]), str(row[1])


async def sync_jwt_keyring_db(
    conn: AsyncConnection | AsyncSession,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Synchronize active signing key, overlap verification keys, and iss/aud policy into PostgreSQL.

    Must execute over an administrative/migration connection (`MIGRATION_DATABASE_URL`) so runtime
    roles (`taskflow_app`, `taskflow_superadmin`) never acquire write access to `internal_security`.
    """
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    all_previous = cfg.parsed_previous_jwt_keys()
    active_verify = [k for k in all_previous if k.expires_at is None or k.expires_at > now]
    keep_kids = [cfg.JWT_KEY_ID] + [k.kid for k in all_previous]

    await conn.execute(text("SET LOCAL ROLE taskflow_rls_fn"))

    # Retire any keys not present in active + configured previous keyring and demote old signing key first
    # so the partial unique index uq_internal_auth_secrets_one_signing never conflicts during rotation.
    await conn.execute(
        text(
            "UPDATE internal_security.auth_secrets "
            "SET key_role = CASE "
            "    WHEN key_id = ANY(:keep_kids) AND key_id <> :active_kid AND is_active THEN 'verify' "
            "    WHEN key_id = :active_kid THEN key_role "
            "    ELSE 'retired' "
            "END, "
            "is_active = CASE WHEN key_id = ANY(:keep_kids) THEN is_active ELSE false END, "
            "updated_at = timezone('utc', now()) "
            "WHERE key_id <> :active_kid"
        ),
        {"active_kid": cfg.JWT_KEY_ID, "keep_kids": keep_kids},
    )

    await conn.execute(
        text(
            "INSERT INTO internal_security.auth_secrets (key_id, hmac_secret, key_role, is_active, expires_at) "
            "VALUES (:kid, :secret, 'signing', true, NULL) "
            "ON CONFLICT (key_id) DO UPDATE SET "
            "hmac_secret = EXCLUDED.hmac_secret, "
            "key_role = 'signing', "
            "is_active = true, "
            "expires_at = NULL, "
            "updated_at = timezone('utc', now())"
        ),
        {"kid": cfg.JWT_KEY_ID, "secret": cfg.JWT_SECRET_KEY},
    )

    for prev in all_previous:
        is_still_active = prev.expires_at is None or prev.expires_at > now
        await conn.execute(
            text(
                "INSERT INTO internal_security.auth_secrets (key_id, hmac_secret, key_role, is_active, expires_at) "
                "VALUES (:kid, :secret, :role, :active, :expires_at) "
                "ON CONFLICT (key_id) DO UPDATE SET "
                "hmac_secret = EXCLUDED.hmac_secret, "
                "key_role = EXCLUDED.key_role, "
                "is_active = EXCLUDED.is_active, "
                "expires_at = EXCLUDED.expires_at, "
                "updated_at = timezone('utc', now())"
            ),
            {
                "kid": prev.kid,
                "secret": prev.secret,
                "role": "verify" if is_still_active else "retired",
                "active": is_still_active,
                "expires_at": prev.expires_at,
            },
        )

    await conn.execute(
        text(
            "INSERT INTO internal_security.auth_jwt_policy (policy_id, issuer, audience) "
            "VALUES (true, :issuer, :audience) "
            "ON CONFLICT (policy_id) DO UPDATE SET "
            "issuer = EXCLUDED.issuer, "
            "audience = EXCLUDED.audience, "
            "updated_at = timezone('utc', now())"
        ),
        {"issuer": cfg.JWT_ISSUER, "audience": cfg.JWT_AUDIENCE},
    )

    return {
        "active_kid": cfg.JWT_KEY_ID,
        "verify_kids": [k.kid for k in active_verify],
        "issuer": cfg.JWT_ISSUER,
        "audience": cfg.JWT_AUDIENCE,
    }


async def _cli_sync() -> int:
    cfg = get_settings()
    if not cfg.MIGRATION_DATABASE_URL or not cfg.MIGRATION_DATABASE_URL.strip().lower().startswith("postgresql"):
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "MIGRATION_DATABASE_URL must be set to a PostgreSQL admin URL to sync JWT keyring",
                }
            ),
            file=sys.stderr,
        )
        return 1

    admin_engine = create_async_engine(cfg.MIGRATION_DATABASE_URL, poolclass=NullPool)
    try:
        async with admin_engine.begin() as conn:
            summary = await sync_jwt_keyring_db(conn, cfg)
    finally:
        await admin_engine.dispose()

    app_engine = create_async_engine(cfg.DATABASE_URL, poolclass=NullPool)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with app_factory() as session:
            is_sync, status_code = await check_postgres_jwt_sync(session, cfg)
    finally:
        await app_engine.dispose()

    print(json.dumps({"ok": is_sync, "status_code": status_code, **summary}))
    return 0 if is_sync else 1


async def _cli_check() -> int:
    cfg = get_settings()
    app_engine = create_async_engine(cfg.DATABASE_URL, poolclass=NullPool)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with app_factory() as session:
            is_sync, status_code = await check_postgres_jwt_sync(session, cfg)
    finally:
        await app_engine.dispose()

    print(
        json.dumps(
            {
                "synchronized": is_sync,
                "status_code": status_code,
                "active_kid": cfg.JWT_KEY_ID,
                "verify_kids": [k.kid for k in _unexpired_previous_keys(cfg)],
            }
        )
    )
    return 0 if is_sync else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="TaskFlow JWT Keyring Provisioning & Sync CLI")
    parser.add_argument("command", choices=["sync", "check"])
    args = parser.parse_args()
    if args.command == "sync":
        return asyncio.run(_cli_sync())
    return asyncio.run(_cli_check())


if __name__ == "__main__":
    raise SystemExit(main())
