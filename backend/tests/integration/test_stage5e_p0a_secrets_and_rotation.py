from datetime import datetime, timedelta, timezone
import json
import uuid
from jose import JWTError, jwt as jose_jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import get_settings
from app.core.security import create_access_token, decode_access_token
from app.main import lifespan
from app.modules.auth.jwt_keyring import check_postgres_jwt_sync, sync_jwt_keyring_db
from tests.conftest import TEST_PG_ADMIN_URL, TEST_PG_APP_URL, TEST_PG_SUPERADMIN_URL, create_user_direct


@pytest.mark.asyncio
async def test_jwt_rotation_overlap_retirement_and_pg_sync(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    sa = await create_user_direct(pg_clean_db, email="sa.rot@taskflow.io", full_name="SA", is_superadmin=True)
    alice = await create_user_direct(pg_clean_db, email="alice.rot@acme.io", full_name="Alice")

    sa_login = await pg_client.post(
        "/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"}
    )
    sa_tok_old = sa_login.json()["access_token"]
    alice_login = await pg_client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": "EnterprisePass123"}
    )
    alice_tok_old = alice_login.json()["access_token"]

    assert jose_jwt.get_unverified_header(alice_tok_old)["kid"] == "primary"
    org_res = await pg_client.post(
        "/api/v1/organizations",
        json={"name": "Rotation Org", "slug": "rotation-org", "owner_user_id": str(alice.id)},
        headers={"Authorization": f"Bearer {sa_tok_old}"},
    )
    assert org_res.status_code == 201

    old_secret = get_settings().JWT_SECRET_KEY
    new_secret = "Z9!mQ4#vK7$pT2@xR8^wL5&nB3*cF6%dJ1+hM0=yG"
    overlap_exp = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()

    # Phase 1: Rotate FastAPI settings WITHOUT syncing PostgreSQL -> drift must be detected
    monkeypatch.setenv("JWT_KEY_ID", "key-2026-12")
    monkeypatch.setenv("JWT_SECRET_KEY", new_secret)
    monkeypatch.setenv(
        "JWT_PREVIOUS_KEYS_JSON",
        json.dumps([{"kid": "primary", "secret": old_secret, "expires_at": overlap_exp}]),
    )
    get_settings.cache_clear()

    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    async with app_factory() as s:
        synced, code = await check_postgres_jwt_sync(s, get_settings())
        assert synced is False
        assert code == "active_key_id_mismatch"

    # /health/ready fails closed with 503 when PG keyring is out of sync
    degraded = await pg_client.get("/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"
    assert degraded.json()["checks"]["jwt_sync"].startswith("error:")

    # Phase 2: Explicit admin sync using MIGRATION_DATABASE_URL / admin engine
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        async with admin_engine.begin() as conn:
            summary = await sync_jwt_keyring_db(conn, get_settings())
            assert summary["active_kid"] == "key-2026-12"
            assert summary["verify_kids"] == ["primary"]
    finally:
        await admin_engine.dispose()

    async with app_factory() as s:
        synced, code = await check_postgres_jwt_sync(s, get_settings())
        assert synced is True
        assert code == "ok"

        # Active overlap: old token signed with 'primary' STILL works in FastAPI and PostgreSQL
        assert decode_access_token(alice_tok_old)["sub"] == str(alice.id)
        slugs = (
            await s.execute(
                text("SELECT organization_slug FROM public.tf_list_my_memberships(:tok)"),
                {"tok": alice_tok_old},
            )
        ).scalars().all()
        assert slugs == ["rotation-org"]

    # New login signs exclusively with new active kid='key-2026-12'
    alice_login_new = await pg_client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": "EnterprisePass123"}
    )
    alice_tok_new = alice_login_new.json()["access_token"]
    assert jose_jwt.get_unverified_header(alice_tok_new)["kid"] == "key-2026-12"

    async with app_factory() as s:
        slugs_new = (
            await s.execute(
                text("SELECT organization_slug FROM public.tf_list_my_memberships(:tok)"),
                {"tok": alice_tok_new},
            )
        ).scalars().all()
        assert slugs_new == ["rotation-org"]

        # Unknown kid, missing kid, and alg=none are rejected in BOTH FastAPI and PostgreSQL
        unknown_kid_tok = jose_jwt.encode(
            {
                "sub": str(alice.id),
                "sid": decode_access_token(alice_tok_new)["sid"],
                "jti": str(uuid.uuid4()),
                "type": "access",
                "iss": get_settings().JWT_ISSUER,
                "aud": get_settings().JWT_AUDIENCE,
                "iat": int(datetime.now(timezone.utc).timestamp()),
                "exp": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
            },
            new_secret,
            algorithm="HS256",
            headers={"kid": "unknown-kid"},
        )
        no_kid_tok = jose_jwt.encode(
            {
                "sub": str(alice.id),
                "sid": decode_access_token(alice_tok_new)["sid"],
                "jti": str(uuid.uuid4()),
                "type": "access",
                "iss": get_settings().JWT_ISSUER,
                "aud": get_settings().JWT_AUDIENCE,
                "iat": int(datetime.now(timezone.utc).timestamp()),
                "exp": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
            },
            new_secret,
            algorithm="HS256",
        )
        alg_none_tok = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0.eyJzdWIiOiJ4In0."

        for bad_tok in (unknown_kid_tok, no_kid_tok, alg_none_tok, alice_tok_new[:-4] + "ZZZZ"):
            with pytest.raises(JWTError):
                decode_access_token(bad_tok)
            with pytest.raises(DBAPIError):
                await s.execute(text("SELECT * FROM public.tf_list_my_memberships(:tok)"), {"tok": bad_tok})
            await s.rollback()

    # Superadmin JWT under rotated active key AND old overlap key work via taskflow_superadmin
    sa_tok_new = (
        await pg_client.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"})
    ).json()["access_token"]
    sa_engine = create_async_engine(TEST_PG_SUPERADMIN_URL)
    try:
        async with sa_engine.begin() as conn:
            for stok in (sa_tok_old, sa_tok_new):
                orgs = (
                    await conn.execute(
                        text("SELECT slug FROM public.tf_sa_list_all_organizations(:tok)"),
                        {"tok": stok},
                    )
                ).scalars().all()
                assert "rotation-org" in orgs
    finally:
        await sa_engine.dispose()

    # Phase 3: Retire old key via expired timestamp -> rejected everywhere
    expired_overlap = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    monkeypatch.setenv(
        "JWT_PREVIOUS_KEYS_JSON",
        json.dumps([{"kid": "primary", "secret": old_secret, "expires_at": expired_overlap}]),
    )
    get_settings.cache_clear()

    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        async with admin_engine.begin() as conn:
            await sync_jwt_keyring_db(conn, get_settings())
    finally:
        await admin_engine.dispose()

    with pytest.raises(JWTError):
        decode_access_token(alice_tok_old)

    async with app_factory() as s:
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_list_my_memberships(:tok)"), {"tok": alice_tok_old})
        await s.rollback()
        # Active new key remains valid
        slugs_still = (
            await s.execute(
                text("SELECT organization_slug FROM public.tf_list_my_memberships(:tok)"),
                {"tok": alice_tok_new},
            )
        ).scalars().all()
        assert slugs_still == ["rotation-org"]


@pytest.mark.asyncio
async def test_production_lifespan_fails_closed_on_postgres_jwt_drift(
    pg_clean_db: AsyncEngine, monkeypatch
):
    import app.main as main_mod

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("APP_BASE_URL", "https://taskflow.internal.company.com")
    monkeypatch.setenv("CORS_ORIGINS", "https://taskflow.internal.company.com")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://taskflow_app:ProdAppPass_948271!@postgres:5432/taskflow_test",
    )
    monkeypatch.setenv(
        "SUPERADMIN_DATABASE_URL",
        "postgresql+asyncpg://taskflow_superadmin:ProdSaPass_736251!@postgres:5432/taskflow_test",
    )
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL",
        "postgresql+asyncpg://taskflow_migrator:ProdMigPass_519283!@postgres:5432/taskflow_test",
    )
    monkeypatch.setenv("STORAGE_ACCESS_KEY", "PROD_S3_ACCESS_948271")
    monkeypatch.setenv("STORAGE_SECRET_KEY", "PROD_S3_SECRET_837462910293")
    monkeypatch.setenv("REDIS_URL", "redis://:ProdRedisPass_8472!@redis:6379/0")
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://:ProdRedisPass_8472!@redis:6379/1")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://:ProdRedisPass_8472!@redis:6379/2")
    monkeypatch.setenv("JWT_KEY_ID", "unsynced-prod-kid")
    monkeypatch.setenv("JWT_SECRET_KEY", "P9!vK3#mQ8$zL2@wR7^tN5&yB4*cX6%dF1+hJ0=nM")
    get_settings.cache_clear()

    session_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(main_mod, "AsyncSessionLocal", session_factory)

    with pytest.raises(RuntimeError, match="Startup blocked: PostgreSQL JWT keyring out of sync"):
        async with lifespan(main_mod.create_app()):
            pass


@pytest.mark.asyncio
async def test_database_role_acls_lock_internal_security_from_runtime_roles(pg_clean_db: AsyncEngine):
    app_engine = create_async_engine(TEST_PG_APP_URL)
    sa_engine = create_async_engine(TEST_PG_SUPERADMIN_URL)
    try:
        async with app_engine.connect() as conn:
            for stmt in (
                "SELECT * FROM internal_security.auth_secrets",
                "SELECT * FROM internal_security.auth_jwt_policy",
                "UPDATE internal_security.auth_secrets SET hmac_secret = 'x'",
                "INSERT INTO internal_security.auth_secrets (key_id, hmac_secret) VALUES ('rogue', 'x')",
                "SELECT * FROM internal_security.verify_access_token_jwt('a.b.c')",
            ):
                with pytest.raises(DBAPIError):
                    await conn.execute(text(stmt))
                await conn.rollback()

            fn_acl = (
                await conn.execute(
                    text(
                        "SELECT r.rolname, p.prosecdef, "
                        "pg_catalog.has_function_privilege('public', p.oid, 'EXECUTE'), "
                        "pg_catalog.has_function_privilege('taskflow_app', p.oid, 'EXECUTE'), "
                        "pg_catalog.has_function_privilege('taskflow_superadmin', p.oid, 'EXECUTE') "
                        "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "JOIN pg_roles r ON r.oid = p.proowner "
                        "WHERE n.nspname = 'public' AND p.proname = 'tf_check_jwt_keyring_status'"
                    )
                )
            ).one()
            assert tuple(fn_acl) == ("taskflow_rls_fn", True, False, True, False)

        async with sa_engine.connect() as conn:
            for stmt in (
                "SELECT * FROM internal_security.auth_secrets",
                "SELECT * FROM internal_security.auth_jwt_policy",
                "UPDATE internal_security.auth_secrets SET hmac_secret = 'x'",
                "SELECT * FROM public.tf_check_jwt_keyring_status('a','b','c','d',ARRAY[]::text[],ARRAY[]::text[])",
            ):
                with pytest.raises(DBAPIError):
                    await conn.execute(text(stmt))
                await conn.rollback()
    finally:
        await app_engine.dispose()
        await sa_engine.dispose()
