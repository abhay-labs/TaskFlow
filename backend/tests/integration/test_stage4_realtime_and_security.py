import asyncio
import json
import uuid
from fastapi.testclient import TestClient
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from app.database.redis import set_redis_client
from app.websocket.publisher import publish_realtime_event
from tests.conftest import TEST_PG_APP_URL, create_user_direct


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_stage4_rls_and_tenant_isolation_for_all_new_tables(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    """Verify PostgreSQL RLS fails closed and enforces tenant isolation on all 8 Stage 4 tables."""
    from sqlalchemy.ext.asyncio import create_async_engine

    sa = await create_user_direct(pg_clean_db, email="sa.rls4@taskflow.io", full_name="SA RLS4", is_superadmin=True)
    owner_a = await create_user_direct(pg_clean_db, email="own.a.rls4@acme.io", full_name="Owner A")
    owner_b = await create_user_direct(pg_clean_db, email="own.b.rls4@beta.io", full_name="Owner B")

    sa_tok = await _login(pg_client, sa.email)
    a_tok = await _login(pg_client, owner_a.email)
    _b_tok = await _login(pg_client, owner_b.email)

    org_a = uuid.UUID(
        (
            await pg_client.post(
                "/api/v1/organizations",
                json={"name": "RLS Org A", "slug": f"rls-a-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner_a.id)},
                headers={"Authorization": f"Bearer {sa_tok}"},
            )
        ).json()["id"]
    )
    org_b = uuid.UUID(
        (
            await pg_client.post(
                "/api/v1/organizations",
                json={"name": "RLS Org B", "slug": f"rls-b-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner_b.id)},
                headers={"Authorization": f"Bearer {sa_tok}"},
            )
        ).json()["id"]
    )

    proj_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "RLSA", "name": "RLS Project A"},
            headers={"Authorization": f"Bearer {a_tok}"},
        )
    ).json()
    scrum_board = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a['id']}/boards",
            json={"name": "Private Scrum A", "board_type": "SCRUM", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {a_tok}"},
        )
    ).json()
    sprint_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/boards/{scrum_board['id']}/sprints",
            json={"name": "RLS Sprint 1"},
            headers={"Authorization": f"Bearer {a_tok}"},
        )
    ).json()
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_a['id']}/issues",
        json={"summary": "RLS Issue", "issue_type": "TASK", "sprint_id": sprint_a["id"]},
        headers={"Authorization": f"Bearer {a_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/sprints/{sprint_a['id']}/start",
        json={},
        headers={"Authorization": f"Bearer {a_tok}"},
    )

    app_engine = create_async_engine(TEST_PG_APP_URL, future=True)
    factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)

    try:
        stage4_tables = [
            "workflows",
            "workflow_statuses",
            "workflow_transitions",
            "boards",
            "board_columns",
            "board_memberships",
            "sprints",
            "sprint_issues",
        ]

        # 0. Sanity: under Org A tenant context, all 8 Stage 4 tables actually contain rows!
        async with factory() as db:
            await db.execute(text("SELECT set_config('app.current_org_id', :oid, true)"), {"oid": str(org_a)})
            for tbl in stage4_tables:
                cnt = (await db.execute(text(f"SELECT count(*) FROM {tbl}"))).scalar_one()
                assert cnt >= 1, f"Expected seeded rows in {tbl} for Org A, got {cnt}"

        # 1. Missing tenant context fails closed (returns 0 rows on all 8 tables)
        async with factory() as db:
            for tbl in stage4_tables:
                cnt = (await db.execute(text(f"SELECT count(*) FROM {tbl}"))).scalar_one()
                assert cnt == 0, f"Expected fail-closed 0 rows for {tbl}, got {cnt}"

        # 2. Tenant B session sees ZERO Tenant A rows on all 8 tables & cannot insert cross-tenant
        async with factory() as db:
            await db.execute(text("SELECT set_config('app.current_org_id', :oid, true)"), {"oid": str(org_b)})
            for tbl in stage4_tables:
                cnt = (await db.execute(text(f"SELECT count(*) FROM {tbl}"))).scalar_one()
                assert cnt == 0, f"Tenant B leaked rows from {tbl}: {cnt}"

            with pytest.raises(Exception):
                await db.execute(
                    text(
                        "INSERT INTO boards (id, organization_id, project_id, name, board_type, visibility, filter_config_json, is_default, is_archived, created_at, updated_at) "
                        "VALUES (:id, :oid, :pid, 'Evil', 'KANBAN', 'PROJECT', '{}'::json, false, false, now(), now())"
                    ),
                    {"id": uuid.uuid4(), "oid": org_a, "pid": uuid.UUID(proj_a["id"])},
                )
            await db.rollback()
    finally:
        await app_engine.dispose()


@pytest.mark.asyncio
async def test_board_visibility_viewer_guest_and_cross_project_boundaries(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.sec4@taskflow.io", full_name="SA Sec4", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="own.sec4@acme.io", full_name="Owner Sec4")
    viewer = await create_user_direct(pg_clean_db, email="view.sec4@acme.io", full_name="Viewer Sec4")
    guest = await create_user_direct(pg_clean_db, email="guest.sec4@client.io", full_name="Guest Sec4")
    org_b_owner = await create_user_direct(pg_clean_db, email="ownb.sec4@other.io", full_name="Other Owner")

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    viewer_tok = await _login(pg_client, viewer.email)
    guest_tok = await _login(pg_client, guest.email)
    org_b_tok = await _login(pg_client, org_b_owner.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Sec Org A", "slug": f"sec-a-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Sec Org B", "slug": f"sec-b-{uuid.uuid4().hex[:5]}", "owner_user_id": str(org_b_owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    await pg_client.post(
        f"/api/v1/organizations/{org_a}/members",
        json={"user_id": str(viewer.id), "role": "MEMBER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/members",
        json={"user_id": str(guest.id), "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    p1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "PONE", "name": "Project One"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    p2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "PTWO", "name": "Project Two"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()

    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{p1['id']}/members",
        json={"user_id": str(viewer.id), "role": "VIEWER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{p1['id']}/members",
        json={"user_id": str(guest.id), "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    internal_board = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1['id']}/boards",
            json={"name": "Internal Exec Board", "board_type": "KANBAN", "visibility": "INTERNAL_ONLY"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    private_board = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1['id']}/boards",
            json={"name": "Private Triad Board", "board_type": "KANBAN", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()

    issue_p1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1['id']}/issues",
            json={"summary": "P1 work", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    issue_p2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p2['id']}/issues",
            json={"summary": "P2 work", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()

    # Guest cannot list or view INTERNAL_ONLY or PRIVATE board
    guest_boards = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{p1['id']}/boards",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).json()
    guest_board_ids = {b["id"] for b in guest_boards}
    assert internal_board["id"] not in guest_board_ids
    assert private_board["id"] not in guest_board_ids

    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/boards/{internal_board['id']}/view",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/boards/{private_board['id']}/view",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403

    # Viewer cannot move issues
    default_board = next(b for b in guest_boards if b["is_default"])
    viewer_move = await pg_client.post(
        f"/api/v1/organizations/{org_a}/boards/{default_board['id']}/move-issue",
        json={"issue_id": issue_p1["id"], "target_column_id": default_board["columns"][1]["id"]},
        headers={"Authorization": f"Bearer {viewer_tok}"},
    )
    assert viewer_move.status_code == 403

    # Cross-project issue movement denied
    cross_proj = await pg_client.post(
        f"/api/v1/organizations/{org_a}/boards/{default_board['id']}/move-issue",
        json={"issue_id": issue_p2["id"], "target_column_id": default_board["columns"][1]["id"]},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert cross_proj.status_code == 404

    # Cross-tenant Org B user denied accessing Org A's board/workflows
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/boards/{default_board['id']}/view",
            headers={"Authorization": f"Bearer {org_b_tok}"},
        )
    ).status_code == 403


def test_websocket_redis_pubsub_and_guest_internal_isolation(
    pg_app_factory, pg_clean_db: AsyncEngine, real_redis
):
    """Verify WebSocket auth, board channel ACLs, Redis Pub/Sub cross-process delivery, and Guest event isolation."""
    loop = asyncio.new_event_loop()

    async def _seed():
        sa = await create_user_direct(pg_clean_db, email="sa.ws@taskflow.io", full_name="SA WS", is_superadmin=True)
        owner = await create_user_direct(pg_clean_db, email="own.ws@acme.io", full_name="Owner WS")
        dev = await create_user_direct(pg_clean_db, email="dev.ws@acme.io", full_name="Dev WS")
        guest = await create_user_direct(pg_clean_db, email="guest.ws@client.io", full_name="Guest WS")
        return sa, owner, dev, guest

    try:
        sa, owner, dev, guest = loop.run_until_complete(_seed())
    finally:
        loop.close()

    with TestClient(pg_app_factory) as tc:
        # Point global app redis to clean real Redis
        set_redis_client(real_redis)

        sa_tok = tc.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"}).json()["access_token"]
        owner_tok = tc.post("/api/v1/auth/login", json={"email": owner.email, "password": "EnterprisePass123"}).json()["access_token"]
        dev_tok = tc.post("/api/v1/auth/login", json={"email": dev.email, "password": "EnterprisePass123"}).json()["access_token"]
        guest_tok = tc.post("/api/v1/auth/login", json={"email": guest.email, "password": "EnterprisePass123"}).json()["access_token"]

        org_id = tc.post(
            "/api/v1/organizations",
            json={"name": "WS Org", "slug": f"ws-org-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        ).json()["id"]

        tc.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"user_id": str(dev.id), "role": "MEMBER"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        tc.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"user_id": str(guest.id), "role": "GUEST"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        proj = tc.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "WSK", "name": "WebSocket Project"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        ).json()
        tc.post(
            f"/api/v1/organizations/{org_id}/projects/{proj['id']}/members",
            json={"user_id": str(dev.id), "role": "DEVELOPER"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        tc.post(
            f"/api/v1/organizations/{org_id}/projects/{proj['id']}/members",
            json={"user_id": str(guest.id), "role": "GUEST"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        internal_board = tc.post(
            f"/api/v1/organizations/{org_id}/projects/{proj['id']}/boards",
            json={"name": "Secret Board", "board_type": "KANBAN", "visibility": "INTERNAL_ONLY"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        ).json()
        issue = tc.post(
            f"/api/v1/organizations/{org_id}/projects/{proj['id']}/issues",
            json={"summary": "Live synced card", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        ).json()

        # Guest cannot subscribe to INTERNAL_ONLY board channel
        with pytest.raises(Exception):
            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=board:{internal_board['id']}&token={guest_tok}"
            ):
                pass

        # Connect both Dev and Guest to project channel simultaneously
        with tc.websocket_connect(
            f"/api/v1/ws/subscribe?org_id={org_id}&channel=project:{proj['id']}&token={dev_tok}"
        ) as ws_dev:
            hello_dev = ws_dev.receive_json()
            assert hello_dev["type"] == "subscribed"

            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=project:{proj['id']}&token={guest_tok}"
            ) as ws_guest:
                hello_guest = ws_guest.receive_json()
                assert hello_guest["type"] == "subscribed"
                assert hello_guest["role"] == "GUEST"

                # 1. Post INTERNAL comment -> Dev gets it via Redis Pub/Sub, Guest MUST NOT receive it!
                c_int = tc.post(
                    f"/api/v1/organizations/{org_id}/issues/{issue['id']}/comments",
                    json={"content": "Internal staff review note", "visibility": "INTERNAL"},
                    headers={"Authorization": f"Bearer {dev_tok}"},
                )
                assert c_int.status_code == 201
                evt_int = ws_dev.receive_json()
                assert evt_int["event_type"] == "COMMENT_CREATED"
                assert evt_int["visibility"] == "INTERNAL"

                # 2. Post EXTERNAL comment -> BOTH Dev and Guest receive it (Guest skipped the INTERNAL one cleanly!)
                c_ext = tc.post(
                    f"/api/v1/organizations/{org_id}/issues/{issue['id']}/comments",
                    json={"content": "External client update", "visibility": "EXTERNAL"},
                    headers={"Authorization": f"Bearer {dev_tok}"},
                )
                assert c_ext.status_code == 201
                evt_ext_dev = ws_dev.receive_json()
                evt_ext_guest = ws_guest.receive_json()
                assert evt_ext_dev["event_type"] == "COMMENT_CREATED"
                assert evt_ext_guest["event_type"] == "COMMENT_CREATED"
                assert evt_ext_guest["visibility"] == "EXTERNAL"
                assert evt_ext_guest["payload"]["comment_id"] == c_ext.json()["id"]

                # 3. Simulate external worker / cross-process Redis PUBLISH -> delivered live to Dev!
                ext_pubsub_loop = asyncio.new_event_loop()
                try:
                    from redis import asyncio as aioredis
                    from tests.conftest import TEST_REDIS_URL

                    async def _external_pub():
                        r = aioredis.from_url(TEST_REDIS_URL, decode_responses=True)
                        await r.publish(
                            "taskflow:ws:events",
                            json.dumps(
                                {
                                    "event_id": str(uuid.uuid4()),
                                    "event_type": "ISSUE_MOVED",
                                    "organization_id": org_id,
                                    "project_id": proj["id"],
                                    "visibility": "EXTERNAL",
                                    "payload": {"source": "worker_2", "issue_id": issue["id"]},
                                }
                            ),
                        )
                        await r.aclose()

                    ext_pubsub_loop.run_until_complete(_external_pub())
                finally:
                    ext_pubsub_loop.close()

                fanout_dev = ws_dev.receive_json()
                fanout_guest = ws_guest.receive_json()
                assert fanout_dev["event_type"] == "ISSUE_MOVED"
                assert fanout_dev["payload"]["source"] == "worker_2"
                assert fanout_guest["payload"]["source"] == "worker_2"
