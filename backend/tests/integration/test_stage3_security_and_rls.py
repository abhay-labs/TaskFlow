import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from app.database.session import set_tenant_context
from tests.conftest import create_user_direct


async def _login_token(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_guest_isolation_internal_comments_history_links_and_reporter_forging(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.sec3@taskflow.io", full_name="SA3", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="owner.sec3@acme.io", full_name="Owner Sec")
    dev = await create_user_direct(pg_clean_db, email="dev.sec3@acme.io", full_name="Dev Sec")
    viewer = await create_user_direct(pg_clean_db, email="viewer.sec3@acme.io", full_name="Viewer Sec")

    sa_tok = await _login_token(pg_client, sa.email)
    owner_tok = await _login_token(pg_client, owner.email)
    dev_tok = await _login_token(pg_client, dev.email)
    viewer_tok = await _login_token(pg_client, viewer.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Tenant A", "slug": "tenant-a-s3", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Tenant B", "slug": "tenant-b-s3", "owner_user_id": str(sa.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    await pg_client.post(
        f"/api/v1/organizations/{org_a}/members",
        json={"user_id": str(dev.id), "role": "MEMBER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/members",
        json={"user_id": str(viewer.id), "role": "MEMBER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    proj_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "PORTAL", "name": "Client Portal"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    proj_b = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "INTERN", "name": "Internal Secret Project"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    org_b_proj = (
        await pg_client.post(
            f"/api/v1/organizations/{org_b}/projects",
            json={"key": "OTHR", "name": "Other Tenant Project"},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_a}/members",
        json={"user_id": str(dev.id), "role": "DEVELOPER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_a}/members",
        json={"user_id": str(viewer.id), "role": "VIEWER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    # Invite external guest strictly to Project A
    inv = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_a}/invitations",
        json={"email": "client.sec3@external.com", "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    guest_reg = await pg_client.post(
        f"/api/v1/invitations/projects/{inv.json()['invitation_token']}/accept-register",
        json={"full_name": "Client Guest", "password": "ClientPass123"},
    )
    assert guest_reg.status_code == 200
    guest_tok = guest_reg.json()["access_token"]

    # Create internal issue in Project B and issue in Project A with INTERNAL + EXTERNAL comments
    priv_issue_b = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_b}/issues",
            json={"summary": "Private roadmap item", "issue_type": "STORY"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    issue_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/issues",
            json={"summary": "Shared client deliverable", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()

    # Cross-project link between A and B exists for owner, but must be hidden from guest
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/links",
        json={"target_issue_id": priv_issue_b["id"], "link_type": "RELATES_TO"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    # Post 1 INTERNAL comment and 1 EXTERNAL comment on issue_a
    internal_c = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/comments",
            json={"content": "SECRET internal margin discussion", "visibility": "INTERNAL"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    ext_c = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/comments",
            json={"content": "Ready for client signoff", "visibility": "EXTERNAL"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()

    # 1. Guest CANNOT access Project B issue, Org B project, or search Project B
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{priv_issue_b['id']}",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_b}/projects/{org_b_proj}",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code in (403, 404)

    # 2. Guest reading Project A issue never sees internal user emails or Project B link
    g_issue = await pg_client.get(
        f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert g_issue.status_code == 200
    assert g_issue.json()["reporter"]["email"] is None
    g_links = await pg_client.get(
        f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/links",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert g_links.status_code == 200
    assert g_links.json() == []

    # 3. Guest listing comments sees ONLY EXTERNAL comment; INTERNAL omitted server-side
    g_comments = await pg_client.get(
        f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/comments",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert g_comments.status_code == 200
    assert g_comments.json()["total"] == 1
    assert [c["id"] for c in g_comments.json()["items"]] == [ext_c["id"]]

    # 4. Guest CANNOT see INTERNAL comment event in issue_history
    g_hist = await pg_client.get(
        f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/history",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert g_hist.status_code == 200
    assert all(h["visibility"] == "EXTERNAL" for h in g_hist.json()["items"])

    # 5. Guest CANNOT post INTERNAL comment, edit/escalate comment visibility, create EPIC, or edit issues
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/comments",
            json={"content": "Trying internal escalation", "visibility": "INTERNAL"},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    g_ext_c = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/comments",
        json={"content": "Looks good from client side", "visibility": "EXTERNAL"},
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert g_ext_c.status_code == 201
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/comments/{g_ext_c.json()['id']}",
            json={"visibility": "INTERNAL"},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/comments/{internal_c['id']}",
            json={"content": "Tamper internal"},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/issues",
            json={"summary": "Guest epic", "issue_type": "EPIC"},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403

    # 6. DEVELOPER cannot forge reporter_id or edit cross-project hierarchy
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/issues",
            json={"summary": "Forged reporter", "issue_type": "TASK", "reporter_id": str(owner.id)},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/issues",
            json={"summary": "Cross project child", "issue_type": "SUBTASK", "parent_id": priv_issue_b["id"]},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).status_code == 400

    # 7. VIEWER is strictly read-only on issues & comments
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/issues",
            json={"summary": "Viewer issue", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}",
            json={"summary": "Viewer edit"},
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{issue_a['id']}/comments",
            json={"content": "Viewer comment", "visibility": "EXTERNAL"},
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_postgres_stage3_rls_fail_closed_and_history_append_only(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.rls3@taskflow.io", full_name="SA RLS3", is_superadmin=True)
    sa_tok = await _login_token(pg_client, sa.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "RLS A", "slug": "rls-a-3"},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "RLS B", "slug": "rls-b-3"},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    proj_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "RLSA", "name": "RLS Proj A"},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    iss_a = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/issues",
            json={"summary": "RLS Isolated Issue", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

    # 1. Verify RLS enabled & forced on all 10 Stage 3 tables
    async with app_factory() as s:
        rls_rows = (
            await s.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname IN ('labels','components','issues','issue_links','issue_labels',"
                    "'issue_components','custom_field_definitions','issue_custom_field_values',"
                    "'issue_comments','issue_history') ORDER BY relname"
                )
            )
        ).all()
        assert len(rls_rows) == 10
        for tbl, en, frc in rls_rows:
            assert en is True and frc is True, f"{tbl} missing RLS/FORCE RLS"

    # 2. Missing app.current_org_id fails closed across Stage 3 tables
    async with app_factory() as s:
        for tbl in ["issues", "issue_comments", "issue_history", "custom_field_definitions", "labels", "components"]:
            cnt = (await s.execute(text(f"SELECT count(*) FROM public.{tbl}"))).scalar_one()
            assert cnt == 0

    # 3. Cross-tenant context (Org B) sees 0 issues from Org A and cannot write to Org A
    async with app_factory() as s:
        await set_tenant_context(s, org_b)
        cnt = (await s.execute(text("SELECT count(*) FROM public.issues"))).scalar_one()
        assert cnt == 0
        with pytest.raises(DBAPIError):
            await s.execute(
                text(
                    "INSERT INTO public.labels (id, organization_id, project_id, name, color, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), CAST(:org_a AS uuid), CAST(:pid AS uuid), 'x', '#000000', now(), now())"
                ),
                {"org_a": org_a, "pid": proj_a},
            )
        await s.rollback()

    # 4. Append-only immutability on `issue_history`: taskflow_app CANNOT UPDATE or DELETE
    async with app_factory() as s:
        await set_tenant_context(s, org_a)
        with pytest.raises(DBAPIError):
            await s.execute(
                text("UPDATE public.issue_history SET new_value = 'tampered' WHERE issue_id = CAST(:iid AS uuid)"),
                {"iid": iss_a},
            )
        await s.rollback()
        await set_tenant_context(s, org_a)
        with pytest.raises(DBAPIError):
            await s.execute(
                text("DELETE FROM public.issue_history WHERE issue_id = CAST(:iid AS uuid)"),
                {"iid": iss_a},
            )
        await s.rollback()

    # 5. tf_list_my_issues rejects invalid/tampered JWT directly inside PostgreSQL
    async with app_factory() as s:
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_list_my_issues('forged.jwt.token', 'assigned')"))
        await s.rollback()
