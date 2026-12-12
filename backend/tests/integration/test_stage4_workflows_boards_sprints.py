import asyncio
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


async def _setup_project(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(pg_clean_db, email="sa.s4@taskflow.io", full_name="SA S4", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="owner.s4@acme.io", full_name="Owner S4")
    lead = await create_user_direct(pg_clean_db, email="lead.s4@acme.io", full_name="Lead S4")
    dev = await create_user_direct(pg_clean_db, email="dev.s4@acme.io", full_name="Dev S4")
    viewer = await create_user_direct(pg_clean_db, email="viewer.s4@acme.io", full_name="Viewer S4")

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    lead_tok = await _login(pg_client, lead.email)
    dev_tok = await _login(pg_client, dev.email)
    viewer_tok = await _login(pg_client, viewer.email)

    org_res = await pg_client.post(
        "/api/v1/organizations",
        json={"name": "Acme Stage4", "slug": f"acme-s4-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
        headers={"Authorization": f"Bearer {sa_tok}"},
    )
    assert org_res.status_code == 201, org_res.text
    org_id = org_res.json()["id"]

    for u in [lead, dev, viewer]:
        r = await pg_client.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"user_id": str(u.id), "role": "MEMBER"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r.status_code == 201, r.text

    proj_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={
            "key": "AGL",
            "name": "Agile Core",
            "lead_id": str(lead.id),
            "category": "SOFTWARE",
            "visibility": "PRIVATE",
        },
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert proj_res.status_code == 201, proj_res.text
    project_id = proj_res.json()["id"]

    for u, role in [(dev, "DEVELOPER"), (viewer, "VIEWER")]:
        pm = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/members",
            json={"user_id": str(u.id), "role": role},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert pm.status_code == 201, pm.text

    return {
        "org_id": org_id,
        "project_id": project_id,
        "owner": (owner, owner_tok),
        "lead": (lead, lead_tok),
        "dev": (dev, dev_tok),
        "viewer": (viewer, viewer_tok),
    }


@pytest.mark.asyncio
async def test_workflow_engine_rules_roles_conditions_and_bypass_protection(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_project(pg_client, pg_clean_db)
    org_id, project_id = ctx["org_id"], ctx["project_id"]
    owner, owner_tok = ctx["owner"]
    lead, lead_tok = ctx["lead"]
    dev, dev_tok = ctx["dev"]

    # Default workflow auto-created with project
    wfs = await pg_client.get(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflows",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert wfs.status_code == 200
    assert len(wfs.json()) == 1

    # Create custom strict workflow
    wf_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflows",
        json={
            "name": "Engineering Gate Workflow",
            "is_default": True,
            "statuses": [
                {"name": "Backlog", "status_key": "BACKLOG", "category": "TO_DO", "is_initial": True, "position": 0},
                {"name": "Building", "status_key": "BUILDING", "category": "IN_PROGRESS", "position": 1},
                {"name": "QA Gate", "status_key": "QA_GATE", "category": "IN_PROGRESS", "position": 2},
                {"name": "Shipped", "status_key": "SHIPPED", "category": "DONE", "position": 3},
            ],
        },
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert wf_res.status_code == 201, wf_res.text
    wf = wf_res.json()
    st_by_key = {s["status_key"]: s for s in wf["statuses"]}

    # Only Lead/Admin can transition BACKLOG -> BUILDING if we restrict role, and require assignee for QA_GATE, and lead+unblocked for SHIPPED
    t1 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflows/{wf['id']}/transitions",
        json={
            "name": "Start Build",
            "from_status_id": st_by_key["BACKLOG"]["id"],
            "to_status_id": st_by_key["BUILDING"]["id"],
            "allowed_roles": ["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"],
            "conditions": {"only_assignee": True},
            "validation_message": "Assign the issue to yourself before starting build.",
        },
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert t1.status_code == 201, t1.text

    t2 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflows/{wf['id']}/transitions",
        json={
            "name": "Send to QA",
            "from_status_id": st_by_key["BUILDING"]["id"],
            "to_status_id": st_by_key["QA_GATE"]["id"],
            "allowed_roles": ["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"],
            "required_fields": ["description"],
            "conditions": {"require_unblocked": True},
            "validation_message": "Needs description and zero active blockers.",
        },
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert t2.status_code == 201, t2.text

    t3 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflows/{wf['id']}/transitions",
        json={
            "name": "Approve Ship",
            "from_status_id": st_by_key["QA_GATE"]["id"],
            "to_status_id": st_by_key["SHIPPED"]["id"],
            "allowed_roles": ["PROJECT_ADMIN", "PROJECT_LEAD"],
        },
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert t3.status_code == 201, t3.text

    # Developer cannot modify workflow
    denied_wf = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflows",
        json={"name": "Rogue Flow"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert denied_wf.status_code == 403

    # Create two issues (initial status = BACKLOG)
    blocker = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/issues",
            json={"summary": "Database schema ready", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    feature = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/issues",
            json={"summary": "Checkout service", "issue_type": "STORY", "assignee_id": str(lead.id)},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    assert feature["status"] == "BACKLOG"
    assert feature["status_category"] == "TO_DO"

    # Attempt direct bypass BACKLOG -> SHIPPED via PATCH /issues/{id} -> 422 rejected
    bypass = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}",
        json={"status": "SHIPPED"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert bypass.status_code == 422
    assert bypass.json()["error"]["code"] == "workflow_transition_denied"

    # only_assignee guard rejects dev (currently assigned to lead)
    only_assignee_err = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/status",
        json={"status": "BUILDING"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert only_assignee_err.status_code == 422
    assert "Assign the issue to yourself" in only_assignee_err.json()["error"]["message"]

    # Assign to dev -> now transition BACKLOG -> BUILDING succeeds
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/assignee",
        json={"assignee_id": str(dev.id)},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    ok_build = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/status",
        json={"status": "BUILDING"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert ok_build.status_code == 200
    assert ok_build.json()["status"] == "BUILDING"

    # Link blocker BLOCKS feature -> require_unblocked + required description reject transition
    link_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/issues/{blocker['id']}/links",
        json={"target_issue_id": feature["id"], "link_type": "BLOCKS"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert link_res.status_code == 201
    blocked_err = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/status",
        json={"status": "QA_GATE"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert blocked_err.status_code == 422

    # Unlink blocker & add description -> QA_GATE succeeds
    await pg_client.delete(
        f"/api/v1/organizations/{org_id}/issues/{blocker['id']}/links/{link_res.json()['id']}",
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}",
        json={"description": "All endpoints verified"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    ok_qa = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/status",
        json={"status": "QA_GATE"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert ok_qa.status_code == 200

    # Available transitions for dev shows Approve Ship as allowed=False (role mismatch)
    avail_dev = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/issues/{feature['id']}/transitions",
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    assert len(avail_dev) == 1
    assert avail_dev[0]["allowed"] is False

    # Developer trying Approve Ship gets 403
    role_denied = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/status",
        json={"status": "SHIPPED"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert role_denied.status_code == 403

    # Lead approves ship -> 200
    ok_ship = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{feature['id']}/status",
        json={"status": "SHIPPED"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert ok_ship.status_code == 200
    assert ok_ship.json()["status_category"] == "DONE"


@pytest.mark.asyncio
async def test_kanban_board_wip_soft_warnings_fractional_ranking_and_optimistic_lock(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_project(pg_client, pg_clean_db)
    org_id, project_id = ctx["org_id"], ctx["project_id"]
    _owner, owner_tok = ctx["owner"]
    _dev, dev_tok = ctx["dev"]

    boards = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/boards",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    board = boards[0]
    cols_by_name = {c["name"]: c for c in board["columns"]}
    in_prog_col = cols_by_name["In Progress"]
    todo_col = cols_by_name["To Do"]

    # Set soft WIP limit = 1 on In Progress
    upd_col = await pg_client.patch(
        f"/api/v1/organizations/{org_id}/boards/{board['id']}/columns/{in_prog_col['id']}",
        json={"wip_limit": 1},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert upd_col.status_code == 200
    assert upd_col.json()["wip_limit"] == 1

    issues = []
    for idx in range(3):
        ir = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/issues",
            json={"summary": f"Kanban card {idx+1}", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
        assert ir.status_code == 201
        issues.append(ir.json())

    # Move issue 1 & issue 2 into In Progress (exceeds WIP=1 -> MUST SUCCEED with soft warning!)
    m1 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/boards/{board['id']}/move-issue",
        json={"issue_id": issues[0]["id"], "target_column_id": in_prog_col["id"]},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert m1.status_code == 200, m1.text
    assert m1.json()["warnings"] == []

    m2 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/boards/{board['id']}/move-issue",
        json={"issue_id": issues[1]["id"], "target_column_id": in_prog_col["id"]},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert m2.status_code == 200, m2.text
    warns = m2.json()["warnings"]
    assert len(warns) == 1
    assert warns[0]["code"] == "WIP_LIMIT_EXCEEDED"
    assert warns[0]["current_count"] == 2
    assert warns[0]["wip_limit"] == 1

    # Move issue 3 BETWEEN issue 1 and issue 2 using after_issue_id & before_issue_id
    m3 = await pg_client.post(
        f"/api/v1/organizations/{org_id}/boards/{board['id']}/move-issue",
        json={
            "issue_id": issues[2]["id"],
            "target_column_id": in_prog_col["id"],
            "after_issue_id": issues[0]["id"],
            "before_issue_id": issues[1]["id"],
        },
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert m3.status_code == 200
    assert m3.json()["warnings"][0]["current_count"] == 3

    # Verify persistent board view order: [issue 0, issue 2, issue 1]
    view = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/boards/{board['id']}/view",
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    col_view = next(c for c in view["columns"] if c["column"]["id"] == in_prog_col["id"])
    assert [i["id"] for i in col_view["issues"]] == [issues[0]["id"], issues[2]["id"], issues[1]["id"]]
    assert col_view["wip_exceeded"] is True

    # Optimistic concurrency conflict check (stale expected_version rejected with 409)
    stale_move = await pg_client.post(
        f"/api/v1/organizations/{org_id}/boards/{board['id']}/move-issue",
        json={
            "issue_id": issues[0]["id"],
            "target_column_id": todo_col["id"],
            "expected_version": 1,  # issue 0 already incremented to version 2
        },
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    assert stale_move.status_code == 409
    assert stale_move.json()["error"]["code"] == "issue_version_conflict"


@pytest.mark.asyncio
async def test_scrum_sprints_backlog_rollover_and_concurrent_active_sprint_enforcement(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_project(pg_client, pg_clean_db)
    org_id, project_id = ctx["org_id"], ctx["project_id"]
    _owner, owner_tok = ctx["owner"]
    _lead, lead_tok = ctx["lead"]
    _dev, dev_tok = ctx["dev"]

    # Create two Scrum boards to confirm independent active sprints across boards AND max-1 per board
    sb1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/boards",
            json={"name": "Scrum Alpha", "board_type": "SCRUM"},
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).json()
    sb2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/boards",
            json={"name": "Scrum Beta", "board_type": "SCRUM"},
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).json()

    # Create two sprints on sb1 and one on sb2
    sp1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{sb1['id']}/sprints",
            json={"name": "Sprint 1", "goal": "Ship core board"},
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).json()
    sp2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{sb1['id']}/sprints",
            json={"name": "Sprint 2", "goal": "Polish UX"},
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).json()
    sp_beta = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/boards/{sb2['id']}/sprints",
            json={"name": "Beta Sprint 1"},
            headers={"Authorization": f"Bearer {lead_tok}"},
        )
    ).json()

    # Create backlog stories with story points
    st_done = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/issues",
            json={"summary": "Finished story", "issue_type": "STORY", "story_points": 5.0},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    st_inc = (
        await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/issues",
            json={"summary": "Carryover story", "issue_type": "STORY", "story_points": 3.0},
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()

    # Allocate both stories into Sprint 1
    alloc = await pg_client.post(
        f"/api/v1/organizations/{org_id}/boards/{sb1['id']}/sprints/allocate",
        json={"sprint_id": sp1["id"], "issue_ids": [st_done["id"], st_inc["id"]]},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert alloc.status_code == 200
    assert alloc.json()["updated"] == 2

    # Concurrent activation of sp1 and sp2 on the SAME Scrum board sb1 -> strictly ONE 200 and ONE 409!
    today = date.today().isoformat()
    end_d = (date.today() + timedelta(days=14)).isoformat()
    res_a, res_b = await asyncio.gather(
        pg_client.post(
            f"/api/v1/organizations/{org_id}/sprints/{sp1['id']}/start",
            json={"start_date": today, "end_date": end_d},
            headers={"Authorization": f"Bearer {lead_tok}"},
        ),
        pg_client.post(
            f"/api/v1/organizations/{org_id}/sprints/{sp2['id']}/start",
            json={"start_date": today, "end_date": end_d},
            headers={"Authorization": f"Bearer {lead_tok}"},
        ),
    )
    statuses = sorted([res_a.status_code, res_b.status_code])
    assert statuses == [200, 409], f"Expected [200, 409], got {(res_a.status_code, res_a.text, res_b.status_code, res_b.text)}"

    active_sprint = res_a.json() if res_a.status_code == 200 else res_b.json()
    other_sprint = sp2 if active_sprint["id"] == sp1["id"] else sp1

    # Different Scrum board sb2 CAN start its own active sprint simultaneously -> 200
    beta_start = await pg_client.post(
        f"/api/v1/organizations/{org_id}/sprints/{sp_beta['id']}/start",
        json={},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert beta_start.status_code == 200

    # Re-allocate stories cleanly into active_sprint if needed
    await pg_client.post(
        f"/api/v1/organizations/{org_id}/boards/{sb1['id']}/sprints/allocate",
        json={"sprint_id": active_sprint["id"], "issue_ids": [st_done["id"], st_inc["id"]]},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )

    # Complete st_done via valid workflow path OPEN -> IN_PROGRESS -> RESOLVED
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{st_done['id']}/status",
        json={"status": "IN_PROGRESS"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )
    await pg_client.patch(
        f"/api/v1/organizations/{org_id}/issues/{st_done['id']}/status",
        json={"status": "RESOLVED"},
        headers={"Authorization": f"Bearer {dev_tok}"},
    )

    # Complete active_sprint moving incomplete issue into other_sprint (planned)
    comp = await pg_client.post(
        f"/api/v1/organizations/{org_id}/sprints/{active_sprint['id']}/complete",
        json={"incomplete_action": "MOVE_TO_SPRINT", "target_sprint_id": other_sprint["id"]},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert comp.status_code == 200, comp.text
    comp_data = comp.json()
    assert comp_data["moved_incomplete_count"] == 1
    assert comp_data["moved_to_sprint_id"] == other_sprint["id"]
    assert comp_data["statistics"]["completed_story_points"] == 5.0
    assert comp_data["statistics"]["remaining_story_points"] == 3.0

    # Confirm carryover story is now in other_sprint & statistics persisted cleanly
    carryover_after = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/issues/{st_inc['id']}",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    assert carryover_after["sprint_id"] == other_sprint["id"]

    # Backlog endpoint shows active/planned sprints + completed sprint history
    backlog = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/boards/{sb1['id']}/backlog",
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    assert len(backlog["completed_sprints"]) == 1
    assert backlog["completed_sprints"][0]["id"] == active_sprint["id"]

    # Cancel other_sprint moves carryover issue safely back to Backlog
    canc = await pg_client.post(
        f"/api/v1/organizations/{org_id}/sprints/{other_sprint['id']}/cancel",
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert canc.status_code == 200
    backlog_after_cancel = (
        await pg_client.get(
            f"/api/v1/organizations/{org_id}/boards/{sb1['id']}/backlog",
            headers={"Authorization": f"Bearer {dev_tok}"},
        )
    ).json()
    assert any(i["id"] == st_inc["id"] for i in backlog_after_cancel["backlog_issues"])
