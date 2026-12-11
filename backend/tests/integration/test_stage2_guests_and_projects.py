from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from app.modules.projects.models import ProjectInvitation
from tests.conftest import create_user_direct


async def _login_token(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_guest_invitation_isolation_internal_comments_attachments_and_expiry(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa3@taskflow.io", full_name="SA3", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="owner3@acme.io", full_name="Owner3")
    member = await create_user_direct(pg_clean_db, email="dev3@acme.io", full_name="Dev3")

    sa_tok = await _login_token(pg_client, sa.email)
    owner_tok = await _login_token(pg_client, owner.email)
    member_tok = await _login_token(pg_client, member.email)

    org_id = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Client Portal Org", "slug": "client-portal", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    await pg_client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"user_id": str(member.id), "role": "MEMBER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    # MEMBER cannot create projects (ADR-008)
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "MEM1", "name": "Denied Project"},
            headers={"Authorization": f"Bearer {member_tok}"},
        )
    ).status_code == 403

    # ORG_OWNER creates Project A (shared with guest) and Project B (unrelated)
    proj_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "ALPHA", "name": "Client Alpha Portal"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    proj_b = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "SECRET", "name": "Internal Roadmap"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]

    # Invite new external guest to Project A
    inv_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_a}/invitations",
        json={"email": "client.guest@external.com", "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert inv_res.status_code == 201
    guest_tok_raw = inv_res.json()["invitation_token"]

    preview = await pg_client.get(f"/api/v1/invitations/projects/{guest_tok_raw}/preview")
    assert preview.status_code == 200
    assert preview.json()["account_exists"] is False
    assert preview.json()["project_key"] == "ALPHA"

    # Guest registers & accepts invitation in one atomic flow
    accept_reg = await pg_client.post(
        f"/api/v1/invitations/projects/{guest_tok_raw}/accept-register",
        json={"full_name": "External Client", "password": "ClientPass123"},
    )
    assert accept_reg.status_code == 200
    guest_jwt = accept_reg.json()["access_token"]

    # Reusing the invitation token MUST fail
    reuse = await pg_client.post(
        f"/api/v1/invitations/projects/{guest_tok_raw}/accept",
        headers={"Authorization": f"Bearer {guest_jwt}"},
    )
    assert reuse.status_code == 400
    assert reuse.json()["error"]["code"] == "invitation_already_used"

    # Guest CAN access assigned Project A and its attachment check
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_a}",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 200
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_a}/attachments/access",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 200

    # Guest listing projects sees ONLY Project A
    listed = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {guest_jwt}"},
    )
    assert listed.status_code == 200
    assert [p["id"] for p in listed.json()] == [proj_a]

    # Guest CANNOT see internal-only comments on Project A
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_a}/internal-comments-access",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403

    # Guest CANNOT access unrelated Project B or its private attachments
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_b}",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_b}/attachments/access",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403

    # Guest CANNOT access organization directory, teams, settings, or audit logs
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/members",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/teams",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/audit-logs",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/settings",
            headers={"Authorization": f"Bearer {guest_jwt}"},
        )
    ).status_code == 403

    # Expired project invitation is rejected
    exp_inv = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_b}/invitations",
        json={"email": "late.guest@external.com", "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    exp_raw = exp_inv.json()["invitation_token"]
    exp_id = exp_inv.json()["id"]
    factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        from app.database.session import set_tenant_context
        await set_tenant_context(s, org_id)
        await s.execute(
            update(ProjectInvitation)
            .where(ProjectInvitation.id == exp_id)
            .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=5))
        )
        await s.commit()

    exp_res = await pg_client.post(
        f"/api/v1/invitations/projects/{exp_raw}/accept-register",
        json={"full_name": "Late Guest", "password": "ClientPass123"},
    )
    assert exp_res.status_code == 400
    assert exp_res.json()["error"]["code"] == "invitation_expired"


@pytest.mark.asyncio
async def test_websocket_authorization_enforces_guest_isolation(
    pg_client: AsyncClient, pg_app_factory, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa_ws@taskflow.io", full_name="SAWS", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="owner_ws@acme.io", full_name="OwnerWS")
    guest = await create_user_direct(pg_clean_db, email="guest_ws@ext.io", full_name="GuestWS")

    sa_tok = await _login_token(pg_client, sa.email)
    owner_tok = await _login_token(pg_client, owner.email)
    guest_tok = await _login_token(pg_client, guest.email)

    org_id = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "WS Org", "slug": "ws-org", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    proj_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "WSA", "name": "WS Project A"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    proj_b = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "WSB", "name": "WS Project B"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]

    inv = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_a}/invitations",
            json={"email": guest.email, "role": "GUEST"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["invitation_token"]
    acc = await pg_client.post(
        f"/api/v1/invitations/projects/{inv}/accept",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert acc.status_code == 200

    from app.database.redis import set_redis_client

    set_redis_client(None)
    with TestClient(pg_app_factory) as sync_client:
        # Guest CAN subscribe to assigned Project A room
        with sync_client.websocket_connect(
            f"/api/v1/ws/subscribe?org_id={org_id}&channel=project:{proj_a}&token={guest_tok}"
        ) as ws:
            msg = ws.receive_json()
            assert msg["type"] == "subscribed"

        # Guest CANNOT subscribe to directory, audit, or unrelated Project B rooms
        for forbidden_channel in ("directory", "audit", f"project:{proj_b}"):
            with pytest.raises(WebSocketDisconnect) as exc_info:
                with sync_client.websocket_connect(
                    f"/api/v1/ws/subscribe?org_id={org_id}&channel={forbidden_channel}&token={guest_tok}"
                ):
                    pass
            assert exc_info.value.code == 4403
