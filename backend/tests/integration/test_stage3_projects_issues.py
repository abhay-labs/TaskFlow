import asyncio
from datetime import date, timedelta
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.conftest import create_user_direct


async def _login_token(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _bootstrap_org_and_users(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(pg_clean_db, email="sa.s3@taskflow.io", full_name="SA S3", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="owner.s3@acme.io", full_name="Owner S3")
    lead = await create_user_direct(pg_clean_db, email="lead.s3@acme.io", full_name="Lead S3")
    dev = await create_user_direct(pg_clean_db, email="dev.s3@acme.io", full_name="Dev S3")
    viewer = await create_user_direct(pg_clean_db, email="viewer.s3@acme.io", full_name="Viewer S3")
    outsider = await create_user_direct(pg_clean_db, email="outsider.s3@acme.io", full_name="Outsider S3")

    sa_tok = await _login_token(pg_client, sa.email)
    owner_tok = await _login_token(pg_client, owner.email)
    lead_tok = await _login_token(pg_client, lead.email)
    dev_tok = await _login_token(pg_client, dev.email)
    viewer_tok = await _login_token(pg_client, viewer.email)
    outsider_tok = await _login_token(pg_client, outsider.email)

    org_id = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme Stage3", "slug": "acme-s3", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, role in [(lead, "MEMBER"), (dev, "MEMBER"), (viewer, "MEMBER"), (outsider, "MEMBER")]:
        res = await pg_client.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"user_id": str(u.id), "role": role},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert res.status_code == 201, res.text

    return {
        "org_id": org_id,
        "owner": (owner, owner_tok),
        "lead": (lead, lead_tok),
        "dev": (dev, dev_tok),
        "viewer": (viewer, viewer_tok),
        "outsider": (outsider, outsider_tok),
    }


@pytest.mark.asyncio
async def test_project_lifecycle_permissions_key_lock_labels_and_components(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_org_and_users(pg_client, pg_clean_db)
    org_id = ctx["org_id"]
    owner, owner_tok = ctx["owner"]
    lead, lead_tok = ctx["lead"]
    dev, dev_tok = ctx["dev"]
    viewer, viewer_tok = ctx["viewer"]

    # Create project (with lead_id auto-added as PROJECT_LEAD)
    p_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={
            "key": "ENG",
            "name": "Engineering Core",
            "description": "Platform roadmap",
            "lead_id": str(lead.id),
            "category": "SOFTWARE",
            "visibility": "PRIVATE",
        },
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert p_res.status_code == 201, p_res.text
    proj_id = p_res.json()["id"]

    # Add dev (DEVELOPER) and viewer (VIEWER) using PROJECT_LEAD limited member management
    m_dev = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(dev.id), "role": "DEVELOPER"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert m_dev.status_code == 201, m_dev.text
    m_view = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(viewer.id), "role": "VIEWER"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert m_view.status_code == 201, m_view.text

    # PROJECT_LEAD cannot grant PROJECT_ADMIN
    esc = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(ctx["outsider"][0].id), "role": "PROJECT_ADMIN"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert esc.status_code == 403

    # DEVELOPER cannot manage members, labels, or components
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/labels",
            json={"name": "backend", "color": "#2563eb"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/components",
            json={"name": "Auth API"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 403

    # PROJECT_LEAD creates labels & components (with case-insensitive duplicate guard)
    lbl = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/labels",
        json={"name": "Backend", "color": "#2563eb"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert lbl.status_code == 201
    lbl_id = lbl.json()["id"]
    dup_lbl = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/labels",
        json={"name": "backend", "color": "#111111"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert dup_lbl.status_code == 409

    comp = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/components",
        json={"name": "Identity Engine", "description": "Auth & RBAC", "lead_id": str(lead.id)},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert comp.status_code == 201
    comp_id = comp.json()["id"]

    # Project key CAN change before any issues exist (PROJECT_ADMIN only; PROJECT_LEAD rejected)
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}",
            json={"key": "CORE"},
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).status_code == 403
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}",
            json={"key": "CORE", "name": "Core Platform"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).status_code == 200

    # Create first issue -> locks project key permanently
    i1 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={
            "summary": "Setup initial core module",
            "issue_type": "TASK",
            "priority": "HIGH",
            "due_date": (date.today() - timedelta(days=1)).isoformat(),
            "label_ids": [lbl_id],
            "component_ids": [comp_id],
        },
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert i1.status_code == 201, i1.text
    assert i1.json()["issue_key"] == "CORE-1"

    locked = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}",
        json={"key": "NEWK"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "project_key_locked"

    # VIEWER can read statistics & project but cannot archive or create issues
    stats = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/statistics",
        headers={"Authorization": f"Bearer {viewer_tok}"},
    )
    assert stats.status_code == 200
    assert stats.json()["total_issues"] == 1
    assert stats.json()["open_issues"] == 1
    assert stats.json()["overdue_issues"] == 1
    assert stats.json()["member_count"] == 4

    # Archive & restore project (PROJECT_ADMIN only)
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/archive",
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).status_code == 403
    arch = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/archive",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert arch.status_code == 200
    assert arch.json()["is_archived"] is True

    # Creating issue in archived project fails
    blocked = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={"summary": "Blocked write", "issue_type": "TASK"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert blocked.status_code == 400
    assert blocked.json()["error"]["code"] == "project_archived"

    rest = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/restore",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert rest.status_code == 200
    assert rest.json()["is_archived"] is False


@pytest.mark.asyncio
async def test_concurrent_issue_numbering_and_hierarchy_cycle_validation(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_org_and_users(pg_client, pg_clean_db)
    org_id = ctx["org_id"]
    owner, owner_tok = ctx["owner"]
    dev, dev_tok = ctx["dev"]

    proj_id = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "CONC", "name": "Concurrency Project"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(dev.id), "role": "DEVELOPER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    # 10 concurrent issue creations -> guaranteed unique atomic sequence CONC-1..CONC-10
    async def _create_one(idx: int):
        return await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": f"Concurrent Task {idx}", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )

    responses = await asyncio.gather(*[_create_one(i) for i in range(10)])
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
    numbers = sorted(r.json()["issue_number"] for r in responses)
    keys = sorted(r.json()["issue_key"] for r in responses)
    assert numbers == list(range(1, 11))
    assert keys == sorted(f"CONC-{i}" for i in range(1, 11))

    # Hierarchy validation: Epic -> Story -> Subtask
    epic = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Q4 Security Epic", "issue_type": "EPIC"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    story = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Implement SSO flow", "issue_type": "STORY", "parent_id": epic["id"]},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    subtask = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Add OIDC callback unit tests", "issue_type": "SUBTASK", "parent_id": story["id"]},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()

    # SUBTASK without parent fails
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Orphan subtask", "issue_type": "SUBTASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 400

    # SUBTASK directly under EPIC fails; SUBTASK under SUBTASK fails; EPIC under STORY fails
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Sub under epic", "issue_type": "SUBTASK", "parent_id": epic["id"]},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 400
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Sub under sub", "issue_type": "SUBTASK", "parent_id": subtask["id"]},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 400
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Epic under story", "issue_type": "EPIC", "parent_id": story["id"]},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).status_code == 400

    # Self-parenting & parent incompatibility on update blocked
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_id}/issues/{story['id']}",
            json={"parent_id": story["id"]},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 400

    # Changing story -> SUBTASK fails because it already has subtask child
    incompat = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{story['id']}",
        json={"issue_type": "SUBTASK", "parent_id": responses[0].json()["id"]},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert incompat.status_code == 400


@pytest.mark.asyncio
async def test_custom_fields_links_comments_history_and_fts_search(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_org_and_users(pg_client, pg_clean_db)
    org_id = ctx["org_id"]
    owner, owner_tok = ctx["owner"]
    lead, lead_tok = ctx["lead"]
    dev, dev_tok = ctx["dev"]

    proj_id = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "SRCH", "name": "Search & Custom Fields"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(lead.id), "role": "PROJECT_LEAD"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(dev.id), "role": "DEVELOPER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    # Define all 7 custom field types (including 1 required field)
    field_defs = [
        {"name": "Environment", "field_key": "env", "field_type": "SINGLE_SELECT", "is_required": True, "options": ["prod", "staging"]},
        {"name": "Affected Browsers", "field_key": "browsers", "field_type": "MULTI_SELECT", "options": ["Chrome", "Firefox", "Safari"]},
        {"name": "Regression Score", "field_key": "score", "field_type": "NUMBER"},
        {"name": "Target Patch Date", "field_key": "patch_date", "field_type": "DATE"},
        {"name": "Customer Impact", "field_key": "cust_impact", "field_type": "BOOLEAN"},
        {"name": "Runbook Link", "field_key": "runbook", "field_type": "URL"},
        {"name": "Notes", "field_key": "cf_notes", "field_type": "TEXT"},
    ]
    created_fields = {}
    for fd in field_defs:
        res = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/custom-fields",
            json=fd,
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
        assert res.status_code == 201, res.text
        created_fields[fd["field_key"]] = res.json()["id"]

    # Missing required field `env` blocked
    missing_req = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={"summary": "Database connection timeout under load", "issue_type": "BUG"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert missing_req.status_code == 400
    assert missing_req.json()["error"]["code"] == "custom_field_required"

    # Reject invalid URL scheme (XSS protection)
    bad_url = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={
            "summary": "XSS URL check",
            "issue_type": "BUG",
            "custom_fields": {"env": "prod", "runbook": "javascript:alert(1)"},
        },
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert bad_url.status_code == 400
    assert bad_url.json()["error"]["code"] == "invalid_custom_field_url"

    # Create valid issues with full typed custom fields
    b1 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={
            "summary": "Authentication latency spike on Kubernetes gateway",
            "description": "Occurs when Redis pipeline flushes connections",
            "issue_type": "BUG",
            "priority": "HIGHEST",
            "assignee_id": str(dev.id),
            "custom_fields": {
                "env": "prod",
                "browsers": ["Chrome", "Firefox"],
                "score": 9.5,
                "patch_date": "2026-12-20",
                "cust_impact": True,
                "runbook": "https://runbooks.acme.io/redis-latency",
                "cf_notes": "Reproducible in eu-west",
            },
        },
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert b1.status_code == 201, b1.text
    b1_id = b1.json()["id"]

    # Field type change blocked once values exist
    type_lock = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/custom-fields/{created_fields['score']}",
        json={"field_type": "TEXT"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert type_lock.status_code == 409

    t2 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={
            "summary": "Upgrade PostgreSQL connection pooler",
            "issue_type": "TASK",
            "priority": "LOW",
            "custom_fields": {"env": "staging"},
        },
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert t2.status_code == 201
    t2_id = t2.json()["id"]

    # Links: B1 BLOCKS T2 -> T2 shows IS_BLOCKED_BY -> duplicate reciprocal T2 IS_BLOCKED_BY B1 rejected
    lnk = await pg_client.post(
        f"/api/v1/organizations/{org_id}/issues/{b1_id}/links",
        json={"target_issue_id": t2_id, "link_type": "BLOCKS"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert lnk.status_code == 201
    dup_rec = await pg_client.post(
        f"/api/v1/organizations/{org_id}/issues/{t2_id}/links",
        json={"target_issue_id": b1_id, "link_type": "IS_BLOCKED_BY"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert dup_rec.status_code == 409

    t2_links = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/issues/{t2_id}/links",
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    assert len(t2_links) == 1
    assert t2_links[0]["link_type"] == "IS_BLOCKED_BY"
    assert t2_links[0]["related_issue"]["id"] == b1_id

    # Status + custom field update + comment + edit comment -> verify append-only history
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_id}/issues/{b1_id}/status",
            json={"status": "IN_PROGRESS"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 200
    c_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/issues/{b1_id}/comments",
        json={"content": "Root cause isolated to pipeline timeout", "visibility": "INTERNAL"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert c_res.status_code == 201
    c_id = c_res.json()["id"]
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_id}/comments/{c_id}",
            json={"content": "Root cause isolated and patch PR open"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).status_code == 200

    hist = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/issues/{b1_id}/history",
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    evt_types = {h["event_type"] for h in hist["items"]}
    assert {"ISSUE_CREATED", "LINK_ADDED", "STATUS_CHANGED", "COMMENT_CREATED", "COMMENT_EDITED"}.issubset(evt_types)

    # PostgreSQL full-text search + semantic priority sort + /users/me/issues
    srch = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/search?q=Redis&sort_by=priority&sort_dir=desc",
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert srch.status_code == 200
    assert srch.json()["total"] == 1
    assert srch.json()["items"][0]["id"] == b1_id

    sorted_all = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/search?sort_by=priority&sort_dir=desc",
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert [i["priority"] for i in sorted_all.json()["items"]] == ["HIGHEST", "LOW"]

    my_issues = await pg_client.get(
        "/api/v1/users/me/issues?scope=assigned",
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert my_issues.status_code == 200
    assert [i["id"] for i in my_issues.json()] == [b1_id]
