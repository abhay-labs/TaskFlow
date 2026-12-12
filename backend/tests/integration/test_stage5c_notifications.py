import asyncio
from datetime import date, timedelta
import json
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from starlette.testclient import TestClient
from tests.conftest import TEST_PG_APP_URL, TEST_PG_SUPERADMIN_URL, create_user_direct
from app.database.base import utc_now
from app.database.redis import set_redis_client
from app.database.session import clear_tenant_context, set_tenant_context
from app.modules.notifications.models import (
    NOTIFICATION_EVENT_TYPES,
    Notification,
    NotificationOutbox,
    NotificationPreference,
)
from app.modules.notifications.outbox import enqueue_notification_outbox
from app.workers.celery_app import celery_app
from app.workers.tasks import (
    execute_notification_outbox_for_org,
    execute_outbox_recovery_sweep,
)


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _bootstrap_stage5c(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s5c@taskflow.io", full_name="SA 5C", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.s5c@acme.io", full_name="Owner 5C")
    dev1 = await create_user_direct(pg_clean_db, email="dev1.s5c@acme.io", full_name="Priya Dev")
    dev2 = await create_user_direct(pg_clean_db, email="dev2.s5c@acme.io", full_name="Arjun Lead")
    dev3 = await create_user_direct(pg_clean_db, email="dev3.s5c@acme.io", full_name="Neha QA")
    guest = await create_user_direct(pg_clean_db, email="guest.s5c@client.io", full_name="External Guest")
    org_b_owner = await create_user_direct(pg_clean_db, email="owner.b5c@beta.io", full_name="Beta Owner")

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    dev1_tok = await _login(pg_client, dev1.email)
    dev2_tok = await _login(pg_client, dev2.email)
    dev3_tok = await _login(pg_client, dev3.email)
    guest_tok = await _login(pg_client, guest.email)
    org_b_tok = await _login(pg_client, org_b_owner.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme 5C", "slug": f"acme-5c-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Beta 5C", "slug": f"beta-5c-{uuid.uuid4().hex[:6]}", "owner_user_id": str(org_b_owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, r in [(dev1, "MEMBER"), (dev2, "MEMBER"), (dev3, "MEMBER"), (guest, "GUEST")]:
        assert (
            await pg_client.post(
                f"/api/v1/organizations/{org_a}/members",
                json={"user_id": str(u.id), "role": r},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        ).status_code == 201

    p1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects",
            json={"key": "NTF", "name": "Notifications Core", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]

    for u, role in [
        (dev1, "DEVELOPER"),
        (dev2, "PROJECT_LEAD"),
        (dev3, "DEVELOPER"),
        (guest, "GUEST"),
    ]:
        assert (
            await pg_client.post(
                f"/api/v1/organizations/{org_a}/projects/{p1}/members",
                json={"user_id": str(u.id), "role": role},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        ).status_code == 201

    return {
        "org_a": org_a,
        "org_b": org_b,
        "p1": p1,
        "owner": (owner, owner_tok),
        "dev1": (dev1, dev1_tok),
        "dev2": (dev2, dev2_tok),
        "dev3": (dev3, dev3_tok),
        "guest": (guest, guest_tok),
        "org_b_owner": (org_b_owner, org_b_tok),
    }


@pytest.mark.asyncio
async def test_stage5c_outbox_atomicity_rollback_and_duplicate_idempotency(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_stage5c(pg_client, pg_clean_db)
    org_a, p1 = ctx["org_a"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, _ = ctx["dev2"]

    # Check Celery queue routing contract
    assert celery_app.conf.task_routes["taskflow.notifications.*"]["queue"] == "notifications"
    assert celery_app.conf.task_routes["taskflow.email.*"]["queue"] == "email"
    assert celery_app.conf.task_routes["taskflow.files.*"]["queue"] == "file_cleanup"

    # 1. Domain action + transactional outbox share exact transaction
    issue = await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
        json={"summary": "Outbox atomicity check", "issue_type": "TASK", "assignee_id": str(dev2.id)},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert issue.status_code == 201, issue.text
    issue_id = issue.json()["id"]

    app_engine = create_async_engine(TEST_PG_APP_URL)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            rows = (
                await s.execute(
                    select(NotificationOutbox).where(NotificationOutbox.aggregate_id == uuid.UUID(issue_id))
                )
            ).scalars().all()
            assert len(rows) == 1
            assert rows[0].event_type == "ISSUE_ASSIGNED"
            assert rows[0].status == "PENDING"
            existing_idem = rows[0].idempotency_key
            assert existing_idem == f"ISSUE_ASSIGNED:issue:{issue_id}:v1:{dev2.id}"
            await clear_tenant_context(s)

        # 2. Domain transaction rollback ALSO rolls back outbox insertion
        rollback_idem = f"rollback-check-{uuid.uuid4().hex}"
        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            with pytest.raises(RuntimeError):
                await enqueue_notification_outbox(
                    s,
                    organization_id=uuid.UUID(org_a),
                    event_type="ISSUE_STATUS_CHANGED",
                    aggregate_type="issue",
                    aggregate_id=uuid.UUID(issue_id),
                    actor_user_id=dev1.id,
                    payload={"project_id": p1, "issue_id": issue_id},
                    idempotency_key=rollback_idem,
                )
                await s.flush()
                raise RuntimeError("Simulated mid-transaction failure")
            await s.rollback()

        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            rolled_back = (
                await s.execute(
                    select(NotificationOutbox).where(NotificationOutbox.idempotency_key == rollback_idem)
                )
            ).scalar_one_or_none()
            assert rolled_back is None
            await clear_tenant_context(s)

        # 3. Duplicate idempotency_key rejected at database level
        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            await enqueue_notification_outbox(
                s,
                organization_id=uuid.UUID(org_a),
                event_type="ISSUE_ASSIGNED",
                aggregate_type="issue",
                aggregate_id=uuid.UUID(issue_id),
                actor_user_id=dev1.id,
                payload={"project_id": p1, "issue_id": issue_id, "assignee_id": str(dev2.id)},
                idempotency_key=existing_idem,
            )
            with pytest.raises(IntegrityError):
                await s.commit()
            await s.rollback()
    finally:
        await app_engine.dispose()


@pytest.mark.asyncio
async def test_stage5c_outbox_recovery_stale_lock_retry_backoff_and_dead_letter(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_stage5c(pg_client, pg_clean_db)
    org_a, p1 = ctx["org_a"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, dev2_tok = ctx["dev2"]

    # Create issue assigned to dev2 -> creates PENDING outbox event even without live Celery push
    issue = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Recovery sweep test", "issue_type": "BUG", "assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    # 1. Global recovery sweep discovers pending org safely and materializes notifications cleanly
    sweep_1 = await execute_outbox_recovery_sweep(
        app_db_url=TEST_PG_APP_URL,
        sa_db_url=TEST_PG_SUPERADMIN_URL,
    )
    assert sweep_1["discovered_orgs"] >= 1
    assert sweep_1["notifications_created"] >= 1

    dev2_inbox = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications",
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
    ).json()
    assert dev2_inbox["total"] == 1
    assert dev2_inbox["unread_count"] == 1
    assert dev2_inbox["items"][0]["event_type"] == "ISSUE_ASSIGNED"

    # Re-running dispatch creates zero duplicates
    sweep_dup = await execute_outbox_recovery_sweep(
        app_db_url=TEST_PG_APP_URL,
        sa_db_url=TEST_PG_SUPERADMIN_URL,
    )
    assert sweep_dup["notifications_created"] == 0

    # 2. Stale PROCESSING lock recovery after simulated worker crash
    stale_issue = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Crash recovery issue", "issue_type": "TASK", "assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    async with pg_clean_db.begin() as conn:
        await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
        await conn.execute(
            text(
                "UPDATE public.notification_outbox "
                "SET status = 'PROCESSING', attempt_count = 1, locked_at = :old_ts "
                "WHERE aggregate_id = :aid"
            ),
            {"aid": uuid.UUID(stale_issue["id"]), "old_ts": utc_now() - timedelta(minutes=10)},
        )

    sweep_crash = await execute_outbox_recovery_sweep(
        stale_lock_seconds=300,
        app_db_url=TEST_PG_APP_URL,
        sa_db_url=TEST_PG_SUPERADMIN_URL,
    )
    assert sweep_crash["notifications_created"] == 1
    assert sweep_crash["results"][0]["recovered_stale"] == 1

    # 2b. Stale PROCESSING row with locked_at IS NULL also recovers safely
    null_lock_issue = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Null lock crash recovery", "issue_type": "TASK", "assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    async with pg_clean_db.begin() as conn:
        await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
        await conn.execute(
            text(
                "UPDATE public.notification_outbox "
                "SET status = 'PROCESSING', attempt_count = 1, locked_at = NULL "
                "WHERE aggregate_id = :aid"
            ),
            {"aid": uuid.UUID(null_lock_issue["id"])},
        )
    sweep_null_lock = await execute_outbox_recovery_sweep(
        stale_lock_seconds=300,
        app_db_url=TEST_PG_APP_URL,
        sa_db_url=TEST_PG_SUPERADMIN_URL,
    )
    assert sweep_null_lock["notifications_created"] == 1
    assert sweep_null_lock["results"][0]["recovered_stale"] == 1

    # 3. Retry backoff -> max_attempts -> DEAD_LETTER
    dl_issue = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Dead letter check", "issue_type": "TASK", "assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    res_fail_1 = await execute_notification_outbox_for_org(
        org_a, max_attempts=3, simulate_failure=True, database_url=TEST_PG_APP_URL
    )
    assert len(res_fail_1["failed_ids"]) == 1
    outbox_id = uuid.UUID(res_fail_1["failed_ids"][0])

    # Verify FAILED + backoff future timestamp, then force immediate retry until DEAD_LETTER
    for _attempt in range(2):
        async with pg_clean_db.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
            await conn.execute(
                text("UPDATE public.notification_outbox SET available_at = :past WHERE id = :oid"),
                {"oid": outbox_id, "past": utc_now() - timedelta(seconds=5)},
            )
        res_next = await execute_notification_outbox_for_org(
            org_a, max_attempts=3, simulate_failure=True, database_url=TEST_PG_APP_URL
        )

    assert str(outbox_id) in res_next["dead_letter_ids"]
    async with pg_clean_db.begin() as conn:
        await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
        row = (
            await conn.execute(
                text("SELECT status, attempt_count, last_error FROM public.notification_outbox WHERE id = :oid"),
                {"oid": outbox_id},
            )
        ).one()
        assert row[0] == "DEAD_LETTER"
        assert row[1] == 3
        assert "Simulated notification processor failure" in row[2]


@pytest.mark.asyncio
async def test_stage5c_all_event_types_preferences_and_member_guards(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_stage5c(pg_client, pg_clean_db)
    org_a, p1 = ctx["org_a"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, dev2_tok = ctx["dev2"]
    dev3, dev3_tok = ctx["dev3"]
    owner, owner_tok = ctx["owner"]

    # Default preferences for dev2: missing DB row defaults cleanly to all True
    p_default = await pg_client.get(
        f"/api/v1/organizations/{org_a}/notification-preferences",
        headers={"Authorization": f"Bearer {dev2_tok}"},
    )
    assert p_default.status_code == 200
    for evt in NOTIFICATION_EVENT_TYPES:
        assert p_default.json()["events"][evt]["in_app"] is True

    # Unknown preference event key rejected (422)
    bad_pref = await pg_client.put(
        f"/api/v1/organizations/{org_a}/notification-preferences",
        json={"in_app_enabled": True, "email_enabled": True, "events": {"BOGUS_EVENT": {"in_app": False, "email": False}}},
        headers={"Authorization": f"Bearer {dev2_tok}"},
    )
    assert bad_pref.status_code == 422

    # dev2 disables ISSUE_PRIORITY_CHANGED only; keeps all critical notifications active
    upd_pref = await pg_client.put(
        f"/api/v1/organizations/{org_a}/notification-preferences",
        json={
            "in_app_enabled": True,
            "email_enabled": True,
            "events": {"ISSUE_PRIORITY_CHANGED": {"in_app": False, "email": True}},
        },
        headers={"Authorization": f"Bearer {dev2_tok}"},
    )
    assert upd_pref.status_code == 200
    assert upd_pref.json()["events"]["ISSUE_PRIORITY_CHANGED"]["in_app"] is False

    # dev1 creates issue -> dev2 assigned (ISSUE_ASSIGNED)
    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={
                "summary": "Multi event pipeline",
                "issue_type": "TASK",
                "priority": "MEDIUM",
                "assignee_id": str(dev2.id),
            },
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    # dev1 changes status -> ISSUE_STATUS_CHANGED; changes priority -> ISSUE_PRIORITY_CHANGED (suppressed for dev2 pref!); changes due_date -> ISSUE_DUE_DATE_CHANGED
    await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}",
        json={"status": "IN_PROGRESS", "priority": "HIGH", "due_date": str(date.today() + timedelta(days=5))},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    # Re-sending identical priority should NOT emit duplicate change
    await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}",
        json={"priority": "HIGH"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )

    # dev1 adds top-level comment mentioning dev3 (COMMENT_MENTIONED for dev3; COMMENT_CREATED for assignee dev2)
    c1 = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
            json={
                "content": "Checking @Neha QA",
                "visibility": "EXTERNAL",
                "mention_user_ids": [str(dev3.id)],
            },
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    # dev3 replies to dev1's comment -> COMMENT_REPLIED to dev1 & dev2 (self-suppressed for dev3)
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
        json={"content": "Ack from QA", "parent_comment_id": c1["id"]},
        headers={"Authorization": f"Bearer {dev3_tok}"},
    )

    # Self-comment by dev1 on own unassigned issue with zero mentions creates NO irrelevant COMMENT_CREATED outbox row
    own_iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Unassigned scratchpad", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{own_iss['id']}/comments",
        json={"content": "Personal note", "visibility": "INTERNAL"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )

    # Direct ISSUE_MENTIONED outbox event for owner
    async with pg_clean_db.begin() as conn:
        await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
        await conn.execute(
            text(
                "INSERT INTO public.notification_outbox "
                "(id, organization_id, event_type, aggregate_type, aggregate_id, actor_user_id, payload_json, "
                "idempotency_key, status, attempt_count, available_at, created_at, updated_at) "
                "VALUES (:id, :org, 'ISSUE_MENTIONED', 'issue', :aid, :actor, CAST(:pl AS json), :idem, 'PENDING', 0, now(), now(), now())"
            ),
            {
                "id": uuid.uuid4(),
                "org": uuid.UUID(org_a),
                "aid": uuid.UUID(iss["id"]),
                "actor": dev1.id,
                "pl": json.dumps({"project_id": p1, "issue_id": iss["id"], "mentioned_user_ids": [str(owner.id)], "visibility": "EXTERNAL"}),
                "idem": f"issue-mention-test-{uuid.uuid4().hex}",
            },
        )

    await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)

    dev2_notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications?page_size=50",
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
    ).json()
    dev2_types = [n["event_type"] for n in dev2_notifs["items"]]
    assert "ISSUE_ASSIGNED" in dev2_types
    assert "ISSUE_STATUS_CHANGED" in dev2_types
    assert "ISSUE_DUE_DATE_CHANGED" in dev2_types
    assert "COMMENT_CREATED" in dev2_types
    assert "COMMENT_REPLIED" in dev2_types
    assert "ISSUE_PRIORITY_CHANGED" not in dev2_types  # suppressed cleanly by preference!

    dev1_notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications?page_size=50",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    assert all(n["actor_user_id"] != str(dev1.id) for n in dev1_notifs["items"])
    assert any(n["event_type"] == "COMMENT_REPLIED" for n in dev1_notifs["items"])

    dev3_notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications",
            headers={"Authorization": f"Bearer {dev3_tok}"},
        )
    ).json()
    assert [n["event_type"] for n in dev3_notifs["items"]] == ["COMMENT_MENTIONED"]

    owner_notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    assert any(n["event_type"] == "ISSUE_MENTIONED" for n in owner_notifs["items"])

    # Removed member & deactivated user receive ZERO notifications from subsequent outbox processing
    async with pg_clean_db.begin() as conn:
        await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
        await conn.execute(
            text("DELETE FROM public.project_memberships WHERE project_id = :pid AND user_id = :uid"),
            {"pid": uuid.UUID(p1), "uid": dev3.id},
        )
        await conn.execute(text("UPDATE public.users SET is_active = false WHERE id = :uid"), {"uid": dev2.id})

    await pg_client.patch(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}",
        json={"status": "RESOLVED"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    res_inactive = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
    assert res_inactive["notifications_created"] == 0


@pytest.mark.asyncio
async def test_stage5c_privacy_api_ownership_guest_isolation_and_rls(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_stage5c(pg_client, pg_clean_db)
    org_a, org_b, p1 = ctx["org_a"], ctx["org_b"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, dev2_tok = ctx["dev2"]
    guest, guest_tok = ctx["guest"]
    _, org_b_tok = ctx["org_b_owner"]

    # Assign issue to guest and post BOTH INTERNAL comment (secret text) & EXTERNAL comment mentioning guest
    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Client review ticket", "issue_type": "TASK", "assignee_id": str(guest.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
        json={"content": "SECRET-INTERNAL-SALARY-9911", "visibility": "INTERNAL", "mention_user_ids": [str(dev2.id)]},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
        json={"content": "Client signoff ready", "visibility": "EXTERNAL", "mention_user_ids": [str(guest.id)]},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )

    await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)

    # 1. Guest NEVER sees INTERNAL comment notification; DOES see ISSUE_ASSIGNED & EXTERNAL COMMENT_MENTIONED
    g_notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
    ).json()
    assert g_notifs["total"] == 2
    assert all(n["visibility"] == "EXTERNAL" for n in g_notifs["items"])
    assert "SECRET-INTERNAL-SALARY-9911" not in json.dumps(g_notifs)
    assert "@" not in json.dumps(g_notifs)

    # 2. Dev2's INTERNAL mention notification does NOT expose raw INTERNAL comment text or emails
    d2_notifs = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications?event_type=COMMENT_MENTIONED",
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
    ).json()
    assert d2_notifs["total"] == 1
    assert "SECRET-INTERNAL-SALARY-9911" not in json.dumps(d2_notifs)
    assert "@" not in json.dumps(d2_notifs)

    # 3. Ownership, read/batch-read, unread-count, and cross-tenant isolation
    target_id = g_notifs["items"][0]["id"]
    # Dev1 cannot read or mark Guest's notification read
    assert (
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/notifications/{target_id}/read",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).status_code == 404
    # Cross-tenant Org B rejected
    assert (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/notifications",
            headers={"Authorization": f"Bearer {org_b_tok}"},
        )
    ).status_code == 403

    # Guest marks one read -> unread count drops from 2 to 1; then batch marks rest
    r1 = await pg_client.patch(
        f"/api/v1/organizations/{org_a}/notifications/{target_id}/read",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert r1.status_code == 200 and r1.json()["is_read"] is True
    uc = await pg_client.get(
        f"/api/v1/organizations/{org_a}/notifications/unread-count",
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert uc.json()["unread_count"] == 1
    rb = await pg_client.post(
        f"/api/v1/organizations/{org_a}/notifications/read-batch",
        json={"mark_all": True},
        headers={"Authorization": f"Bearer {guest_tok}"},
    )
    assert rb.status_code == 200 and rb.json() == {"updated_count": 1, "unread_count": 0}

    # 4. PostgreSQL ENABLE/FORCE RLS & function privilege isolation under taskflow_app (NOBYPASSRLS)
    async with pg_clean_db.connect() as conn:
        rls = (
            await conn.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname IN ('notification_outbox', 'notifications', 'notification_preferences') "
                    "ORDER BY relname"
                )
            )
        ).all()
        assert rls == [
            ("notification_outbox", True, True),
            ("notification_preferences", True, True),
            ("notifications", True, True),
        ]

    app_engine = create_async_engine(TEST_PG_APP_URL)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        # Missing context fails closed
        async with app_factory() as s:
            assert (await s.execute(select(NotificationOutbox))).scalars().all() == []
            assert (await s.execute(select(Notification))).scalars().all() == []
            assert (await s.execute(select(NotificationPreference))).scalars().all() == []

        # taskflow_app CANNOT invoke tf_worker_pending_outbox_orgs
        async with app_factory() as s:
            with pytest.raises(Exception):
                await s.execute(
                    text("SELECT * FROM public.tf_worker_pending_outbox_orgs(:ts)"),
                    {"ts": utc_now()},
                )
            await s.rollback()

        # taskflow_superadmin CANNOT read notification_outbox directly, ONLY call tf_worker_pending_outbox_orgs (including NULL safe edge case)
        sa_engine = create_async_engine(TEST_PG_SUPERADMIN_URL)
        sa_factory = async_sessionmaker(bind=sa_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with sa_factory() as sa_sess:
                with pytest.raises(Exception):
                    await sa_sess.execute(text("SELECT count(*) FROM public.notification_outbox"))
                await sa_sess.rollback()
                null_res = (
                    await sa_sess.execute(
                        text("SELECT organization_id FROM public.tf_worker_pending_outbox_orgs(NULL)")
                    )
                ).scalars().all()
                assert isinstance(null_res, list)
        finally:
            await sa_engine.dispose()

        # Preference update by guest does not affect dev1
        await pg_client.put(
            f"/api/v1/organizations/{org_a}/notification-preferences",
            json={"in_app_enabled": False, "email_enabled": False, "events": {}},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        dev1_pref = await pg_client.get(
            f"/api/v1/organizations/{org_a}/notification-preferences",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert dev1_pref.status_code == 200
        assert dev1_pref.json()["in_app_enabled"] is True

        # Tenant B sees 0 Tenant A notifications and cannot insert cross-tenant notification
        async with app_factory() as s:
            try:
                await set_tenant_context(s, uuid.UUID(org_b))
                assert (await s.execute(select(Notification))).scalars().all() == []
                with pytest.raises(Exception):
                    async with s.begin_nested():
                        await s.execute(
                            text(
                                "INSERT INTO public.notifications "
                                "(id, organization_id, recipient_user_id, event_type, title, body, "
                                "resource_type, resource_id, project_id, issue_id, visibility, is_read, idempotency_key, created_at) "
                                "VALUES (:id, :org_a, :u, 'ISSUE_ASSIGNED', 't', 'b', 'issue', :iss, :p, :iss, 'EXTERNAL', false, 'x', now())"
                            ),
                            {"id": uuid.uuid4(), "org_a": uuid.UUID(org_a), "u": guest.id, "iss": uuid.UUID(iss["id"]), "p": uuid.UUID(p1)},
                        )
            finally:
                await clear_tenant_context(s)
    finally:
        await app_engine.dispose()


def test_stage5c_websocket_user_me_private_delivery_and_anti_spoofing(
    pg_app_factory, pg_clean_db: AsyncEngine, real_redis
):
    loop = asyncio.new_event_loop()

    async def _seed():
        sa = await create_user_direct(pg_clean_db, email="sa.ws5c@taskflow.io", full_name="SA5C", is_superadmin=True)
        owner = await create_user_direct(pg_clean_db, email="own.ws5c@acme.io", full_name="Owner5C")
        dev1 = await create_user_direct(pg_clean_db, email="dev1.ws5c@acme.io", full_name="DevOne5C")
        dev2 = await create_user_direct(pg_clean_db, email="dev2.ws5c@acme.io", full_name="DevTwo5C")
        org_b_user = await create_user_direct(pg_clean_db, email="out.ws5c@beta.io", full_name="Beta5C")
        return sa, owner, dev1, dev2, org_b_user

    try:
        sa, owner, dev1, dev2, org_b_user = loop.run_until_complete(_seed())
    finally:
        loop.close()

    with TestClient(pg_app_factory) as tc:
        set_redis_client(real_redis)
        sa_tok = tc.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"}).json()["access_token"]
        owner_tok = tc.post("/api/v1/auth/login", json={"email": owner.email, "password": "EnterprisePass123"}).json()["access_token"]
        dev1_tok = tc.post("/api/v1/auth/login", json={"email": dev1.email, "password": "EnterprisePass123"}).json()["access_token"]
        dev2_tok = tc.post("/api/v1/auth/login", json={"email": dev2.email, "password": "EnterprisePass123"}).json()["access_token"]
        org_b_tok = tc.post("/api/v1/auth/login", json={"email": org_b_user.email, "password": "EnterprisePass123"}).json()["access_token"]

        org_id = tc.post(
            "/api/v1/organizations",
            json={"name": "WS5C Org", "slug": f"ws5c-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        ).json()["id"]
        for u in [dev1, dev2]:
            tc.post(
                f"/api/v1/organizations/{org_id}/members",
                json={"user_id": str(u.id), "role": "MEMBER"},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        proj = tc.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"key": "NWS", "name": "WS Notifications"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        ).json()
        for u in [dev1, dev2]:
            tc.post(
                f"/api/v1/organizations/{org_id}/projects/{proj['id']}/members",
                json={"user_id": str(u.id), "role": "DEVELOPER"},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )

        # Spoofing arbitrary user UUID in channel rejected (4400)
        with pytest.raises(Exception):
            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=user:{dev1.id}&token={dev2_tok}"
            ):
                pass

        # Cross-tenant user rejected (4403)
        with pytest.raises(Exception):
            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=user:me&token={org_b_tok}"
            ):
                pass

        with tc.websocket_connect(
            f"/api/v1/ws/subscribe?org_id={org_id}&channel=user:me&token={dev1_tok}"
        ) as ws_dev1:
            sub1 = ws_dev1.receive_json()
            assert sub1["type"] == "subscribed"
            assert sub1["room"] == f"org:{org_id}:user:{dev1.id}"

            # dev2 assigns issue to dev1 -> process outbox inside pg_app_factory's loop via Redis/API
            iss = tc.post(
                f"/api/v1/organizations/{org_id}/projects/{proj['id']}/issues",
                json={"summary": "Private WS notification", "issue_type": "TASK", "assignee_id": str(dev1.id)},
                headers={"Authorization": f"Bearer {dev2_tok}"},
            ).json()

            # Trigger outbox processor on the live pg_app_factory TestClient event loop via async helper
            # Connect dev2 too to ensure dev2 does NOT receive dev1's personal notification
            with tc.websocket_connect(
                f"/api/v1/ws/subscribe?org_id={org_id}&channel=user:me&token={dev2_tok}"
            ) as ws_dev2:
                assert ws_dev2.receive_json()["type"] == "subscribed"

                # Run outbox processor in TestClient's own portal so publish_realtime_event reaches live Redis pubsub
                from app.database.session import async_sessionmaker as _unused  # noqa: F401
                from app.modules.notifications.outbox import process_outbox_batch_in_session

                async def _run_batch():
                    e = create_async_engine(TEST_PG_APP_URL)
                    f = async_sessionmaker(bind=e, class_=AsyncSession, expire_on_commit=False)
                    try:
                        async with f() as s:
                            await set_tenant_context(s, uuid.UUID(org_id))
                            return await process_outbox_batch_in_session(s, uuid.UUID(org_id))
                    finally:
                        await e.dispose()

                res = tc.portal.call(_run_batch)
                assert res["notifications_created"] == 1

                notif_frame = ws_dev1.receive_json()
                assert notif_frame["event_type"] == "NOTIFICATION_CREATED"
                assert notif_frame["recipient_user_id"] == str(dev1.id)
                assert notif_frame["payload"]["event_type"] == "ISSUE_ASSIGNED"
                assert notif_frame["payload"]["issue_id"] == iss["id"]
                assert "@" not in json.dumps(notif_frame)

                # Confirm dev2 only receives pong (no dev1 notification leaked into dev2's room)
                ws_dev2.send_text("ping")
                assert ws_dev2.receive_json()["type"] == "pong"


@pytest.mark.asyncio
async def test_stage5c_concurrent_issue_assignment_consistency_and_rollback(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    ctx = await _bootstrap_stage5c(pg_client, pg_clean_db)
    org_a, p1 = ctx["org_a"], ctx["p1"]
    owner, _ = ctx["owner"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, _ = ctx["dev2"]
    dev3, _ = ctx["dev3"]

    # Create unassigned issue (version = 1)
    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Concurrent assignee lock test", "issue_type": "TASK"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    issue_id = iss["id"]
    assert iss["version"] == 1

    # 1. Two concurrent assignments to DIFFERENT users without expected_version serialize via FOR UPDATE
    r_diff_1, r_diff_2 = await asyncio.gather(
        pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{issue_id}/assignee",
            json={"assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        ),
        pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{issue_id}/assignee",
            json={"assignee_id": str(dev3.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        ),
    )
    assert r_diff_1.status_code == 200 and r_diff_2.status_code == 200
    versions = sorted([r_diff_1.json()["version"], r_diff_2.json()["version"]])
    assert versions == [2, 3]
    winner_diff = r_diff_1 if r_diff_1.json()["version"] == 3 else r_diff_2
    first_diff = r_diff_1 if r_diff_1.json()["version"] == 2 else r_diff_2

    cur_issue = (
        await pg_client.get(
            f"/api/v1/organizations/{org_a}/issues/{issue_id}",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()
    assert cur_issue["version"] == 3
    assert cur_issue["assignee"]["id"] == winner_diff.json()["assignee"]["id"]

    app_engine = create_async_engine(TEST_PG_APP_URL)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            rows = (
                await s.execute(
                    select(NotificationOutbox)
                    .where(NotificationOutbox.aggregate_id == uuid.UUID(issue_id))
                    .order_by(NotificationOutbox.created_at.asc())
                )
            ).scalars().all()
            assert len(rows) == 2
            keys = {r.idempotency_key for r in rows}
            assert keys == {
                f"ISSUE_ASSIGNED:issue:{issue_id}:v2:{first_diff.json()['assignee']['id']}",
                f"ISSUE_ASSIGNED:issue:{issue_id}:v3:{winner_diff.json()['assignee']['id']}",
            }
            await clear_tenant_context(s)

        # 2. Two concurrent assignments to the SAME new user (owner) serialize cleanly -> version 4 ONCE, ONLY 1 new outbox row
        r_same_1, r_same_2 = await asyncio.gather(
            pg_client.patch(
                f"/api/v1/organizations/{org_a}/issues/{issue_id}/assignee",
                json={"assignee_id": str(owner.id)},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            ),
            pg_client.patch(
                f"/api/v1/organizations/{org_a}/issues/{issue_id}/assignee",
                json={"assignee_id": str(owner.id)},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            ),
        )
        assert r_same_1.status_code == 200 and r_same_2.status_code == 200
        assert r_same_1.json()["version"] == 4 and r_same_2.json()["version"] == 4
        assert r_same_1.json()["assignee"]["id"] == str(owner.id)

        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            rows_same = (
                await s.execute(
                    select(NotificationOutbox).where(NotificationOutbox.aggregate_id == uuid.UUID(issue_id))
                )
            ).scalars().all()
            assert len(rows_same) == 3  # only v2, v3, and single v4
            assert any(
                r.idempotency_key == f"ISSUE_ASSIGNED:issue:{issue_id}:v4:{owner.id}" for r in rows_same
            )
            await clear_tenant_context(s)

        # 3. Concurrent optimistic-locked assignments with expected_version=4 -> exactly one wins (v5), loser gets 409 and emits ZERO outbox event
        r_opt_1, r_opt_2 = await asyncio.gather(
            pg_client.patch(
                f"/api/v1/organizations/{org_a}/issues/{issue_id}/assignee",
                json={"assignee_id": str(dev2.id), "expected_version": 4},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            ),
            pg_client.patch(
                f"/api/v1/organizations/{org_a}/issues/{issue_id}/assignee",
                json={"assignee_id": str(dev3.id), "expected_version": 4},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            ),
        )
        statuses = sorted([r_opt_1.status_code, r_opt_2.status_code])
        assert statuses == [200, 409], (r_opt_1.text, r_opt_2.text)
        opt_winner = r_opt_1 if r_opt_1.status_code == 200 else r_opt_2
        opt_loser = r_opt_1 if r_opt_1.status_code == 409 else r_opt_2
        assert opt_loser.json()["error"]["code"] == "issue_version_conflict"
        assert opt_winner.json()["version"] == 5

        winner_uid = opt_winner.json()["assignee"]["id"]
        loser_uid = str(dev3.id) if winner_uid == str(dev2.id) else str(dev2.id)
        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            rows_opt = (
                await s.execute(
                    select(NotificationOutbox).where(NotificationOutbox.aggregate_id == uuid.UUID(issue_id))
                )
            ).scalars().all()
            assert len(rows_opt) == 4  # only one new v5 outbox row for winner
            assert any(
                r.idempotency_key == f"ISSUE_ASSIGNED:issue:{issue_id}:v5:{winner_uid}" for r in rows_opt
            )
            assert not any(
                r.idempotency_key.startswith(f"ISSUE_ASSIGNED:issue:{issue_id}:v5:{loser_uid}")
                or (r.payload_json.get("assignee_id") == loser_uid and r.idempotency_key.endswith(f":v5:{loser_uid}"))
                for r in rows_opt
            )
            await clear_tenant_context(s)

        # 4. Transaction rollback inside IssueService.change_assignee leaves ZERO orphan outbox rows and preserves v5
        from unittest.mock import patch
        from app.modules.issues.schemas import IssueAssigneeUpdateRequest
        from app.modules.issues.service import IssueService
        from app.modules.organizations.dependencies import OrganizationContext
        from app.modules.organizations.models import Organization, OrganizationMembership

        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            org_row = (await s.execute(select(Organization).where(Organization.id == uuid.UUID(org_a)))).scalar_one()
            om_row = (
                await s.execute(
                    select(OrganizationMembership).where(
                        OrganizationMembership.organization_id == uuid.UUID(org_a),
                        OrganizationMembership.user_id == dev1.id,
                    )
                )
            ).scalar_one()
            org_ctx = OrganizationContext(user=dev1, organization=org_row, membership=om_row)
            svc = IssueService(s)
            with patch.object(s, "commit", side_effect=RuntimeError("Simulated assignment commit failure")):
                with pytest.raises(RuntimeError):
                    await svc.change_assignee(
                        org_ctx,
                        uuid.UUID(issue_id),
                        IssueAssigneeUpdateRequest(assignee_id=owner.id, expected_version=5),
                    )
            await s.rollback()

        issue_after_rb = (
            await pg_client.get(
                f"/api/v1/organizations/{org_a}/issues/{issue_id}",
                headers={"Authorization": f"Bearer {dev1_tok}"},
            )
        ).json()
        assert issue_after_rb["version"] == 5
        assert issue_after_rb["assignee"]["id"] == winner_uid

        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            rows_after_rb = (
                await s.execute(
                    select(NotificationOutbox).where(NotificationOutbox.aggregate_id == uuid.UUID(issue_id))
                )
            ).scalars().all()
            assert len(rows_after_rb) == 4
            assert not any(
                r.idempotency_key == f"ISSUE_ASSIGNED:issue:{issue_id}:v6:{owner.id}" for r in rows_after_rb
            )
            await clear_tenant_context(s)

        # Materialize outbox and confirm loser_uid receives zero notification from rejected assignment
        sweep = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
        assert sweep["notifications_created"] == 4
    finally:
        await app_engine.dispose()
