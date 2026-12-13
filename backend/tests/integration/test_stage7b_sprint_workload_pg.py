from datetime import date, timedelta
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.conftest import create_user_direct


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_stage7b_sprint_analytics_and_workload_pg(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s7b@taskflow.io", full_name="SA 7B", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.s7b@acme.io", full_name="Owner 7B")
    dev = await create_user_direct(pg_clean_db, email="dev.s7b@acme.io", full_name="Dev 7B")
    guest = await create_user_direct(pg_clean_db, email="guest.s7b@client.io", full_name="Guest 7B")

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    owner_h = {"Authorization": f"Bearer {owner_tok}"}

    org_id = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme 7B", "slug": f"acme-7b-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, r in [(dev, "MEMBER"), (guest, "GUEST")]:
        res = await pg_client.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"user_id": str(u.id), "role": r},
            headers=owner_h,
        )
        assert res.status_code == 201, res.text

    dev_tok = await _login(pg_client, dev.email)
    guest_tok = await _login(pg_client, guest.email)
    dev_h = {"Authorization": f"Bearer {dev_tok}"}
    guest_h = {"Authorization": f"Bearer {guest_tok}"}

    proj_id = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "SPR7B", "name": "Sprint 7B", "visibility": "ORGANIZATION"},
            headers=owner_h,
        )
    ).json()["id"]
    await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(dev.id), "role": "DEVELOPER"},
        headers=owner_h,
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": str(guest.id), "role": "GUEST"},
        headers=owner_h,
    )

    # Create a Team containing dev
    team_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/teams",
        json={"name": "Platform Core", "department": "Engineering"},
        headers=owner_h,
    )
    assert team_res.status_code == 201, team_res.text
    team_id = team_res.json()["id"]
    tm_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/teams/{team_id}/members",
        json={"user_id": str(dev.id), "role": "MEMBER"},
        headers=owner_h,
    )
    assert tm_res.status_code in (200, 201), tm_res.text

    # Public Scrum Board + Private Scrum Board
    pub_board = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/boards",
            json={"name": "Main Scrum", "board_type": "SCRUM", "visibility": "PROJECT"},
            headers=owner_h,
        )
    ).json()
    priv_board = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/boards",
            json={"name": "Exec Private Scrum", "board_type": "SCRUM", "visibility": "PRIVATE"},
            headers=owner_h,
        )
    ).json()

    # Create Sprint 1, Sprint 2, Sprint 3 (Planned) on pub_board
    s1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{pub_board['id']}/sprints",
            json={"name": "Sprint 1", "goal": "Core API"},
            headers=owner_h,
        )
    ).json()
    s2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{pub_board['id']}/sprints",
            json={"name": "Sprint 2", "goal": "Hardening"},
            headers=owner_h,
        )
    ).json()
    s3 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{pub_board['id']}/sprints",
            json={"name": "Sprint 3 Planned"},
            headers=owner_h,
        )
    ).json()

    # Issues: A (5 pts, dev), B (3 pts, unassigned), C (8 pts, dev), D (blocker, high prio)
    ia = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={
                "summary": "Issue A Done in S1",
                "issue_type": "STORY",
                "priority": "HIGH",
                "story_points": 5,
                "assignee_id": str(dev.id),
                "sprint_id": s1["id"],
                "original_estimate_minutes": 180,
                "remaining_estimate_minutes": 0,
            },
            headers=owner_h,
        )
    ).json()
    ib = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={
                "summary": "Issue B Rolls S1->S2",
                "issue_type": "TASK",
                "priority": "HIGHEST",
                "story_points": 3,
                "sprint_id": s1["id"],
                "due_date": (date.today() - timedelta(days=1)).isoformat(),
            },
            headers=owner_h,
        )
    ).json()
    ic = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={
                "summary": "Issue C Unestimated Done S2",
                "issue_type": "TASK",
                "priority": "MEDIUM",
                "story_points": 8,
                "assignee_id": str(dev.id),
                "sprint_id": s2["id"],
                "original_estimate_minutes": 240,
            },
            headers=owner_h,
        )
    ).json()
    id_blocker = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={
                "summary": "Blocker Issue",
                "issue_type": "BUG",
                "priority": "HIGH",
                "assignee_id": str(dev.id),
            },
            headers=owner_h,
        )
    ).json()

    # Link blocker -> ib
    link_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/issues/{id_blocker['id']}/links",
        json={"target_issue_id": ib["id"], "link_type": "BLOCKS"},
        headers=owner_h,
    )
    assert link_res.status_code == 201, link_res.text

    today = date.today()
    # Start Sprint 1
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/sprints/{s1['id']}/start",
            json={
                "start_date": (today - timedelta(days=7)).isoformat(),
                "end_date": today.isoformat(),
            },
            headers=owner_h,
        )
    ).status_code == 200

    # Complete Issue A inside Sprint 1
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{ia['id']}/status",
        json={"status": "IN_PROGRESS"},
        headers=owner_h,
    )
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{ia['id']}/status",
        json={"status": "RESOLVED"},
        headers=owner_h,
    )

    # Complete Sprint 1 rolling incomplete Issue B -> Sprint 2
    comp_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/sprints/{s1['id']}/complete",
        json={"incomplete_action": "MOVE_TO_SPRINT", "target_sprint_id": s2["id"]},
        headers=owner_h,
    )
    assert comp_res.status_code == 200, comp_res.text

    # Start Sprint 2 and complete Issue C inside Sprint 2
    assert (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/sprints/{s2['id']}/start",
            json={
                "start_date": today.isoformat(),
                "end_date": (today + timedelta(days=14)).isoformat(),
            },
            headers=owner_h,
        )
    ).status_code == 200
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{ic['id']}/status",
        json={"status": "IN_PROGRESS"},
        headers=owner_h,
    )
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{ic['id']}/status",
        json={"status": "RESOLVED"},
        headers=owner_h,
    )

    # Create private sprint on priv_board to verify permission enforcement
    priv_s = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{priv_board['id']}/sprints",
            json={"name": "Private Sprint"},
            headers=owner_h,
        )
    ).json()

    # 1. Sprint Velocity Report (no double counting across rollover!)
    vel_res = await pg_client.get(
        f"/api/v1/organizations/{org_id}/boards/{pub_board['id']}/reports/velocity",
        headers=dev_h,
    )
    assert vel_res.status_code == 200, vel_res.text
    vel = vel_res.json()
    assert vel["completed_sprints_count"] == 1
    assert vel["average_velocity_points"] == 5.0
    assert len(vel["items"]) == 2
    assert vel["items"][0]["sprint_name"] == "Sprint 1"
    assert vel["items"][0]["committed_points"] == 8.0
    assert vel["items"][0]["completed_points"] == 5.0
    assert vel["items"][1]["sprint_name"] == "Sprint 2"
    assert vel["items"][1]["committed_points"] == 11.0  # 3 (B) + 8 (C)
    assert vel["items"][1]["completed_points"] == 8.0

    # 2. Sprint Burndown (Sprint 1 completed & Sprint 3 planned never fabricated)
    bd1 = await pg_client.get(
        f"/api/v1/organizations/{org_id}/sprints/{s1['id']}/reports/burndown",
        headers=dev_h,
    )
    assert bd1.status_code == 200, bd1.text
    bd1_j = bd1.json()
    assert bd1_j["is_started"] is True
    assert bd1_j["initial_points"] == 8.0
    assert bd1_j["remaining_points"] == 3.0
    assert len(bd1_j["series"]) >= 1

    bd3 = await pg_client.get(
        f"/api/v1/organizations/{org_id}/sprints/{s3['id']}/reports/burndown",
        headers=dev_h,
    )
    assert bd3.status_code == 200
    assert bd3.json()["is_started"] is False
    assert bd3.json()["series"] == []

    # 3. Sprint Progress (Sprint 2 shows 1 blocked issue & breakdown)
    prog2 = await pg_client.get(
        f"/api/v1/organizations/{org_id}/sprints/{s2['id']}/reports/progress",
        headers=dev_h,
    )
    assert prog2.status_code == 200, prog2.text
    p2j = prog2.json()
    assert p2j["total_issues"] == 2
    assert p2j["done_issues"] == 1
    assert p2j["blocked_issues"] == 1
    assert p2j["remaining_story_points"] == 3.0

    # 4. Private Board Denial for non-member developer
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/boards/{priv_board['id']}/reports/velocity",
            headers=dev_h,
        )
    ).status_code == 403
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/sprints/{priv_s['id']}/reports/burndown",
            headers=dev_h,
        )
    ).status_code == 403

    # 5. Team Workload (Member/Dev allowed, Guest denied 403)
    tw_res = await pg_client.get(
        f"/api/v1/organizations/{org_id}/reports/workload/teams?preset=30d",
        headers=dev_h,
    )
    assert tw_res.status_code == 200, tw_res.text
    tw_j = tw_res.json()
    assert tw_j["org_distinct_open_issues"] == 2  # id_blocker + ib
    assert tw_j["items"][0]["team_name"] == "Platform Core"
    assert tw_j["items"][0]["open_issues"] == 1  # id_blocker assigned to dev
    assert tw_j["items"][0]["done_in_range_issues"] == 2  # ia & ic resolved by dev

    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/reports/workload/teams",
            headers=guest_h,
        )
    ).status_code == 403

    # 6. Assignee Workload (Developer sees emails + team filter; Guest on assigned project gets masked emails and team filter 403)
    aw_dev = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/reports/workload/assignees?preset=30d",
        headers=dev_h,
    )
    assert aw_dev.status_code == 200, aw_dev.text
    assert aw_dev.json()["unassigned_open_issues"] == 1
    assert any(item["email"] == dev.email for item in aw_dev.json()["items"])

    aw_guest = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/reports/workload/assignees?preset=30d",
        headers=guest_h,
    )
    assert aw_guest.status_code == 200
    assert all(item["email"] is None for item in aw_guest.json()["items"])

    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/reports/workload/assignees?team_id={team_id}",
            headers=guest_h,
        )
    ).status_code == 403

    # 7. Velocity & Team Workload CSV export
    csv_vel = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/reports/export?report_type=sprint_velocity&board_id={pub_board['id']}",
        headers=dev_h,
    )
    assert csv_vel.status_code == 200
    assert "Sprint 1" in csv_vel.text
    assert "Sprint 2" in csv_vel.text

    # 8. F1 Sprint & Team cache invalidation check
    # Verify completing Sprint 2 immediately updates cached velocity without stale TTL read
    vel_before = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/boards/{pub_board['id']}/reports/velocity",
            headers=dev_h,
        )
    ).json()
    assert vel_before["completed_sprints_count"] == 1

    comp2 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/sprints/{s2['id']}/complete",
        json={"incomplete_action": "BACKLOG"},
        headers=owner_h,
    )
    assert comp2.status_code == 200, comp2.text

    vel_after = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/boards/{pub_board['id']}/reports/velocity",
            headers=dev_h,
        )
    ).json()
    assert vel_after["completed_sprints_count"] == 2
