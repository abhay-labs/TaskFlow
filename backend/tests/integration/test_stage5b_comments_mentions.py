import asyncio
import json
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from starlette.testclient import TestClient
from tests.conftest import TEST_PG_APP_URL, create_user_direct
from app.database.redis import set_redis_client
from app.database.session import clear_tenant_context, set_tenant_context
from app.modules.comments.models import CommentMention, IssueComment


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _setup_org_projects_and_users(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s5b@taskflow.io", full_name="SA S5B", is_superadmin=True
    )
    owner = await create_user_direct(
        pg_clean_db, email="owner.s5b@acme.io", full_name="Owner S5B"
    )
    dev1 = await create_user_direct(
        pg_clean_db, email="alex@acme.io", full_name="Alex Rivera"
    )
    dev2 = await create_user_direct(
        pg_clean_db, email="alex@partner.io", full_name="Alex Rivera"
    )
    suspended = await create_user_direct(
        pg_clean_db, email="suspended.s5b@acme.io", full_name="Suspended Member"
    )
    non_proj_member = await create_user_direct(
        pg_clean_db, email="outsider.p1@acme.io", full_name="Alex Outsider"
    )
    viewer = await create_user_direct(
        pg_clean_db, email="viewer.s5b@acme.io", full_name="Viewer S5B"
    )
    guest = await create_user_direct(
        pg_clean_db, email="guest.s5b@client.io", full_name="Client Guest"
    )
    org_b_owner = await create_user_direct(
        pg_clean_db, email="owner.b5b@beta.io", full_name="Alex Beta"
    )

    async with pg_clean_db.begin() as conn:
        await conn.execute(
            text("UPDATE public.users SET job_title = 'Staff Engineer' WHERE id = :id"),
            {"id": dev1.id},
        )
        await conn.execute(
            text("UPDATE public.users SET job_title = 'Backend Engineer' WHERE id = :id"),
            {"id": dev2.id},
        )
        await conn.execute(
            text("UPDATE public.users SET job_title = 'External Reviewer' WHERE id = :id"),
            {"id": guest.id},
        )

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    dev1_tok = await _login(pg_client, dev1.email)
    dev2_tok = await _login(pg_client, dev2.email)
    viewer_tok = await _login(pg_client, viewer.email)
    guest_tok = await _login(pg_client, guest.email)
    org_b_tok = await _login(pg_client, org_b_owner.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme 5B", "slug": f"acme-5b-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Beta 5B", "slug": f"beta-5b-{uuid.uuid4().hex[:6]}", "owner_user_id": str(org_b_owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, r in [
        (dev1, "MEMBER"),
        (dev2, "MEMBER"),
        (suspended, "MEMBER"),
        (non_proj_member, "MEMBER"),
        (viewer, "MEMBER"),
        (guest, "GUEST"),
    ]:
        res = await pg_client.post(
            f"/api/v1/organizations/{org_a}/members",
            json={"user_id": str(u.id), "role": r},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert res.status_code == 201, res.text

    p1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "THRD", "name": "Thread Main", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    p2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "OTHR", "name": "Other Proj", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    p_org_b = (
        await pg_client.post(
            f"/api/v1/organizations/{org_b}/projects",
            json={"key": "BETA", "name": "Beta Proj", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {org_b_tok}"},
        )
    ).json()["id"]

    for u, role in [
        (dev1, "DEVELOPER"),
        (dev2, "DEVELOPER"),
        (suspended, "DEVELOPER"),
        (viewer, "VIEWER"),
        (guest, "GUEST"),
    ]:
        pm = await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/members",
            json={"user_id": str(u.id), "role": role},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert pm.status_code == 201, pm.text

    # Now suspend the member account so existing membership transitions to suspended state
    async with pg_clean_db.begin() as conn:
        await conn.execute(
            text("UPDATE public.users SET is_active = false WHERE id = :id"),
            {"id": suspended.id},
        )

    i1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Primary issue", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()["id"]
    i1_b = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Second issue same project", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()["id"]
    i2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p2}/issues",
            json={"summary": "Other project issue", "issue_type": "BUG"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]

    return {
        "org_a": org_a,
        "org_b": org_b,
        "p1": p1,
        "p2": p2,
        "p_org_b": p_org_b,
        "i1": i1,
        "i1_b": i1_b,
        "i2": i2,
        "owner": (owner, owner_tok),
        "dev1": (dev1, dev1_tok),
        "dev2": (dev2, dev2_tok),
        "suspended": suspended,
        "non_proj_member": non_proj_member,
        "viewer": (viewer, viewer_tok),
        "guest": (guest, guest_tok),
        "org_b_owner": (org_b_owner, org_b_tok),
    }


@pytest.mark.asyncio
async def test_stage5b_threaded_comments_depth_bounds_cross_boundary_and_pagination(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_org_projects_and_users(pg_client, pg_clean_db)
    org_a, org_b = ctx["org_a"], ctx["org_b"]
    i1, i1_b, i2 = ctx["i1"], ctx["i1_b"], ctx["i2"]
    _, owner_tok = ctx["owner"]
    _, dev1_tok = ctx["dev1"]
    _, dev2_tok = ctx["dev2"]
    _, org_b_tok = ctx["org_b_owner"]

    # Reject client-supplied thread_depth via extra="forbid"
    spoof = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Depth spoof", "visibility": "EXTERNAL", "thread_depth": 0},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert spoof.status_code == 422

    # Build a full 0 -> 1 -> 2 -> 3 -> 4 chain
    d0 = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Root thread zero", "visibility": "EXTERNAL"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert d0.status_code == 201
    parent_id = d0.json()["id"]
    assert d0.json()["thread_depth"] == 0

    for expected_depth in [1, 2, 3, 4]:
        rep = await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={"content": f"Reply depth {expected_depth}", "parent_comment_id": parent_id},
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
        assert rep.status_code == 201, rep.text
        body = rep.json()
        assert body["thread_depth"] == expected_depth
        assert body["parent_comment_id"] == parent_id
        assert body["visibility"] == "EXTERNAL"
        parent_id = body["id"]

    # Depth 5 MUST be rejected
    d5 = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Too deep", "parent_comment_id": parent_id},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert d5.status_code == 400
    assert d5.json()["error"]["code"] == "max_comment_depth_exceeded"

    # Cross-issue parent in same project rejected
    other_issue_c = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1_b}/comments",
            json={"content": "Different issue", "visibility": "EXTERNAL"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()["id"]
    cross_issue = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Cross issue reply", "parent_comment_id": other_issue_c},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert cross_issue.status_code == 400
    assert cross_issue.json()["error"]["code"] == "invalid_parent_comment"

    # Cross-project parent rejected
    p2_c = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i2}/comments",
            json={"content": "Other project comment", "visibility": "INTERNAL"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    cross_proj = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Cross project reply", "parent_comment_id": p2_c},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert cross_proj.status_code == 400
    assert cross_proj.json()["error"]["code"] == "invalid_parent_comment"

    # Cross-org parent rejected
    org_b_issue = (
        await pg_client.post(
            f"/api/v1/organizations/{org_b}/projects/{ctx['p_org_b']}/issues",
            json={"summary": "Org B work", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {org_b_tok}"},
        )
    ).json()["id"]
    org_b_c = (
        await pg_client.post(
            f"/api/v1/organizations/{org_b}/issues/{org_b_issue}/comments",
            json={"content": "Org B parent", "visibility": "EXTERNAL"},
            headers={"Authorization": f"Bearer {org_b_tok}"},
        )
    ).json()["id"]
    cross_org = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Cross org parent ref", "parent_comment_id": org_b_c},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert cross_org.status_code == 404

    # Add 2 more root threads -> verify root pagination + nested tree assembly
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Second root", "visibility": "EXTERNAL"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Third root", "visibility": "EXTERNAL"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    page1 = await pg_client.get(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments?page=1&page_size=2",
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert page1.status_code == 200
    p1_data = page1.json()
    assert p1_data["total"] == 3
    assert p1_data["total_comments"] == 7
    assert p1_data["total_pages"] == 2
    assert len(p1_data["items"]) == 2
    assert p1_data["items"][0]["replies"][0]["replies"][0]["replies"][0]["replies"][0]["thread_depth"] == 4


@pytest.mark.asyncio
async def test_stage5b_comment_visibility_inheritance_and_guest_isolation(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_org_projects_and_users(pg_client, pg_clean_db)
    org_a, i1 = ctx["org_a"], ctx["i1"]
    _, dev1_tok = ctx["dev1"]
    _, viewer_tok = ctx["viewer"]
    _, guest_tok = ctx["guest"]

    int_root = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={"content": "Internal root budget", "visibility": "INTERNAL"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    int_reply = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={"content": "Internal reply details", "parent_comment_id": int_root["id"]},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    assert int_reply["visibility"] == "INTERNAL"
    assert int_reply["thread_depth"] == 1

    ext_root = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={"content": "Public sprint status", "visibility": "EXTERNAL"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    # Client cannot downgrade an INTERNAL reply to EXTERNAL
    downgrade = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={
            "content": "Attempt leak reply",
            "visibility": "EXTERNAL",
            "parent_comment_id": int_root["id"],
        },
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert downgrade.status_code == 400
    assert downgrade.json()["error"]["code"] == "reply_visibility_mismatch"

    # Cannot change parent visibility once replies exist
    flip_parent = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/comments/{int_root['id']}",
        json={"visibility": "EXTERNAL"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert flip_parent.status_code == 400
    assert flip_parent.json()["error"]["code"] == "comment_has_replies"

    # Guest cannot list or fetch INTERNAL root/reply, cannot reply to INTERNAL comment
    g_list = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).json()
    assert g_list["total"] == 1
    assert [c["id"] for c in g_list["items"]] == [ext_root["id"]]

    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/comments/{int_reply['id']}",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={"content": "Guest hijack", "parent_comment_id": int_root["id"]},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403

    # Guest CAN reply to EXTERNAL root and inherits EXTERNAL visibility
    g_rep = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Guest reply OK", "parent_comment_id": ext_root["id"]},
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert g_rep.status_code == 201
    assert g_rep.json()["visibility"] == "EXTERNAL"
    assert g_rep.json()["thread_depth"] == 1

    # VIEWER cannot post or reply
    v_rep = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Viewer reply blocked", "parent_comment_id": ext_root["id"]},
        headers={"Authorization": f"Bearer {viewer_tok}"},
    )
    assert v_rep.status_code == 403


@pytest.mark.asyncio
async def test_stage5b_secure_mentions_collisions_guest_redaction_and_validation(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_org_projects_and_users(pg_client, pg_clean_db)
    org_a, p1, i1 = ctx["org_a"], ctx["p1"], ctx["i1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, dev2_tok = ctx["dev2"]
    suspended = ctx["suspended"]
    non_proj_member = ctx["non_proj_member"]
    guest, guest_tok = ctx["guest"]
    org_b_owner, _ = ctx["org_b_owner"]

    # Internal author searching "Alex": gets both active Project 1 "Alex Rivera" entries disambiguated,
    # NEVER suspended/non-project/Org-B "Alex"
    cand_int = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{p1}/mentions/candidates?q=Alex&visibility=INTERNAL",
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert cand_int.status_code == 200
    rows = cand_int.json()
    returned_ids = {r["user_id"] for r in rows}
    assert returned_ids == {str(dev1.id), str(dev2.id)}
    assert str(suspended.id) not in returned_ids
    assert str(non_proj_member.id) not in returned_ids
    assert str(org_b_owner.id) not in returned_ids
    assert rows[0]["email"] != rows[1]["email"]
    assert rows[0]["disambiguator"] != rows[1]["disambiguator"]

    # INTERNAL scope excludes GUEST even when searching "Client"
    cand_client_int = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{p1}/mentions/candidates?q=Client&visibility=INTERNAL",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    assert cand_client_int == []

    # GUEST searching "Alex" (EXTERNAL): sees ONLY active Project 1 members, NO emails anywhere, safe #id6 disambiguator
    cand_guest = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{p1}/mentions/candidates?q=Alex&visibility=EXTERNAL",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert cand_guest.status_code == 200
    g_rows = cand_guest.json()
    assert {r["user_id"] for r in g_rows} == {str(dev1.id), str(dev2.id)}
    assert all(r["email"] is None for r in g_rows)
    assert all("@" not in r["disambiguator"] for r in g_rows)
    assert g_rows[0]["disambiguator"] != g_rows[1]["disambiguator"]

    # Guest cannot query INTERNAL mention candidates or probe by email domain/localpart
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{p1}/mentions/candidates?q=Alex&visibility=INTERNAL",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).status_code == 403
    probe_email = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{p1}/mentions/candidates?q=partner&visibility=EXTERNAL",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert probe_email.status_code == 200
    assert probe_email.json() == []

    # Valid mention in comment persists canonical UUID in comment_mentions
    c_ok = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={
            "content": "Looping @Alex Rivera on rollout",
            "visibility": "INTERNAL",
            "mention_user_ids": [str(dev2.id)],
        },
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert c_ok.status_code == 201, c_ok.text
    assert [m["user_id"] for m in c_ok.json()["mentions"]] == [str(dev2.id)]

    # Reject invalid / suspended / non-project / cross-org / guest-in-INTERNAL mentions
    for bad_uid, expected_code in [
        (str(uuid.uuid4()), "invalid_mention_target"),
        (str(suspended.id), "invalid_mention_target"),
        (str(non_proj_member.id), "invalid_mention_target"),
        (str(org_b_owner.id), "invalid_mention_target"),
        (str(guest.id), "mention_visibility_ineligible"),
    ]:
        bad = await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={
                "content": "Invalid mention",
                "visibility": "INTERNAL",
                "mention_user_ids": [bad_uid],
            },
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert bad.status_code == 400, f"{bad_uid}: {bad.text}"
        assert bad.json()["error"]["code"] == expected_code

    # External comment CAN mention project GUEST
    ext_mention = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={
            "content": "Ready for @Client Guest signoff",
            "visibility": "EXTERNAL",
            "mention_user_ids": [str(guest.id)],
        },
        headers={"Authorization": f"Bearer {dev2_tok}"},
    )
    assert ext_mention.status_code == 201


@pytest.mark.asyncio
async def test_stage5b_tombstone_deletion_preserves_thread_and_scrubs_text(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_org_projects_and_users(pg_client, pg_clean_db)
    org_a, i1 = ctx["org_a"], ctx["i1"]
    dev2, dev2_tok = ctx["dev2"]
    _, dev1_tok = ctx["dev1"]
    _, guest_tok = ctx["guest"]

    root = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={
                "content": "CONFIDENTIAL-ORIGINAL-BODY mentioning @Alex Rivera",
                "visibility": "EXTERNAL",
                "mention_user_ids": [str(dev2.id)],
            },
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    reply1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            json={"content": "Important child reply", "parent_comment_id": root["id"]},
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
    ).json()

    # Unauthorized user cannot delete another author's comment
    assert (
        await pg_client.delete(
            f"/api/v1/organizations/{org_a}/comments/{root['id']}",
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
    ).status_code == 403

    # Author deletes root comment -> becomes tombstone, child reply preserved, DB text & mentions scrubbed
    del_res = await pg_client.delete(
        f"/api/v1/organizations/{org_a}/comments/{root['id']}",
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert del_res.status_code == 200

    tree = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).json()
    assert len(tree["items"]) == 1
    tomb = tree["items"][0]
    assert tomb["is_deleted"] is True
    assert tomb["content"] == "[Comment deleted]"
    assert tomb["mentions"] == []
    assert "CONFIDENTIAL-ORIGINAL-BODY" not in json.dumps(tomb)
    assert len(tomb["replies"]) == 1
    assert tomb["replies"][0]["id"] == reply1["id"]

    # Direct single-comment fetch also returns scrubbed tombstone
    single = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/comments/{root['id']}",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    assert single["content"] == "[Comment deleted]"
    assert single["is_deleted"] is True

    # Cannot reply to a deleted tombstone
    rep_deleted = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={"content": "Late reply", "parent_comment_id": root["id"]},
        headers={"Authorization": f"Bearer {dev2_tok}"},
    )
    assert rep_deleted.status_code == 400
    assert rep_deleted.json()["error"]["code"] == "parent_comment_deleted"


@pytest.mark.asyncio
async def test_stage5b_comment_mentions_postgres_rls_isolation(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_org_projects_and_users(pg_client, pg_clean_db)
    org_a, org_b, i1 = ctx["org_a"], ctx["org_b"], ctx["i1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, _ = ctx["dev2"]

    c_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{i1}/comments",
        json={
            "content": "RLS mention check",
            "visibility": "EXTERNAL",
            "mention_user_ids": [str(dev2.id)],
        },
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert c_res.status_code == 201
    comment_id = uuid.UUID(c_res.json()["id"])

    async with pg_clean_db.connect() as conn:
        rls = (
            await conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = 'comment_mentions'"
                )
            )
        ).one()
        assert rls == (True, True)

    app_engine = create_async_engine(TEST_PG_APP_URL)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        # Missing context fails closed
        async with app_factory() as s:
            assert (await s.execute(select(CommentMention))).scalars().all() == []

        # Tenant B sees 0 Tenant A mentions and cannot insert cross-tenant mention
        async with app_factory() as s:
            try:
                await set_tenant_context(s, uuid.UUID(org_b))
                assert (await s.execute(select(CommentMention))).scalars().all() == []
                with pytest.raises(Exception):
                    async with s.begin_nested():
                        await s.execute(
                            text(
                                "INSERT INTO public.comment_mentions "
                                "(id, organization_id, project_id, issue_id, comment_id, mentioned_user_id, mentioning_user_id, created_at) "
                                "VALUES (:id, :org_a, :proj, :issue, :cid, :mu, :au, now())"
                            ),
                            {
                                "id": uuid.uuid4(),
                                "org_a": uuid.UUID(org_a),
                                "proj": uuid.UUID(ctx["p1"]),
                                "issue": uuid.UUID(i1),
                                "cid": comment_id,
                                "mu": dev2.id,
                                "au": dev1.id,
                            },
                        )
            finally:
                await clear_tenant_context(s)

        # Tenant A sees its mention cleanly
        async with app_factory() as s:
            try:
                await set_tenant_context(s, uuid.UUID(org_a))
                rows = (
                    await s.execute(select(CommentMention).where(CommentMention.comment_id == comment_id))
                ).scalars().all()
                assert len(rows) == 1
                assert rows[0].mentioned_user_id == dev2.id
            finally:
                await clear_tenant_context(s)
    finally:
        await app_engine.dispose()


def test_stage5b_websocket_comment_reply_mention_update_delete_and_guest_isolation(
    pg_app_factory, pg_clean_db: AsyncEngine, real_redis
):
    loop = asyncio.new_event_loop()

    async def _seed():
        sa = await create_user_direct(pg_clean_db, email="sa.ws5b@taskflow.io", full_name="SA5B", is_superadmin=True)
        owner = await create_user_direct(pg_clean_db, email="own.ws5b@acme.io", full_name="Owner5B")
        dev = await create_user_direct(pg_clean_db, email="dev.ws5b@acme.io", full_name="Dev5B")
        guest = await create_user_direct(pg_clean_db, email="guest.ws5b@client.io", full_name="Guest5B")
        outsider = await create_user_direct(pg_clean_db, email="out.ws5b@other.io", full_name="Outsider5B")
        return sa, owner, dev, guest, outsider

    try:
        sa, owner, dev, guest, outsider = loop.run_until_complete(_seed())
    finally:
        loop.close()

    with TestClient(pg_app_factory) as tc:
        set_redis_client(real_redis)
        sa_tok = tc.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"}).json()["access_token"]
        owner_tok = tc.post("/api/v1/auth/login", json={"email": owner.email, "password": "EnterprisePass123"}).json()["access_token"]
        dev_tok = tc.post("/api/v1/auth/login", json={"email": dev.email, "password": "EnterprisePass123"}).json()["access_token"]
        guest_tok = tc.post("/api/v1/auth/login", json={"email": guest.email, "password": "EnterprisePass123"}).json()["access_token"]
        outsider_tok = tc.post("/api/v1/auth/login", json={"email": outsider.email, "password": "EnterprisePass123"}).json()["access_token"]

        org_id = tc.post(
            "/api/v1/organizations",
            json={"name": "WS5B Org", "slug": f"ws5b-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        ).json()["id"]
        for u, role in [(dev, "MEMBER"), (guest, "GUEST")]:
            tc.post(
                f"/api/v1/organizations/{org_id}/members",
                json={"user_id": str(u.id), "role": role},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        proj = tc.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "W5B", "name": "WS 5B Project"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        ).json()
        for u, role in [(dev, "DEVELOPER"), (guest, "GUEST")]:
            tc.post(
                f"/api/v1/organizations/{org_id}/projects/{proj['id']}/members",
                json={"user_id": str(u.id), "role": role},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        issue = tc.post(
            f"/api/v1/organizations/{org_id}/projects/{proj['id']}/issues",
            json={"summary": "Thread WS test", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        ).json()

        # Unauthorized tenant user rejected from project channel
        with pytest.raises(Exception):
            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=project:{proj['id']}&token={outsider_tok}"
            ):
                pass

        with tc.websocket_connect(
            f"/api/v1/ws/subscribe?org_id={org_id}&channel=project:{proj['id']}&token={dev_tok}"
        ) as ws_dev:
            assert ws_dev.receive_json()["type"] == "subscribed"
            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=project:{proj['id']}&token={guest_tok}"
            ) as ws_guest:
                assert ws_guest.receive_json()["type"] == "subscribed"

                # 1. INTERNAL root + INTERNAL mention -> Dev gets BOTH, Guest gets NEITHER
                c_int = tc.post(
                    f"/api/v1/organizations/{org_id}/issues/{issue['id']}/comments",
                    json={
                        "content": "Internal secret ping @Owner5B",
                        "visibility": "INTERNAL",
                        "mention_user_ids": [str(owner.id)],
                    },
                    headers={"Authorization": f"Bearer {dev_tok}"},
                ).json()
                ev1 = ws_dev.receive_json()
                ev2 = ws_dev.receive_json()
                assert ev1["event_type"] == "COMMENT_CREATED"
                assert ev2["event_type"] == "COMMENT_MENTIONED"
                assert "@" not in json.dumps(ev1) and "@" not in json.dumps(ev2)

                # 2. EXTERNAL root + reply + mention + update + delete -> delivered to BOTH with zero email leakage
                c_ext = tc.post(
                    f"/api/v1/organizations/{org_id}/issues/{issue['id']}/comments",
                    json={"content": "External parent", "visibility": "EXTERNAL"},
                    headers={"Authorization": f"Bearer {dev_tok}"},
                ).json()
                assert ws_dev.receive_json()["event_type"] == "COMMENT_CREATED"
                assert ws_guest.receive_json()["event_type"] == "COMMENT_CREATED"

                c_rep = tc.post(
                    f"/api/v1/organizations/{org_id}/issues/{issue['id']}/comments",
                    json={
                        "content": "External reply @Guest5B",
                        "parent_comment_id": c_ext["id"],
                        "mention_user_ids": [str(guest.id)],
                    },
                    headers={"Authorization": f"Bearer {dev_tok}"},
                ).json()
                dev_rep = ws_dev.receive_json()
                dev_men = ws_dev.receive_json()
                g_rep = ws_guest.receive_json()
                g_men = ws_guest.receive_json()
                assert dev_rep["event_type"] == "COMMENT_REPLIED"
                assert g_rep["event_type"] == "COMMENT_REPLIED"
                assert g_rep["payload"]["parent_comment_id"] == c_ext["id"]
                assert dev_men["event_type"] == "COMMENT_MENTIONED"
                assert g_men["event_type"] == "COMMENT_MENTIONED"
                assert "@" not in json.dumps(g_rep) and "@" not in json.dumps(g_men)

                tc.patch(
                    f"/api/v1/organizations/{org_id}/comments/{c_rep['id']}",
                    json={"content": "Updated external reply"},
                    headers={"Authorization": f"Bearer {dev_tok}"},
                )
                assert ws_dev.receive_json()["event_type"] == "COMMENT_UPDATED"
                assert ws_guest.receive_json()["event_type"] == "COMMENT_UPDATED"

                tc.delete(
                    f"/api/v1/organizations/{org_id}/comments/{c_ext['id']}",
                    headers={"Authorization": f"Bearer {dev_tok}"},
                )
                del_dev = ws_dev.receive_json()
                del_guest = ws_guest.receive_json()
                assert del_dev["event_type"] == "COMMENT_DELETED"
                assert del_guest["event_type"] == "COMMENT_DELETED"
                assert "External parent" not in json.dumps(del_guest)
                assert "Internal secret" not in json.dumps(g_rep)
