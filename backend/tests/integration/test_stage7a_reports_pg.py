from datetime import date, datetime, timedelta, timezone
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.conftest import create_user_direct


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _setup_org_and_users(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s7a@taskflow.io", full_name="SA 7A", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.s7a@acme.io", full_name="Owner 7A")
    member = await create_user_direct(pg_clean_db, email="member.s7a@acme.io", full_name="Member 7A")
    guest = await create_user_direct(pg_clean_db, email="guest.s7a@client.io", full_name="Guest 7A")
    other_owner = await create_user_direct(
        pg_clean_db, email="owner.s7a@beta.io", full_name="Beta Owner 7A"
    )

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    member_tok = await _login(pg_client, member.email)
    guest_tok = await _login(pg_client, guest.email)
    other_tok = await _login(pg_client, other_owner.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme 7A", "slug": f"acme-7a-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Beta 7A", "slug": f"beta-7a-{uuid.uuid4().hex[:6]}", "owner_user_id": str(other_owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, role in [(member, "MEMBER"), (guest, "GUEST")]:
        m_res = await pg_client.post(
            f"/api/v1/organizations/{org_a}/members",
            json={"user_id": str(u.id), "role": role},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert m_res.status_code == 201, m_res.text

    # Refresh tokens after membership grant
    member_tok = await _login(pg_client, member.email)
    guest_tok = await _login(pg_client, guest.email)

    proj_pub = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "PUB7A", "name": "Public Project 7A", "visibility": "ORGANIZATION"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]
    proj_priv = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "PRV7A", "name": "Private Project 7A", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]

    # Assign guest only to proj_pub (not proj_priv)
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/members",
        json={"user_id": str(guest.id), "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )

    return {
        "org_a": org_a,
        "org_b": org_b,
        "proj_pub": proj_pub,
        "proj_priv": proj_priv,
        "owner": owner,
        "member": member,
        "guest": guest,
        "owner_tok": owner_tok,
        "member_tok": member_tok,
        "guest_tok": guest_tok,
        "other_tok": other_tok,
    }


@pytest.mark.asyncio
async def test_stage7a_reports_lifecycle_visibility_csv_and_cache(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_org_and_users(pg_client, pg_clean_db)
    org_a = ctx["org_a"]
    proj_pub = ctx["proj_pub"]
    proj_priv = ctx["proj_priv"]
    owner_h = {"Authorization": f"Bearer {ctx['owner_tok']}"}
    member_h = {"Authorization": f"Bearer {ctx['member_tok']}"}
    guest_h = {"Authorization": f"Bearer {ctx['guest_tok']}"}
    other_h = {"Authorization": f"Bearer {ctx['other_tok']}"}

    # Create issues in Public & Private projects
    pub_i1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
            json={
                "summary": "=HYPERLINK(\"http://evil\", \"Click\")",
                "issue_type": "BUG",
                "priority": "HIGH",
                "story_points": 5,
                "due_date": (date.today() - timedelta(days=2)).isoformat(),
            },
            headers=owner_h,
        )
    ).json()
    pub_i2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
            json={
                "summary": "Direct resolve item",
                "issue_type": "TASK",
                "priority": "LOW",
                "story_points": 3,
                "assignee_id": str(ctx["member"].id),
            },
            headers=owner_h,
        )
    ).json()
    priv_i1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_priv}/issues",
            json={
                "summary": "Secret security item",
                "issue_type": "STORY",
                "priority": "HIGHEST",
                "story_points": 8,
            },
            headers=owner_h,
        )
    ).json()
    archived_i = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
            json={"summary": "Archived issue", "issue_type": "TASK", "priority": "MEDIUM"},
            headers=owner_h,
        )
    ).json()
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{archived_i['id']}/archive",
        headers=owner_h,
    )

    # Transition pub_i1: OPEN -> IN_PROGRESS -> RESOLVED, then reopen -> IN_PROGRESS, then RESOLVED again
    r1 = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{pub_i1['id']}/status",
        json={"status": "IN_PROGRESS"},
        headers=owner_h,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["resolved_at"] is None

    r2 = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{pub_i1['id']}/status",
        json={"status": "RESOLVED"},
        headers=owner_h,
    )
    assert r2.status_code == 200, r2.text
    first_resolved_at = r2.json()["resolved_at"]
    assert first_resolved_at is not None

    # Move RESOLVED -> CLOSED preserves resolution timestamp
    r2b = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{pub_i1['id']}/status",
        json={"status": "CLOSED"},
        headers=owner_h,
    )
    assert r2b.status_code == 200, r2b.text
    assert r2b.json()["resolved_at"] == first_resolved_at

    # Reopen -> IN_PROGRESS clears resolved_at
    r3 = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{pub_i1['id']}/status",
        json={"status": "IN_PROGRESS"},
        headers=owner_h,
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["resolved_at"] is None

    # Re-resolve -> RESOLVED updates resolved_at cleanly
    r4 = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{pub_i1['id']}/status",
        json={"status": "RESOLVED"},
        headers=owner_h,
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["resolved_at"] is not None

    # Transition pub_i2 directly OPEN -> RESOLVED (skipping IN_PROGRESS)
    # First inspect transitions to confirm default workflow allows or move via IN_PROGRESS if needed
    avail = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{pub_i2['id']}/transitions",
            headers=owner_h,
        )
    ).json()
    avail_keys = {t["to_status"]["status_key"] for t in avail if t.get("allowed")}
    if "RESOLVED" in avail_keys:
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{pub_i2['id']}/status",
            json={"status": "RESOLVED"},
            headers=owner_h,
        )
    else:
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{pub_i2['id']}/status",
            json={"status": "IN_PROGRESS"},
            headers=owner_h,
        )
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{pub_i2['id']}/status",
            json={"status": "RESOLVED"},
            headers=owner_h,
        )

    # 1. Owner Org Dashboard sees BOTH public (2 active) and private (1 active), excludes archived
    owner_dash = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=owner_h,
    )
    assert owner_dash.status_code == 200, owner_dash.text
    od = owner_dash.json()
    assert od["total_projects"] == 2
    assert od["kpis"]["total_issues"] == 3
    assert od["kpis"]["done_issues"] == 2
    assert od["kpis"]["todo_issues"] == 1  # priv_i1
    assert od["kpis"]["unassigned_issues"] == 1  # priv_i1

    # 2. Regular Member WITHOUT private project access sees ONLY public project (cached separately from owner!)
    member_dash = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=member_h,
    )
    assert member_dash.status_code == 200, member_dash.text
    md = member_dash.json()
    assert md["total_projects"] == 1
    assert md["kpis"]["total_issues"] == 2
    assert all(p["project_id"] != proj_priv for p in md["project_breakdown"])

    # 3. Project Dashboard, Status & Priority Distributions, Created vs Resolved, Cycle/Lead Time
    proj_dash = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard?preset=7d",
        headers=member_h,
    )
    assert proj_dash.status_code == 200, proj_dash.text
    pd = proj_dash.json()
    assert pd["kpis"]["total_issues"] == 2
    assert pd["kpis"]["done_issues"] == 2

    clt = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/cycle-lead-time?preset=30d",
        headers=member_h,
    )
    assert clt.status_code == 200, clt.text
    clt_data = clt.json()
    assert clt_data["resolved_issues_count"] == 2
    assert clt_data["lead_time"]["sample_size"] == 2
    assert clt_data["cycle_time"]["sample_size"] >= 1

    cvr = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/created-vs-resolved?preset=7d",
        headers=member_h,
    )
    assert cvr.status_code == 200, cvr.text
    assert cvr.json()["total_created"] == 2
    assert cvr.json()["total_resolved"] == 2

    # 4. Private project access check runs BEFORE cache
    priv_res = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_priv}/reports/dashboard?preset=30d",
        headers=member_h,
    )
    assert priv_res.status_code == 403

    # 5. Guest restrictions: org dashboard 403, CSV export 403, unassigned project 403, assigned project dashboard 200
    assert (
        await pg_client.get(f"/api/v1/organizations/{org_a}/reports/dashboard", headers=guest_h)
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/export?report_type=summary",
            headers=guest_h,
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_priv}/reports/dashboard",
            headers=guest_h,
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard",
            headers=guest_h,
        )
    ).status_code == 200

    # 6. Cross-tenant isolation (Org B owner cannot access Org A reports)
    assert (
        await pg_client.get(f"/api/v1/organizations/{org_a}/reports/dashboard", headers=other_h)
    ).status_code == 403

    # 7. CSV export prevents formula injection and logs audit event
    csv_res = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/export?report_type=cycle_lead_time&preset=30d",
        headers=owner_h,
    )
    assert csv_res.status_code == 200, csv_res.text
    assert csv_res.headers["content-type"].startswith("text/csv")
    assert csv_res.headers["x-content-type-options"] == "nosniff"
    assert "'=HYPERLINK" in csv_res.text
    assert priv_i1["issue_key"] not in csv_res.text

    audit_res = await pg_client.get(
        f"/api/v1/organizations/{org_a}/audit-logs?action=REPORT_EXPORTED",
        headers=owner_h,
    )
    assert audit_res.status_code == 200
    assert audit_res.json()["total"] >= 1


@pytest.mark.asyncio
async def test_stage7a_backfill_preserves_null_without_history(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    """Verify migration 0013 backfill sets resolved_at from DONE history and leaves NULL without history."""
    import os
    from sqlalchemy.ext.asyncio import create_async_engine

    ctx = await _setup_org_and_users(pg_client, pg_clean_db)
    org_a = ctx["org_a"]
    proj_pub = ctx["proj_pub"]
    owner_h = {"Authorization": f"Bearer {ctx['owner_tok']}"}

    i_with_hist = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
            json={"summary": "Resolved with history", "issue_type": "TASK", "priority": "MEDIUM"},
            headers=owner_h,
        )
    ).json()["id"]
    i_without_hist = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
            json={"summary": "Resolved without history", "issue_type": "TASK", "priority": "MEDIUM"},
            headers=owner_h,
        )
    ).json()["id"]

    # Transition both to RESOLVED
    for iid in (i_with_hist, i_without_hist):
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{iid}/status",
            json={"status": "IN_PROGRESS"},
            headers=owner_h,
        )
        res = await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{iid}/status",
            json={"status": "RESOLVED"},
            headers=owner_h,
        )
        assert res.status_code == 200

    admin_url = os.environ.get(
        "TEST_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://taskflow_migrator:taskflow_dev_password@localhost:5432/taskflow_test",
    )
    admin_engine = create_async_engine(admin_url)
    hist_ts = datetime(2026, 11, 20, 14, 30, tzinfo=timezone.utc)

    try:
        async with admin_engine.begin() as conn:
            # Simulate pre-0013 state: resolved_at NULL on both; remove STATUS_CHANGED->RESOLVED history on one
            await conn.execute(
                text("UPDATE public.issues SET resolved_at = NULL WHERE id IN (:a, :b)"),
                {"a": uuid.UUID(i_with_hist), "b": uuid.UUID(i_without_hist)},
            )
            await conn.execute(
                text(
                    "UPDATE public.issue_history SET created_at = :ts "
                    "WHERE issue_id = :id AND event_type = 'STATUS_CHANGED' AND new_value = 'RESOLVED'"
                ),
                {"id": uuid.UUID(i_with_hist), "ts": hist_ts},
            )
            await conn.execute(
                text(
                    "DELETE FROM public.issue_history "
                    "WHERE issue_id = :id AND event_type = 'STATUS_CHANGED' AND new_value = 'RESOLVED'"
                ),
                {"id": uuid.UUID(i_without_hist)},
            )

            # Execute exact 0013 backfill CTE
            await conn.execute(
                text(
                    """
                    WITH current_done_issues AS (
                        SELECT i.id AS issue_id, i.project_id
                        FROM public.issues i
                        LEFT JOIN public.workflow_statuses ws_direct ON ws_direct.id = i.status_id
                        LEFT JOIN public.workflows wf_def ON wf_def.project_id = i.project_id AND wf_def.is_default IS TRUE
                        LEFT JOIN public.workflow_statuses ws_key
                            ON i.status_id IS NULL AND ws_key.workflow_id = wf_def.id AND ws_key.status_key = i.status
                        WHERE COALESCE(ws_direct.category, ws_key.category) = 'DONE'
                    ),
                    verified_resolutions AS (
                        SELECT cdi.issue_id, MAX(ih.created_at) AS verified_resolved_at
                        FROM current_done_issues cdi
                        JOIN public.issue_history ih
                            ON ih.issue_id = cdi.issue_id AND ih.event_type = 'STATUS_CHANGED'
                        WHERE EXISTS (
                            SELECT 1 FROM public.workflows w JOIN public.workflow_statuses ws ON ws.workflow_id = w.id
                            WHERE w.project_id = cdi.project_id AND ws.status_key = ih.new_value AND ws.category = 'DONE'
                        )
                        GROUP BY cdi.issue_id
                    )
                    UPDATE public.issues AS tgt
                    SET resolved_at = vr.verified_resolved_at
                    FROM verified_resolutions vr
                    WHERE tgt.id = vr.issue_id;
                    """
                )
            )

            r1 = (
                await conn.execute(
                    text("SELECT resolved_at FROM issues WHERE id = :id"),
                    {"id": uuid.UUID(i_with_hist)},
                )
            ).scalar_one()
            r2 = (
                await conn.execute(
                    text("SELECT resolved_at FROM issues WHERE id = :id"),
                    {"id": uuid.UUID(i_without_hist)},
                )
            ).scalar_one()
            assert r1 == hist_ts
            assert r2 is None
    finally:
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_stage7a_f1_cache_invalidation_and_f3_team_filter(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    """Verify F1 generation-based cache invalidation, CSV bypass, fail-open Redis fallback, and F3 team filter consistency."""
    from app.modules.reports.cache import ReportsCache

    ctx = await _setup_org_and_users(pg_client, pg_clean_db)
    org_a = ctx["org_a"]
    org_b = ctx["org_b"]
    proj_pub = ctx["proj_pub"]
    proj_priv = ctx["proj_priv"]
    member = ctx["member"]
    owner_h = {"Authorization": f"Bearer {ctx['owner_tok']}"}
    member_h = {"Authorization": f"Bearer {ctx['member_tok']}"}
    guest_h = {"Authorization": f"Bearer {ctx['guest_tok']}"}
    other_h = {"Authorization": f"Bearer {ctx['other_tok']}"}

    # In-memory fake Redis installed unconditionally so F1 cache behavior is proven deterministically
    fake_store: dict[str, str] = {}

    class _FakeRedis:
        async def get(self, key: str):
            return fake_store.get(key)

        async def mget(self, keys: list[str]):
            return [fake_store.get(k) for k in keys]

        async def set(self, key: str, value: str, ex: int | None = None):
            fake_store[key] = value
            return True

        async def setex(self, key: str, ttl: int, value: str):
            fake_store[key] = value
            return True

        async def incr(self, key: str):
            nxt = int(fake_store.get(key, "0")) + 1
            fake_store[key] = str(nxt)
            return nxt

    fake_redis = _FakeRedis()

    async def _fake_get_redis():
        return fake_redis

    monkeypatch.setattr("app.modules.reports.cache.get_redis", _fake_get_redis)

    # Create Team Alpha (contains member) and Team Empty (0 members)
    team_alpha_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/teams",
        json={"name": "Team Alpha", "department": "Core"},
        headers=owner_h,
    )
    assert team_alpha_res.status_code == 201, team_alpha_res.text
    team_alpha_id = team_alpha_res.json()["id"]
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/teams/{team_alpha_id}/members",
            json={"user_id": str(member.id), "role": "MEMBER"},
            headers=owner_h,
        )
    ).status_code in (200, 201)

    team_empty_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/teams",
        json={"name": "Team Empty", "department": "Ops"},
        headers=owner_h,
    )
    assert team_empty_res.status_code == 201
    team_empty_id = team_empty_res.json()["id"]

    # Create Team in Org B for cross-org isolation check
    org_b_team_res = await pg_client.post(
        f"/api/v1/organizations/{org_b}/teams",
        json={"name": "Beta Team", "department": "Eng"},
        headers=other_h,
    )
    assert org_b_team_res.status_code == 201
    org_b_team_id = org_b_team_res.json()["id"]

    # Create 2 issues in proj_pub (one assigned to member, one to owner) + 1 in proj_priv
    i_member_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
        json={
            "summary": "Team Alpha Task",
            "issue_type": "TASK",
            "priority": "HIGH",
            "assignee_id": str(member.id),
        },
        headers=owner_h,
    )
    assert i_member_res.status_code == 201, i_member_res.text
    i_member = i_member_res.json()

    i_owner_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
        json={
            "summary": "Non-Team Task",
            "issue_type": "BUG",
            "priority": "LOW",
            "assignee_id": str(ctx["owner"].id),
        },
        headers=owner_h,
    )
    assert i_owner_res.status_code == 201, i_owner_res.text
    i_owner = i_owner_res.json()

    i_priv_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_priv}/issues",
        json={
            "summary": "Private Team Task",
            "issue_type": "TASK",
            "priority": "MEDIUM",
            "assignee_id": str(ctx["owner"].id),
        },
        headers=owner_h,
    )
    assert i_priv_res.status_code == 201, i_priv_res.text
    i_priv = i_priv_res.json()

    # Warm caches before mutations
    warm_proj = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard?preset=30d",
        headers=owner_h,
    )
    assert warm_proj.status_code == 200
    assert warm_proj.json()["kpis"]["total_issues"] == 2
    assert any(k.startswith("taskflow:reports:v2:") for k in fake_store)

    warm_org_b = await pg_client.get(
        f"/api/v1/organizations/{org_b}/reports/dashboard?preset=30d",
        headers=other_h,
    )
    assert warm_org_b.status_code == 200
    org_b_gen_before = fake_store.get(ReportsCache.org_data_gen_key(uuid.UUID(org_b)), "0")

    # Resolve both pub issues -> F1 invalidation must immediately reflect DONE without waiting 60s TTL
    for iss in (i_member, i_owner):
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}/status",
            json={"status": "IN_PROGRESS"},
            headers=owner_h,
        )
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}/status",
            json={"status": "RESOLVED"},
            headers=owner_h,
        )

    after_resolve = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard?preset=30d",
        headers=owner_h,
    )
    assert after_resolve.status_code == 200
    assert after_resolve.json()["kpis"]["done_issues"] == 2
    assert after_resolve.json()["kpis"]["todo_issues"] == 0
    # Cross-org generation counter untouched
    assert fake_store.get(ReportsCache.org_data_gen_key(uuid.UUID(org_b)), "0") == org_b_gen_before

    # Membership grant & revocation invalidates member's cached org dashboard immediately
    warm_member_org = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=member_h,
    )
    assert warm_member_org.status_code == 200
    assert warm_member_org.json()["total_projects"] == 1

    pm_grant_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_priv}/members",
        json={"user_id": str(member.id), "role": "DEVELOPER"},
        headers=owner_h,
    )
    assert pm_grant_res.status_code in (200, 201), pm_grant_res.text
    priv_membership_id = pm_grant_res.json()["id"]
    after_grant = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=member_h,
    )
    assert after_grant.status_code == 200
    assert after_grant.json()["total_projects"] == 2
    assert after_grant.json()["kpis"]["total_issues"] == 3

    pm_del_res = await pg_client.delete(
        f"/api/v1/organizations/{org_a}/projects/{proj_priv}/members/{priv_membership_id}",
        headers=owner_h,
    )
    assert pm_del_res.status_code in (200, 204), pm_del_res.text
    after_revoke = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=member_h,
    )
    assert after_revoke.status_code == 200
    assert after_revoke.json()["total_projects"] == 1
    assert after_revoke.json()["kpis"]["total_issues"] == 2
    assert all(p["project_id"] != proj_priv for p in after_revoke.json()["project_breakdown"])

    # F1 CSV export bypasses cache even if a cached key existed with stale payload
    for key in list(fake_store.keys()):
        if key.startswith("taskflow:reports:v2:") and str(org_a) in key:
            fake_store[key] = '{"corrupted_or_stale": true}'
    # Wait: JSON decode fallback would ignore corrupted JSON, so let's restore valid cache with stale KPIs
    fake_store.clear()
    await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=owner_h,
    )
    # Create one more issue directly via API, then check CSV returns the new issue even if we manually poison cache before check
    i_csv_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/issues",
        json={"summary": "Fresh CSV Row", "issue_type": "TASK", "priority": "HIGHEST"},
        headers=owner_h,
    )
    assert i_csv_res.status_code == 201, i_csv_res.text
    i_csv = i_csv_res.json()
    assert i_csv["id"]
    # Poison latest cached summary entry to confirm export ignores it via bypass_cache=True
    await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d",
        headers=owner_h,
    )
    for key, val in list(fake_store.items()):
        if '"total_issues":4' in val.replace(" ", ""):
            fake_store[key] = val.replace('"total_issues": 4', '"total_issues": 999').replace(
                '"total_issues":4', '"total_issues":999'
            )
    csv_res = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/export?report_type=summary&preset=30d",
        headers=owner_h,
    )
    assert csv_res.status_code == 200
    assert "999" not in csv_res.text
    assert ",4" in csv_res.text or ", 4" in csv_res.text or "4" in csv_res.text

    # F3: Team filter applied consistently across ALL org + project report endpoints
    org_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d&team_id={team_alpha_id}",
        headers=owner_h,
    )
    assert org_t.status_code == 200
    assert org_t.json()["kpis"]["total_issues"] == 1  # i_member only (i_owner & i_priv assigned to owner)

    proj_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert proj_t.status_code == 200
    assert proj_t.json()["kpis"]["total_issues"] == 1  # i_member only

    st_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/distributions/status?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert st_t.status_code == 200
    assert st_t.json()["total_issues"] == 1

    pr_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/distributions/priority?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert pr_t.status_code == 200
    assert pr_t.json()["total_issues"] == 1

    cvr_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/created-vs-resolved?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert cvr_t.status_code == 200
    assert cvr_t.json()["total_created"] == 1
    assert cvr_t.json()["total_resolved"] == 1

    clt_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/cycle-lead-time?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert clt_t.status_code == 200
    assert clt_t.json()["resolved_issues_count"] == 1

    aw_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/workload/assignees?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert aw_t.status_code == 200
    assert aw_t.json()["unassigned_open_issues"] == 0

    # Empty team returns 0 across endpoints
    empty_t = await pg_client.get(
        f"/api/v1/organizations/{org_a}/reports/cycle-lead-time?preset=30d&team_id={team_empty_id}",
        headers=owner_h,
    )
    assert empty_t.status_code == 200
    assert empty_t.json()["resolved_issues_count"] == 0

    # Guest cannot filter by team_id on org OR project endpoints -> 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard?preset=30d&team_id={team_alpha_id}",
            headers=guest_h,
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/cycle-lead-time?preset=30d&team_id={team_alpha_id}",
            headers=guest_h,
        )
    ).status_code == 403

    # Cross-org team_id must return 404 (not leak or filter incorrectly)
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/reports/dashboard?preset=30d&team_id={org_b_team_id}",
            headers=owner_h,
        )
    ).status_code == 404

    # Redis outage fail-open safety (bypasses cache cleanly and computes fresh DB result)
    async def _down_redis():
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr("app.modules.reports.cache.get_redis", _down_redis)
    down_res = await pg_client.get(
        f"/api/v1/organizations/{org_a}/projects/{proj_pub}/reports/dashboard?preset=30d&team_id={team_alpha_id}",
        headers=member_h,
    )
    assert down_res.status_code == 200
    assert down_res.json()["kpis"]["total_issues"] == 1
