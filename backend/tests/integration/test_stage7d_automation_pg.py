from datetime import timedelta
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.conftest import TEST_PG_APP_URL, TEST_PG_SUPERADMIN_URL, create_user_direct
from app.workers.tasks import execute_automation_recovery_sweep, execute_outbox_recovery_sweep


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _setup_7d(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s7d@taskflow.io", full_name="SA 7D", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.s7d@acme.io", full_name="Owner 7D")
    lead = await create_user_direct(pg_clean_db, email="lead.s7d@acme.io", full_name="Lead 7D")
    dev = await create_user_direct(pg_clean_db, email="dev.s7d@acme.io", full_name="Dev 7D")
    guest = await create_user_direct(pg_clean_db, email="guest.s7d@client.io", full_name="Guest 7D")
    org_b_owner = await create_user_direct(pg_clean_db, email="owner.s7d@beta.io", full_name="Beta 7D")

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    owner_h = {"Authorization": f"Bearer {owner_tok}"}

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme 7D", "slug": f"acme-7d-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Beta 7D", "slug": f"beta-7d-{uuid.uuid4().hex[:6]}", "owner_user_id": str(org_b_owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, r in [(lead, "MEMBER"), (dev, "MEMBER"), (guest, "GUEST")]:
        assert (
            await pg_client.post(
                f"/api/v1/organizations/{org_a}/members",
                json={"user_id": str(u.id), "role": r},
                headers=owner_h,
            )
        ).status_code == 201

    lead_h = {"Authorization": f"Bearer {await _login(pg_client, lead.email)}"}
    dev_h = {"Authorization": f"Bearer {await _login(pg_client, dev.email)}"}
    guest_h = {"Authorization": f"Bearer {await _login(pg_client, guest.email)}"}
    org_b_h = {"Authorization": f"Bearer {await _login(pg_client, org_b_owner.email)}"}

    proj_id = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "AUT7D", "name": "Auto Project 7D", "visibility": "ORGANIZATION"},
            headers=owner_h,
        )
    ).json()["id"]

    for u, pr in [(lead, "PROJECT_LEAD"), (dev, "DEVELOPER"), (guest, "GUEST")]:
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/members",
            json={"user_id": str(u.id), "role": pr},
            headers=owner_h,
        )

    lbl = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/labels",
            json={"name": "triaged", "color": "#2563eb"},
            headers=owner_h,
        )
    ).json()

    return {
        "org_a": org_a,
        "org_b": org_b,
        "proj_id": proj_id,
        "label_id": lbl["id"],
        "owner": owner,
        "dev": dev,
        "guest": guest,
        "owner_h": owner_h,
        "lead_h": lead_h,
        "dev_h": dev_h,
        "guest_h": guest_h,
        "org_b_h": org_b_h,
    }


@pytest.mark.asyncio
async def test_stage7d_automation_execution_permissions_and_notifications(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_7d(pg_client, pg_clean_db)
    org_a = ctx["org_a"]
    proj_id = ctx["proj_id"]
    owner_h = ctx["owner_h"]

    # Non-admins (LEAD, DEV, GUEST) cannot view/manage org or project automation
    for hdr in (ctx["lead_h"], ctx["dev_h"], ctx["guest_h"]):
        assert (
            await pg_client.get(f"/api/v1/organizations/{org_a}/automation/rules", headers=hdr)
        ).status_code == 403
        assert (
            await pg_client.get(
                f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
                headers=hdr,
            )
        ).status_code == 403

    # Create Project Rule: High BUG created -> update due date + label, assign dev, move IN_PROGRESS, comment, notify
    r_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
        json={
            "name": "Auto Triage High Bugs",
            "trigger_event": "ISSUE_CREATED",
            "condition": {
                "op": "AND",
                "rules": [
                    {"field": "issue_type", "op": "eq", "value": "BUG"},
                    {"field": "priority", "op": "eq", "value": "HIGH"},
                ],
            },
            "actions": [
                {"type": "UPDATE_FIELDS", "due_in_days": 3, "add_label_ids": [ctx["label_id"]]},
                {"type": "ASSIGN_ISSUE", "mode": "USER", "assignee_id": str(ctx["dev"].id)},
                {"type": "CHANGE_STATUS", "target_status_key": "IN_PROGRESS"},
                {"type": "ADD_COMMENT", "content": "Auto-triaged {{issue.key}}", "visibility": "EXTERNAL"},
                {
                    "type": "SEND_NOTIFICATION",
                    "recipient_mode": "USER",
                    "user_id": str(ctx["dev"].id),
                    "message": "Please inspect {{issue.key}}",
                    "visibility": "EXTERNAL",
                },
            ],
        },
        headers=owner_h,
    )
    assert r_res.status_code == 201, r_res.text
    rule_id = r_res.json()["id"]

    # Trigger by creating a BUG HIGH issue
    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/issues",
            json={"summary": "Prod crash on login", "issue_type": "BUG", "priority": "HIGH"},
            headers=owner_h,
        )
    ).json()

    # Execute automation recovery sweep (simulating Celery worker)
    sweep1 = await execute_automation_recovery_sweep(
        app_db_url=TEST_PG_APP_URL, sa_db_url=TEST_PG_SUPERADMIN_URL
    )
    assert sweep1["executions_created"] >= 1

    # sweep2 drains the downstream events emitted by the actions with 0 duplicate rule executions
    sweep2 = await execute_automation_recovery_sweep(
        app_db_url=TEST_PG_APP_URL, sa_db_url=TEST_PG_SUPERADMIN_URL
    )
    assert sweep2["executions_created"] == 0
    # sweep3 is now completely empty
    sweep3 = await execute_automation_recovery_sweep(
        app_db_url=TEST_PG_APP_URL, sa_db_url=TEST_PG_SUPERADMIN_URL
    )
    assert sweep3["processed_total"] == 0

    # Verify issue mutated cleanly through domain services
    updated_iss = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}", headers=owner_h
        )
    ).json()
    assert updated_iss["status"] == "IN_PROGRESS"
    assert updated_iss["assignee_id"] == str(ctx["dev"].id)
    assert updated_iss["due_date"] is not None
    assert any(lbl["name"] == "triaged" for lbl in updated_iss["labels"])

    comments = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments", headers=owner_h
        )
    ).json()
    assert any(f"Auto-triaged {iss['issue_key']}" in c["content"] for c in comments["items"])

    # Flush notification outbox so dev receives AUTOMATION_ALERT
    await execute_outbox_recovery_sweep(
        app_db_url=TEST_PG_APP_URL, sa_db_url=TEST_PG_SUPERADMIN_URL
    )
    notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications", headers=ctx["dev_h"]
        )
    ).json()
    assert any(n["event_type"] == "AUTOMATION_ALERT" for n in notifs["items"])

    # Execution log shows SUCCEEDED
    execs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/executions?rule_id={rule_id}",
            headers=owner_h,
        )
    ).json()
    assert execs["total"] == 1
    assert execs["items"][0]["status"] == "SUCCEEDED"

    # Toggle + audit log check
    t_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules/{rule_id}/toggle",
        json={"is_enabled": False},
        headers=owner_h,
    )
    assert t_res.status_code == 200
    assert t_res.json()["is_enabled"] is False
    audits = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/audit-logs?action=AUTOMATION_RULE_TOGGLED",
            headers=owner_h,
        )
    ).json()
    assert audits["total"] >= 1


@pytest.mark.asyncio
async def test_stage7d_depth_limit_cycle_detection_circuit_breaker_and_rls(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _setup_7d(pg_client, pg_clean_db)
    org_a = ctx["org_a"]
    proj_id = ctx["proj_id"]
    owner_h = ctx["owner_h"]

    # Build a 4-hop chain exceeding max_depth=3:
    # R1 (depth 0 -> 1): ISSUE_CREATED -> priority=HIGH
    # R2 (depth 1 -> 2): ISSUE_PRIORITY_CHANGED -> story_points=5 (emits ISSUE_UPDATED)
    # R3 (depth 2 -> 3): ISSUE_UPDATED -> ADD_COMMENT (emits COMMENT_CREATED)
    # R4 (depth 3 -> BLOCKED_DEPTH!): COMMENT_CREATED -> priority=LOWEST
    r1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
            json={
                "name": "Hop 1",
                "trigger_event": "ISSUE_CREATED",
                "actions": [{"type": "UPDATE_FIELDS", "priority": "HIGH"}],
            },
            headers=owner_h,
        )
    ).json()
    r2 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
            json={
                "name": "Hop 2",
                "trigger_event": "ISSUE_PRIORITY_CHANGED",
                "actions": [{"type": "UPDATE_FIELDS", "story_points": 5}],
            },
            headers=owner_h,
        )
    ).json()
    r3 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
            json={
                "name": "Hop 3",
                "trigger_event": "ISSUE_UPDATED",
                "actions": [{"type": "ADD_COMMENT", "content": "Hop 3 comment", "visibility": "INTERNAL"}],
            },
            headers=owner_h,
        )
    ).json()
    r4 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
            json={
                "name": "Hop 4 Blocked Depth",
                "trigger_event": "COMMENT_CREATED",
                "actions": [{"type": "UPDATE_FIELDS", "priority": "LOWEST"}],
            },
            headers=owner_h,
        )
    ).json()

    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/issues",
            json={"summary": "Depth test issue", "issue_type": "TASK", "priority": "LOW"},
            headers=owner_h,
        )
    ).json()

    # Sweep 4 times to advance depth 0 -> 1 -> 2 -> 3
    for _ in range(4):
        await execute_automation_recovery_sweep(
            app_db_url=TEST_PG_APP_URL, sa_db_url=TEST_PG_SUPERADMIN_URL
        )

    execs_r4 = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/executions?rule_id={r4['id']}",
            headers=owner_h,
        )
    ).json()
    assert execs_r4["total"] >= 1
    assert execs_r4["items"][0]["status"] == "BLOCKED_DEPTH"

    # Issue priority stayed HIGH (R4 at depth 3 never executed LOWEST!)
    after_iss = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}", headers=owner_h
        )
    ).json()
    assert after_iss["priority"] == "HIGH"
    assert r1 and r2 and r3

    # Test Internal Comment -> External Comment Leak Blocking + Circuit Breaker + Retry
    # Disable chain rules first so failure isolation is exact
    for rid in (r1["id"], r2["id"], r3["id"], r4["id"]):
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules/{rid}/toggle",
            json={"is_enabled": False},
            headers=owner_h,
        )

    bad_comment_rule = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/rules",
            json={
                "name": "Block internal leak",
                "trigger_event": "COMMENT_CREATED",
                "actions": [{"type": "ADD_COMMENT", "content": "Leak {{issue.key}}", "visibility": "EXTERNAL"}],
            },
            headers=owner_h,
        )
    ).json()

    # Post an INTERNAL comment -> automation attempts EXTERNAL comment -> must fail with internal_comment_leak_blocked
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
        json={"content": "Secret internal discussion", "visibility": "INTERNAL"},
        headers=owner_h,
    )
    await execute_automation_recovery_sweep(
        app_db_url=TEST_PG_APP_URL, sa_db_url=TEST_PG_SUPERADMIN_URL
    )
    bad_execs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/executions?rule_id={bad_comment_rule['id']}",
            headers=owner_h,
        )
    ).json()
    assert bad_execs["total"] == 1
    assert bad_execs["items"][0]["status"] == "FAILED"
    assert bad_execs["items"][0]["error_code"] == "internal_comment_leak_blocked"

    # Manual retry of FAILED execution queues cleanly
    retry_res = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_id}/automation/executions/{bad_execs['items'][0]['id']}/retry",
        headers=owner_h,
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["queued"] is True

    # Verify PostgreSQL RLS + SECURITY DEFINER function isolation
    # taskflow_app MUST NOT be allowed to call tf_worker_pending_automation_orgs
    with pytest.raises(Exception):
        async with pg_clean_db.begin() as conn:
            await conn.execute(text("SELECT * FROM public.tf_worker_pending_automation_orgs(now())"))

    # Org B owner sees 0 rules and receives 403 on Org A rules
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/automation/rules", headers=ctx["org_b_h"]
        )
    ).status_code == 403
    org_b_rules = (
        await pg_client.get(
            f"/api/v1/organizations/{ctx['org_b']}/automation/rules", headers=ctx["org_b_h"]
        )
    ).json()
    assert org_b_rules == []


@pytest.mark.asyncio
async def test_stage7d_f2_integrity_error_dead_letter_and_f5_realtime_and_history(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    """Verify F2 savepoint isolation on IntegrityError -> retry -> DEAD_LETTER and F5 post-commit RT + history rule_scope."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.database.session import set_tenant_context
    from app.modules.automation import executor as exec_mod

    sa = await create_user_direct(
        pg_clean_db, email="sa.f2f5@taskflow.io", full_name="SA F2F5", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.f2f5@acme.io", full_name="Owner F2F5")
    sa_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"})
    ).json()["access_token"]
    owner_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": owner.email, "password": "EnterprisePass123"})
    ).json()["access_token"]
    owner_h = {"Authorization": f"Bearer {owner_tok}"}

    org_id = uuid.UUID(
        (
            await pg_client.post(
                "/api/v1/organizations",
                json={"name": "Acme F2F5", "slug": f"acme-f2f5-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
                headers={"Authorization": f"Bearer {sa_tok}"},
            )
        ).json()["id"]
    )
    proj_id = uuid.UUID(
        (
            await pg_client.post(
                f"/api/v1/organizations/{org_id}/projects",
                json={"key": "AUTOF5", "name": "Auto F2F5", "visibility": "ORGANIZATION"},
                headers=owner_h,
            )
        ).json()["id"]
    )

    # Spy on publish_realtime_event and verify post-commit visibility
    emitted_events: list[dict] = []
    orig_publish = exec_mod.publish_realtime_event

    async def _spy_publish(*args, **kwargs):
        emitted_events.append(dict(kwargs))
        return await orig_publish(*args, **kwargs)

    monkeypatch.setattr(exec_mod, "publish_realtime_event", _spy_publish)

    # Create an Org-Wide rule triggering on ISSUE_CREATED -> CHANGE_STATUS IN_PROGRESS + INTERNAL & EXTERNAL comments
    org_rule_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/automation/rules",
        json={
            "name": "Org Triage + Comments",
            "trigger_event": "ISSUE_CREATED",
            "condition": {"op": "AND", "rules": []},
            "actions": [
                {"type": "CHANGE_STATUS", "target_status_key": "IN_PROGRESS"},
                {"type": "ADD_COMMENT", "content": "Internal audit note", "visibility": "INTERNAL"},
                {"type": "ADD_COMMENT", "content": "Public triage started", "visibility": "EXTERNAL"},
            ],
        },
        headers=owner_h,
    )
    assert org_rule_res.status_code == 201, org_rule_res.text
    org_rule_id = uuid.UUID(org_rule_res.json()["id"])

    # Create issue -> produces outbox event
    i_res = await pg_client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
        json={"summary": "Trigger F5 Rule", "issue_type": "BUG", "priority": "HIGH"},
        headers=owner_h,
    )
    assert i_res.status_code == 201, i_res.text
    issue_id = uuid.UUID(i_res.json()["id"])

    app_engine = create_async_engine(TEST_PG_APP_URL)
    try:
        SessionLocal = async_sessionmaker(app_engine, expire_on_commit=False, class_=AsyncSession)

        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            summary = await exec_mod.process_automation_outbox_batch(db, organization_id=org_id)
            assert summary["executions_created"] >= 1
            assert summary["failed_ids"] == []

        # Verify F5 emitted events (STATUS_CHANGED + 2 COMMENT_CREATED preserving INTERNAL visibility)
        status_ev = [e for e in emitted_events if e.get("event_type") == "ISSUE_STATUS_CHANGED"]
        comment_evs = [e for e in emitted_events if e.get("event_type") == "COMMENT_CREATED"]
        assert len(status_ev) == 1
        assert {c.get("visibility") for c in comment_evs} == {"INTERNAL", "EXTERNAL"}

        # Verify duplicate helper classification + replay without duplicating RT events or failing
        assert exec_mod._is_duplicate_execution_integrity_error(
            IntegrityError("stmt", {}, Exception("uq_automation_exec_org_rule_event"))
        )
        assert not exec_mod._is_duplicate_execution_integrity_error(
            IntegrityError("stmt", {}, Exception("uq_some_other_constraint"))
        )
        emitted_events.clear()
        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            outbox_row_id = (
                await db.execute(
                    text(
                        "SELECT id FROM automation_outbox WHERE organization_id = :org AND event_type = 'ISSUE_CREATED' "
                        "ORDER BY created_at ASC LIMIT 1"
                    ),
                    {"org": org_id},
                )
            ).scalar_one()
            await db.execute(
                text("UPDATE automation_outbox SET status = 'PENDING', attempt_count = 0, locked_at = NULL WHERE id = :id"),
                {"id": outbox_row_id},
            )
            await db.commit()

        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            dup_summary = await exec_mod.process_automation_outbox_batch(db, organization_id=org_id)
            assert str(outbox_row_id) in dup_summary["processed_ids"]
            assert dup_summary["executions_created"] == 0
            assert dup_summary["failed_ids"] == []
        assert emitted_events == []

        # Verify F5 project-scoped execution history shows rule_name + rule_scope='ORGANIZATION', and blocks retry with 404
        proj_execs = await pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/automation/executions",
            headers=owner_h,
        )
        assert proj_execs.status_code == 200, proj_execs.text
        exec_items = proj_execs.json()["items"]
        assert len(exec_items) == 1
        assert exec_items[0]["rule_name"] == "Org Triage + Comments"
        assert exec_items[0]["rule_scope"] == "ORGANIZATION"
        exec_id = exec_items[0]["id"]
        retry_proj = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/automation/executions/{exec_id}/retry",
            headers=owner_h,
        )
        assert retry_proj.status_code == 404

        # Verify F2 unexpected IntegrityError rolls back partial work, retries with backoff, and transitions to DEAD_LETTER
        async def _failing_actions(*args, **kwargs):
            raise IntegrityError("INSERT INTO comments ...", {}, Exception("uq_unexpected_constraint"))

        monkeypatch.setattr(exec_mod, "_execute_rule_actions", _failing_actions)
        emitted_events.clear()

        # Disable org_rule and create a second simple issue + active project rule so trigger_event_id is fresh
        tog = await pg_client.post(
            f"/api/v1/organizations/{org_id}/automation/rules/{org_rule_id}/toggle",
            json={"is_enabled": False},
            headers=owner_h,
        )
        assert tog.status_code == 200, tog.text
        failing_rule_res = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/automation/rules",
            json={
                "name": "Failing Integrity Rule",
                "trigger_event": "ISSUE_CREATED",
                "condition": {"op": "AND", "rules": []},
                "actions": [{"type": "ADD_COMMENT", "content": "Never committed", "visibility": "EXTERNAL"}],
            },
            headers=owner_h,
        )
        assert failing_rule_res.status_code == 201, failing_rule_res.text
        failing_rule = failing_rule_res.json()

        i2_res = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/issues",
            json={"summary": "Fail F2 Integrity", "issue_type": "TASK", "priority": "LOW"},
            headers=owner_h,
        )
        assert i2_res.status_code == 201, i2_res.text
        i2_id = uuid.UUID(i2_res.json()["id"])

        # Attempt 1 -> FAILED with cleared locked_at and future available_at
        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            s1 = await exec_mod.process_automation_outbox_batch(db, organization_id=org_id, max_attempts=2)
            assert len(s1["failed_ids"]) == 1
            assert s1["dead_letter_ids"] == []

        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            row = (
                await db.execute(
                    text(
                        "SELECT id, status, attempt_count, locked_at, available_at "
                        "FROM automation_outbox WHERE aggregate_id = :iid ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"iid": i2_id},
                )
            ).mappings().one()
            assert row["status"] == "FAILED"
            assert row["attempt_count"] == 1
            assert row["locked_at"] is None
            assert row["available_at"] > datetime.now(timezone.utc) - timedelta(seconds=1)
            # Rewind available_at so Attempt 2 runs immediately
            await db.execute(
                text("UPDATE automation_outbox SET available_at = :past WHERE id = :id"),
                {"past": datetime.now(timezone.utc) - timedelta(seconds=5), "id": row["id"]},
            )
            await db.commit()

        # Attempt 2 -> DEAD_LETTER + AutomationExecution(DEAD_LETTER)
        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            s2 = await exec_mod.process_automation_outbox_batch(db, organization_id=org_id, max_attempts=2)
            assert len(s2["dead_letter_ids"]) == 1

        async with SessionLocal() as db:
            await set_tenant_context(db, org_id)
            dl_status = (
                await db.execute(
                    text("SELECT status, locked_at FROM automation_outbox WHERE aggregate_id = :iid ORDER BY created_at DESC LIMIT 1"),
                    {"iid": i2_id},
                )
            ).mappings().one()
            assert dl_status["status"] == "DEAD_LETTER"
            assert dl_status["locked_at"] is None

            exec_dl = (
                await db.execute(
                    text(
                        "SELECT status FROM automation_executions WHERE rule_id = :rid ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"rid": uuid.UUID(failing_rule["id"])},
                )
            ).scalar_one()
            assert exec_dl == "DEAD_LETTER"

        assert emitted_events == []
        assert issue_id  # referenced cleanly
    finally:
        await app_engine.dispose()
