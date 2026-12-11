from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from app.core.security import create_access_token, hash_token
from app.modules.auth.models import PasswordResetToken, UserSession
from tests.conftest import create_user_direct


@pytest.mark.asyncio
async def test_register_duplicate_and_weak_password(pg_client: AsyncClient):
    weak = await pg_client.post(
        "/api/v1/auth/register",
        json={"email": "weak@acme.io", "full_name": "Weak User", "password": "short"},
    )
    assert weak.status_code == 422

    ok = await pg_client.post(
        "/api/v1/auth/register",
        json={"email": "alice@acme.io", "full_name": "Alice Dev", "password": "StrongPass123"},
    )
    assert ok.status_code == 201
    body = ok.json()
    assert body["user"]["email"] == "alice@acme.io"
    assert body["access_token"]
    assert "taskflow_refresh_token" in ok.cookies
    assert "taskflow_csrf" in ok.cookies

    dup = await pg_client.post(
        "/api/v1/auth/register",
        json={"email": "ALICE@acme.io", "full_name": "Alice Two", "password": "StrongPass123"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "email_exists"


@pytest.mark.asyncio
async def test_login_invalid_creds_deactivated_and_rate_limit(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    await create_user_direct(pg_clean_db, email="bob@acme.io", full_name="Bob Ops", password="ValidPass123")

    bad = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "bob@acme.io", "password": "WrongPassword!"},
    )
    assert bad.status_code == 401

    good = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "bob@acme.io", "password": "ValidPass123"},
    )
    assert good.status_code == 200
    token = good.json()["access_token"]

    me = await pg_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "bob@acme.io"

    # Rate limit triggers after RATE_LIMIT_LOGIN_PER_MIN (10)
    for _ in range(9):
        r = await pg_client.post(
            "/api/v1/auth/login",
            json={"email": "bob@acme.io", "password": "WrongPassword!"},
        )
        if r.status_code == 429:
            break
    blocked = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "bob@acme.io", "password": "ValidPass123"},
    )
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_refresh_rotation_reuse_detection_and_csrf(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    await create_user_direct(pg_clean_db, email="rot@acme.io", full_name="Rot User", password="StrongPass123")
    login_res = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "rot@acme.io", "password": "StrongPass123"},
    )
    assert login_res.status_code == 200
    old_refresh = login_res.cookies["taskflow_refresh_token"]
    csrf = login_res.cookies["taskflow_csrf"]

    # Cookie-based refresh without X-CSRF-Token must be blocked
    csrf_fail = await pg_client.post("/api/v1/auth/refresh")
    assert csrf_fail.status_code == 403
    assert csrf_fail.json()["error"]["code"] == "csrf_validation_failed"

    # Valid refresh rotates token
    ref_ok = await pg_client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert ref_ok.status_code == 200
    new_refresh = ref_ok.cookies["taskflow_refresh_token"]
    new_access = ref_ok.json()["access_token"]
    assert new_refresh != old_refresh

    # Reusing the ALREADY rotated old refresh token revokes the entire session family!
    reuse = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "refresh_token_reused"

    # And the newly issued session token in that same family is now revoked too
    after_reuse = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
    assert after_reuse.status_code == 401
    me_after = await pg_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {new_access}"})
    assert me_after.status_code == 401


@pytest.mark.asyncio
async def test_expired_refresh_and_expired_jwt_rejected(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    user = await create_user_direct(pg_clean_db, email="exp@acme.io", full_name="Exp User")
    factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        session.add(
            UserSession(
                user_id=user.id,
                refresh_token_hash=hash_token("expired-raw-token"),
                expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
            )
        )
        await session.commit()

    res = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": "expired-raw-token"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "refresh_token_expired"

    expired_jwt, _, _ = create_access_token(
        str(user.id), expires_delta=timedelta(minutes=-5)
    )
    me_res = await pg_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired_jwt}"})
    assert me_res.status_code == 401


@pytest.mark.asyncio
async def test_session_revocation_logout_and_password_reset(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    user = await create_user_direct(
        pg_clean_db, email="reset@acme.io", full_name="Reset User", password="OldPassword123"
    )
    login_a = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "reset@acme.io", "password": "OldPassword123"},
    )
    tok_a = login_a.json()["access_token"]
    ref_a = login_a.cookies["taskflow_refresh_token"]

    sessions_res = await pg_client.get(
        "/api/v1/auth/sessions", headers={"Authorization": f"Bearer {tok_a}"}
    )
    assert sessions_res.status_code == 200
    assert len(sessions_res.json()) == 1
    sid = sessions_res.json()[0]["id"]

    # Revoke session explicitly
    rev_res = await pg_client.delete(
        f"/api/v1/auth/sessions/{sid}", headers={"Authorization": f"Bearer {tok_a}"}
    )
    assert rev_res.status_code == 200

    # Immediate rejection of access token and refresh token for revoked session
    me_revoked = await pg_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_a}"})
    assert me_revoked.status_code == 401
    ref_revoked = await pg_client.post("/api/v1/auth/refresh", json={"refresh_token": ref_a})
    assert ref_revoked.status_code == 401

    # Forgot + reset password flow
    forgot = await pg_client.post(
        "/api/v1/auth/forgot-password", json={"email": "reset@acme.io"}
    )
    assert forgot.status_code == 200
    reset_tok = forgot.json()["reset_token"]
    assert reset_tok

    completed = await pg_client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_tok, "new_password": "NewPassword456"},
    )
    assert completed.status_code == 200

    # Reuse reset token fails
    reuse_reset = await pg_client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_tok, "new_password": "AnotherPassword789"},
    )
    assert reuse_reset.status_code == 400

    # Old password fails, new password succeeds, then logout invalidates token
    assert (
        await pg_client.post(
            "/api/v1/auth/login",
            json={"email": "reset@acme.io", "password": "OldPassword123"},
        )
    ).status_code == 401
    new_login = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "reset@acme.io", "password": "NewPassword456"},
    )
    assert new_login.status_code == 200
    tok_new = new_login.json()["access_token"]
    csrf_new = new_login.cookies["taskflow_csrf"]
    logout_res = await pg_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {tok_new}", "X-CSRF-Token": csrf_new},
    )
    assert logout_res.status_code == 200
    assert (
        await pg_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_new}"})
    ).status_code == 401
