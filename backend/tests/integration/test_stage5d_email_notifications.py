import asyncio
from datetime import date, timedelta
import email as email_stdlib
import logging
import smtplib
import socketserver
import threading
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import Settings, get_settings
from app.database.base import utc_now
from app.database.session import clear_tenant_context, set_tenant_context
from app.integrations.email import (
    EmailMessage,
    InMemoryEmailBackend,
    SMTPEmailBackend,
    classify_smtp_exception,
    set_email_backend_override,
)
from app.integrations.email_templates import (
    build_notification_issue_url,
    build_notification_settings_url,
    render_notification_email,
)
from app.modules.notifications.models import (
    NOTIFICATION_EVENT_TYPES,
    EmailDeliveryLog,
    Notification,
)
from app.modules.notifications.outbox import build_outbox_idempotency_key
from app.workers import tasks as worker_tasks
from app.workers.celery_app import celery_app
from app.workers.tasks import (
    execute_email_delivery_recovery_sweep,
    execute_notification_email_delivery,
    execute_notification_outbox_for_org,
    send_notification_email_task,
)
from tests.conftest import TEST_PG_APP_URL, TEST_PG_SUPERADMIN_URL, create_user_direct


class _LocalSMTPHandler(socketserver.StreamRequestHandler):
    received_messages: list[str] = []

    def handle(self) -> None:
        self.wfile.write(b"220 localhost TaskFlow Test ESMTP\r\n")
        in_data = False
        buf: list[str] = []
        while True:
            line = self.rfile.readline()
            if not line:
                break
            text_line = line.decode("utf-8", errors="replace")
            if in_data:
                if text_line.strip() == ".":
                    in_data = False
                    self.__class__.received_messages.append("".join(buf))
                    buf = []
                    self.wfile.write(b"250 2.0.0 OK queued\r\n")
                else:
                    buf.append(text_line)
                continue
            upper = text_line.strip().upper()
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                self.wfile.write(b"250-localhost\r\n250 OK\r\n")
            elif upper.startswith("MAIL FROM") or upper.startswith("RCPT TO"):
                self.wfile.write(b"250 OK\r\n")
            elif upper == "DATA":
                in_data = True
                self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
            elif upper == "QUIT":
                self.wfile.write(b"221 Bye\r\n")
                break
            else:
                self.wfile.write(b"250 OK\r\n")


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _bootstrap_stage5d(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s5d@taskflow.io", full_name="SA 5D", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.s5d@acme.io", full_name="Owner 5D")
    dev1 = await create_user_direct(pg_clean_db, email="dev1.s5d@acme.io", full_name="Asha Dev")
    dev2 = await create_user_direct(pg_clean_db, email="dev2.s5d@acme.io", full_name="Rohan Lead")
    guest = await create_user_direct(pg_clean_db, email="guest.s5d@client.io", full_name="Client Guest")
    org_b_owner = await create_user_direct(pg_clean_db, email="owner.b5d@beta.io", full_name="Beta Owner")

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    dev1_tok = await _login(pg_client, dev1.email)
    dev2_tok = await _login(pg_client, dev2.email)
    guest_tok = await _login(pg_client, guest.email)
    org_b_tok = await _login(pg_client, org_b_owner.email)

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Acme 5D", "slug": f"acme-5d-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Beta 5D", "slug": f"beta-5d-{uuid.uuid4().hex[:6]}", "owner_user_id": str(org_b_owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    for u, r in [(dev1, "MEMBER"), (dev2, "MEMBER"), (guest, "GUEST")]:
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
            json={"key": "MAIL", "name": "Mail <Core>", "visibility": "PRIVATE"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["id"]

    for u, role in [(dev1, "DEVELOPER"), (dev2, "PROJECT_LEAD"), (guest, "GUEST")]:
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
        "guest": (guest, guest_tok),
        "org_b_owner": (org_b_owner, org_b_tok),
    }


@pytest.mark.asyncio
async def test_stage5d_smtp_config_disabled_mode_and_templates(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    # 1. Config bounds validation
    with pytest.raises(ValueError):
        Settings(SMTP_PORT=70000, JWT_SECRET_KEY="x" * 32)
    with pytest.raises(ValueError):
        Settings(EMAIL_CONNECTION_TIMEOUT=0, JWT_SECRET_KEY="x" * 32)
    with pytest.raises(ValueError):
        Settings(EMAIL_MAX_RETRIES=25, JWT_SECRET_KEY="x" * 32)

    # Non-local SMTP without password refuses fake delivery cleanly
    unconfigured = SMTPEmailBackend(host="smtp.gmail.com", port=587, username="u@gmail.com", password="")
    res_unc = unconfigured.send(
        EmailMessage(
            to_email="dev@acme.io",
            subject="Test",
            text_body="Hello",
            html_body="<p>Hello</p>",
            from_email="abhayjaiswal919@gmail.com",
        )
    )
    assert res_unc.status == "SKIPPED_UNCONFIGURED"

    # 2. All 8 event templates escape HTML and avoid private third-party emails
    issue_url = build_notification_issue_url(
        app_base_url="http://localhost:5173", project_id="p1", issue_id="i1"
    )
    settings_url = build_notification_settings_url(app_base_url="http://localhost:5173")
    for evt in NOTIFICATION_EVENT_TYPES:
        subj, html_b, text_b = render_notification_email(
            event_type=evt,
            recipient_name="Rohan <Lead>",
            actor_name="Asha <script>alert(1)</script>",
            project_name="Mail <Core>",
            issue_key="MAIL-1",
            issue_summary="Fix <img onerror=alert(1)>",
            issue_url=issue_url,
            settings_url=settings_url,
            visibility="INTERNAL" if "COMMENT" in evt else "EXTERNAL",
            context={"old_status": "OPEN", "new_status": "DONE", "old_priority": "LOW", "new_priority": "HIGH", "new_due_date": "2026-12-30"},
        )
        assert "MAIL-1" in subj
        assert "<script>" not in html_b
        assert "&lt;script&gt;" in html_b
        assert issue_url in html_b and issue_url in text_b
        assert settings_url in html_b and settings_url in text_b

    # 3. EMAIL_NOTIFICATIONS_ENABLED=false creates in-app notification without creating email jobs
    monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "false")
    get_settings.cache_clear()
    set_email_backend_override(None)

    ctx = await _bootstrap_stage5d(pg_client, pg_clean_db)
    org_a, p1 = ctx["org_a"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, _ = ctx["dev2"]

    assert celery_app.conf.task_routes["taskflow.email.*"]["queue"] == "email"

    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
        json={"summary": "In-app only check", "issue_type": "TASK", "assignee_id": str(dev2.id)},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    res = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
    assert res["notifications_created"] == 1
    assert res["email_jobs_scheduled"] == 0


@pytest.mark.asyncio
async def test_stage5d_live_local_smtp_delivery_idempotency_and_failure_isolation(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch, caplog
):
    caplog.set_level(logging.INFO)
    _LocalSMTPHandler.received_messages = []
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _LocalSMTPHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "true")
        monkeypatch.setenv("EMAIL_BACKEND", "smtp")
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(port))
        monkeypatch.setenv("SMTP_USERNAME", "")
        monkeypatch.setenv("SMTP_PASSWORD", "SUPER-SECRET-APP-PASS-DO-NOT-LOG")
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        monkeypatch.setenv("SMTP_USE_SSL", "false")
        monkeypatch.setenv("EMAIL_FROM_NAME", "TaskFlow")
        monkeypatch.setenv("EMAIL_FROM_ADDRESS", "abhayjaiswal919@gmail.com")
        monkeypatch.setenv("EMAIL_REPLY_TO", "abhayjaiswal919@gmail.com")
        get_settings.cache_clear()
        set_email_backend_override(None)

        ctx = await _bootstrap_stage5d(pg_client, pg_clean_db)
        org_a, p1 = ctx["org_a"], ctx["p1"]
        owner, owner_tok = ctx["owner"]
        dev1, dev1_tok = ctx["dev1"]
        dev2, dev2_tok = ctx["dev2"]

        iss = (
            await pg_client.post(
                f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
                json={"summary": "SMTP live test issue", "issue_type": "BUG", "assignee_id": str(dev2.id)},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            )
        ).json()

        # Process outbox -> creates 1 Notification + 1 PENDING EmailDeliveryLog
        res_outbox = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
        assert res_outbox["notifications_created"] == 1
        assert res_outbox["email_jobs_scheduled"] == 1

        app_engine = create_async_engine(TEST_PG_APP_URL)
        app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                log_row = (await s.execute(select(EmailDeliveryLog))).scalar_one()
                assert log_row.status == "PENDING"
                log_id = str(log_row.id)
                await clear_tenant_context(s)

            # Execute actual SMTP delivery against local TCP mock SMTP server
            d1 = await execute_notification_email_delivery(org_a, log_id, database_url=TEST_PG_APP_URL)
            assert d1["status"] == "SENT"
            assert d1["provider_message_id"]
            assert len(_LocalSMTPHandler.received_messages) == 1
            raw_mime = _LocalSMTPHandler.received_messages[0]
            assert "From: TaskFlow <abhayjaiswal919@gmail.com>" in raw_mime
            assert "Reply-To: abhayjaiswal919@gmail.com" in raw_mime
            assert f"To: {dev2.email}" in raw_mime
            parsed_msg = email_stdlib.message_from_string(raw_mime)
            decoded_parts = [
                part.get_payload(decode=True).decode("utf-8", errors="replace")
                for part in parsed_msg.walk()
                if not part.is_multipart() and part.get_payload(decode=True) is not None
            ]
            full_decoded = "\n".join(decoded_parts)
            assert f"/projects/{p1}/issues/{iss['id']}" in full_decoded
            assert "/settings/notifications" in full_decoded

            # Duplicate worker execution MUST NOT send a duplicate email
            d_dup = await execute_notification_email_delivery(org_a, log_id, database_url=TEST_PG_APP_URL)
            assert d_dup["status"] == "SKIPPED_DUPLICATE"
            assert len(_LocalSMTPHandler.received_messages) == 1

            # 2. Simulate SMTP auth failure -> immediate DEAD_LETTER without pointless retries
            fail_backend = InMemoryEmailBackend(fail_with=smtplib.SMTPAuthenticationError(535, b"Bad credentials"))
            set_email_backend_override(fail_backend)
            await pg_client.patch(
                f"/api/v1/organizations/{org_a}/issues/{iss['id']}/status",
                json={"status": "IN_PROGRESS"},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            )
            res_2 = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
            assert res_2["notifications_created"] == 1
            assert res_2["email_jobs_scheduled"] == 1

            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                logs = (
                    await s.execute(
                        select(EmailDeliveryLog).order_by(EmailDeliveryLog.created_at.asc())
                    )
                ).scalars().all()
                assert len(logs) == 2
                auth_fail_log = logs[1]
                assert auth_fail_log.status == "DEAD_LETTER"
                assert auth_fail_log.attempts == 1
                assert auth_fail_log.locked_at is None
                assert auth_fail_log.last_error_code == "smtp_auth_failed"

            # 3. Transient TimeoutError retries -> FAILED on attempt 1 -> DEAD_LETTER at max_retries=2
            fail_backend.fail_with = TimeoutError("SMTP timed out")
            p_upd = await pg_client.patch(
                f"/api/v1/organizations/{org_a}/issues/{iss['id']}",
                json={"priority": "HIGHEST"},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            )
            assert p_upd.status_code == 200, p_upd.text
            res_3 = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
            assert res_3["notifications_created"] == 1

            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                logs = (
                    await s.execute(
                        select(EmailDeliveryLog).order_by(EmailDeliveryLog.created_at.asc())
                    )
                ).scalars().all()
                assert len(logs) == 3
                timeout_log = logs[2]
                assert timeout_log.status == "FAILED"
                assert timeout_log.attempts == 1
                assert timeout_log.locked_at is None
                assert timeout_log.last_error_code == "smtp_timeout"
                timeout_id = str(timeout_log.id)

            d_dead = await execute_notification_email_delivery(
                org_a, timeout_id, database_url=TEST_PG_APP_URL, max_retries=2
            )
            assert d_dead["status"] == "DEAD_LETTER"
            assert d_dead["should_retry"] is False

            # In-app notification STILL intact for dev2 despite SMTP failure
            inbox = (
                await pg_client.get(
                    f"/api/v1/organizations/{org_a}/notifications",
                    headers={"Authorization": f"Bearer {dev2_tok}"},
                )
            ).json()
            assert inbox["total"] == 3
            assert "SUPER-SECRET-APP-PASS-DO-NOT-LOG" not in caplog.text
        finally:
            await app_engine.dispose()
    finally:
        set_email_backend_override(None)
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_stage5d_preferences_privacy_guest_isolation_and_rls(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "true")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()
    mem = InMemoryEmailBackend()
    set_email_backend_override(mem)

    try:
        ctx = await _bootstrap_stage5d(pg_client, pg_clean_db)
        org_a, org_b, p1 = ctx["org_a"], ctx["org_b"], ctx["p1"]
        owner, owner_tok = ctx["owner"]
        dev1, dev1_tok = ctx["dev1"]
        dev2, dev2_tok = ctx["dev2"]
        guest, guest_tok = ctx["guest"]
        _, org_b_tok = ctx["org_b_owner"]

        # 1. dev2 disables in_app ONLY for ISSUE_ASSIGNED while keeping email=True; guest disables email globally
        assert (
            await pg_client.put(
                f"/api/v1/organizations/{org_a}/notification-preferences",
                json={
                    "in_app_enabled": True,
                    "email_enabled": True,
                    "events": {
                        "ISSUE_ASSIGNED": {"in_app": False, "email": True},
                        "ISSUE_PRIORITY_CHANGED": {"in_app": True, "email": False},
                    },
                },
                headers={"Authorization": f"Bearer {dev2_tok}"},
            )
        ).status_code == 200
        assert (
            await pg_client.put(
                f"/api/v1/organizations/{org_a}/notification-preferences",
                json={"in_app_enabled": True, "email_enabled": False, "events": {}},
                headers={"Authorization": f"Bearer {guest_tok}"},
            )
        ).status_code == 200

        # Assign issue to dev2 -> 0 in-app notification (disabled!), 1 email sent to dev2!
        iss = (
            await pg_client.post(
                f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
                json={"summary": "Pref isolation ticket", "issue_type": "TASK", "assignee_id": str(dev2.id)},
                headers={"Authorization": f"Bearer {dev1_tok}"},
            )
        ).json()
        res_assign = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
        assert res_assign["notifications_created"] == 0
        assert res_assign["email_jobs_scheduled"] == 1
        assert len(mem.sent_messages) == 1
        assert mem.sent_messages[0].to_email == dev2.email

        # Priority change -> 1 in-app notification for dev2, 0 email!
        await pg_client.patch(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}",
            json={"priority": "HIGH"},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        res_prio = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
        assert res_prio["notifications_created"] == 1
        assert res_prio["email_jobs_scheduled"] == 0
        assert len(mem.sent_messages) == 1

        # Self-action by dev1 creates neither notification nor email
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Self assigned", "issue_type": "TASK", "assignee_id": str(dev1.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        res_self = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
        assert res_self["notifications_created"] == 0
        assert res_self["email_jobs_scheduled"] == 0

        # Stage 5B rejects mentioning a GUEST inside an INTERNAL comment at API layer (400)
        bad_int = await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
            json={
                "content": "SECRET-INTERNAL-5D-TEXT",
                "visibility": "INTERNAL",
                "mention_user_ids": [str(guest.id)],
            },
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert bad_int.status_code == 400

        # INTERNAL comment mentioning dev2 -> 1 in-app & 1 email to dev2, zero raw secret text leaked
        c_int = await pg_client.post(
            f"/api/v1/organizations/{org_a}/issues/{iss['id']}/comments",
            json={
                "content": "SECRET-INTERNAL-5D-TEXT",
                "visibility": "INTERNAL",
                "mention_user_ids": [str(dev2.id)],
            },
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert c_int.status_code == 201
        res_int = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
        assert res_int["notifications_created"] == 1
        assert res_int["email_jobs_scheduled"] == 1
        assert len(mem.sent_messages) == 2
        latest_email = mem.sent_messages[-1]
        assert latest_email.to_email == dev2.email
        assert "SECRET-INTERNAL-5D-TEXT" not in latest_email.subject
        assert "SECRET-INTERNAL-5D-TEXT" not in latest_email.text_body
        assert "SECRET-INTERNAL-5D-TEXT" not in latest_email.html_body

        # Worker defense-in-depth: even if a guest email delivery log existed for an INTERNAL comment, worker blocks it
        e_guest = create_async_engine(TEST_PG_APP_URL)
        try:
            async with async_sessionmaker(bind=e_guest, class_=AsyncSession, expire_on_commit=False)() as s_guest:
                await set_tenant_context(s_guest, uuid.UUID(org_a))
                g_int_log = EmailDeliveryLog(
                    organization_id=uuid.UUID(org_a),
                    recipient_user_id=guest.id,
                    notification_id=None,
                    actor_user_id=dev1.id,
                    project_id=uuid.UUID(p1),
                    issue_id=uuid.UUID(iss["id"]),
                    comment_id=uuid.UUID(c_int.json()["id"]),
                    visibility="INTERNAL",
                    email_type="COMMENT_MENTIONED",
                    recipient_email=guest.email,
                    subject="Internal check",
                    payload_context_json={"actor_name": "Asha Dev"},
                    status="PENDING",
                    attempts=0,
                    idempotency_key=f"guest-internal-block-{uuid.uuid4().hex}",
                )
                s_guest.add(g_int_log)
                await s_guest.commit()
                g_blocked_id = str(g_int_log.id)
        finally:
            await e_guest.dispose()
        d_guest_int = await execute_notification_email_delivery(org_a, g_blocked_id, database_url=TEST_PG_APP_URL)
        assert d_guest_int["status"] == "DEAD_LETTER"
        assert d_guest_int["error_code"] == "permission_revoked"
        assert len(mem.sent_messages) == 2

        # 2. Admin delivery logs API permissions + email privacy
        logs_owner = await pg_client.get(
            f"/api/v1/organizations/{org_a}/email-delivery-logs",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert logs_owner.status_code == 200
        assert logs_owner.json()["total"] == 3
        assert "dev2.s5d@acme.io" not in logs_owner.text
        assert (
            await pg_client.get(
                f"/api/v1/organizations/{org_a}/email-delivery-logs",
                headers={"Authorization": f"Bearer {dev1_tok}"},
            )
        ).status_code == 403
        assert (
            await pg_client.get(
                f"/api/v1/organizations/{org_a}/email-delivery-logs",
                headers={"Authorization": f"Bearer {guest_tok}"},
            )
        ).status_code == 403
        assert (
            await pg_client.get(
                f"/api/v1/organizations/{org_a}/email-delivery-logs",
                headers={"Authorization": f"Bearer {org_b_tok}"},
            )
        ).status_code == 403

        # 3. Worker revalidation blocks delivery if membership removed after outbox enqueue
        app_engine = create_async_engine(TEST_PG_APP_URL)
        app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                manual_log = EmailDeliveryLog(
                    organization_id=uuid.UUID(org_a),
                    recipient_user_id=dev2.id,
                    notification_id=None,
                    actor_user_id=dev1.id,
                    project_id=uuid.UUID(p1),
                    issue_id=uuid.UUID(iss["id"]),
                    visibility="EXTERNAL",
                    email_type="ISSUE_ASSIGNED",
                    recipient_email=dev2.email,
                    subject="Stale delivery test",
                    payload_context_json={"actor_name": "Asha Dev"},
                    status="PENDING",
                    attempts=0,
                    idempotency_key=f"stale-recheck-{uuid.uuid4().hex}",
                )
                s.add(manual_log)
                await s.commit()
                stale_id = str(manual_log.id)
        finally:
            await app_engine.dispose()

        async with pg_clean_db.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": org_a})
            await conn.execute(
                text("DELETE FROM public.project_memberships WHERE project_id = :pid AND user_id = :uid"),
                {"pid": uuid.UUID(p1), "uid": dev2.id},
            )
        sent_before = len(mem.sent_messages)
        d_revoked = await execute_notification_email_delivery(org_a, stale_id, database_url=TEST_PG_APP_URL)
        assert d_revoked["status"] == "DEAD_LETTER"
        assert d_revoked["error_code"] == "permission_revoked"
        assert len(mem.sent_messages) == sent_before

        # 4. PostgreSQL FORCE RLS on email_delivery_logs
        async with pg_clean_db.connect() as conn:
            rls = (
                await conn.execute(
                    text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'email_delivery_logs'")
                )
            ).one()
            assert rls == (True, True)

        app_engine2 = create_async_engine(TEST_PG_APP_URL)
        app_factory2 = async_sessionmaker(bind=app_engine2, class_=AsyncSession, expire_on_commit=False)
        try:
            async with app_factory2() as s:
                assert (await s.execute(select(EmailDeliveryLog))).scalars().all() == []
                await set_tenant_context(s, uuid.UUID(org_b))
                assert (await s.execute(select(EmailDeliveryLog))).scalars().all() == []
                with pytest.raises(Exception):
                    async with s.begin_nested():
                        await s.execute(
                            text(
                                "INSERT INTO public.email_delivery_logs "
                                "(id, organization_id, recipient_user_id, project_id, issue_id, visibility, email_type, "
                                "recipient_email, subject, payload_context_json, status, attempts, idempotency_key, created_at, updated_at) "
                                "VALUES (:id, :oa, :u, :p, :i, 'EXTERNAL', 'ISSUE_ASSIGNED', 'x@y.com', 's', '{}'::json, 'PENDING', 0, 'k', now(), now())"
                            ),
                            {"id": uuid.uuid4(), "oa": uuid.UUID(org_a), "u": dev2.id, "p": uuid.UUID(p1), "i": uuid.UUID(iss["id"])},
                        )
                await clear_tenant_context(s)

            # 5. DB transaction rollback does not leave orphan EmailDeliveryLog rows
            rb_id = uuid.uuid4()
            rb_key = f"rollback-{rb_id.hex}"
            async with app_factory2() as s_rb:
                await set_tenant_context(s_rb, uuid.UUID(org_a))
                s_rb.add(
                    EmailDeliveryLog(
                        id=rb_id,
                        organization_id=uuid.UUID(org_a),
                        recipient_user_id=dev1.id,
                        notification_id=None,
                        actor_user_id=owner.id,
                        project_id=uuid.UUID(p1),
                        issue_id=uuid.UUID(iss["id"]),
                        visibility="EXTERNAL",
                        email_type="ISSUE_ASSIGNED",
                        recipient_email=dev1.email,
                        subject="Rollback test",
                        payload_context_json={"actor_name": "Owner"},
                        status="PENDING",
                        attempts=0,
                        idempotency_key=rb_key,
                    )
                )
                await s_rb.flush()
                await s_rb.rollback()

            async with app_factory2() as s_chk:
                await set_tenant_context(s_chk, uuid.UUID(org_a))
                found = (
                    await s_chk.execute(select(EmailDeliveryLog).where(EmailDeliveryLog.idempotency_key == rb_key))
                ).scalar_one_or_none()
                assert found is None
        finally:
            await app_engine2.dispose()
    finally:
        set_email_backend_override(None)


@pytest.mark.asyncio
async def test_stage5d_recovery_lease_concurrency_and_post_commit_dispatch_failure(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "true")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()

    # Check Beat schedule & SECURITY DEFINER ACLs
    assert "recover-email-delivery-logs-every-60s" in celery_app.conf.beat_schedule
    assert (
        celery_app.conf.beat_schedule["recover-email-delivery-logs-every-60s"]["task"]
        == "taskflow.email.recover_pending"
    )
    assert celery_app.conf.task_routes["taskflow.email.*"]["queue"] == "email"

    ctx = await _bootstrap_stage5d(pg_client, pg_clean_db)
    org_a, org_b, p1 = ctx["org_a"], ctx["org_b"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, _ = ctx["dev2"]

    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Recovery & Lease check", "issue_type": "TASK", "assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    # 1. Verify SECURITY DEFINER function ACLs (taskflow_app/PUBLIC denied; taskflow_rls_fn owns; superadmin lacks table grant)
    async with pg_clean_db.connect() as conn:
        fn_owner = (
            await conn.execute(
                text(
                    "SELECT r.rolname, p.prosecdef "
                    "FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                    "WHERE p.proname = 'tf_worker_pending_email_logs_orgs'"
                )
            )
        ).one()
        assert fn_owner[0] == "taskflow_rls_fn" and fn_owner[1] is True

        can_app_exec = (
            await conn.execute(
                text(
                    "SELECT has_function_privilege('taskflow_app', 'public.tf_worker_pending_email_logs_orgs(timestamptz)', 'EXECUTE'), "
                    "has_function_privilege('public', 'public.tf_worker_pending_email_logs_orgs(timestamptz)', 'EXECUTE'), "
                    "has_table_privilege('taskflow_superadmin', 'public.email_delivery_logs', 'SELECT')"
                )
            )
        ).one()
        assert tuple(can_app_exec) == (False, False, False)

    # 2. Failed post-commit Celery dispatch leaves PENDING log -> Beat sweep recovers & delivers once
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    set_email_backend_override(None)

    def _broken_delay(*_a, **_kw):
        raise ConnectionError("Redis broker offline")

    monkeypatch.setattr(worker_tasks.send_notification_email_task, "delay", _broken_delay)
    res_outbox = await execute_notification_outbox_for_org(org_a, database_url=TEST_PG_APP_URL)
    assert res_outbox["email_jobs_scheduled"] == 1

    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    mem = InMemoryEmailBackend()
    set_email_backend_override(mem)
    try:
        sweep1 = await execute_email_delivery_recovery_sweep(
            app_db_url=TEST_PG_APP_URL,
            sa_db_url=TEST_PG_SUPERADMIN_URL,
        )
        assert sweep1["discovered_orgs"] == 1
        assert sweep1["dispatched_total"] == 1
        assert len(mem.sent_messages) == 1

        # Running sweep again ignores SENT rows (0 rediscovered, still 1 email sent)
        sweep_sent = await execute_email_delivery_recovery_sweep(
            app_db_url=TEST_PG_APP_URL,
            sa_db_url=TEST_PG_SUPERADMIN_URL,
        )
        assert sweep_sent["discovered_orgs"] == 0
        assert len(mem.sent_messages) == 1

        # 3. Unexpired PROCESSING lease skips duplicate, while expired PROCESSING lease recovers cleanly
        app_engine = create_async_engine(TEST_PG_APP_URL)
        app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                now = utc_now()
                in_flight_id = uuid.uuid4()
                stale_id = uuid.uuid4()
                dead_id = uuid.uuid4()
                future_failed_id = uuid.uuid4()
                s.add_all(
                    [
                        EmailDeliveryLog(
                            id=in_flight_id,
                            organization_id=uuid.UUID(org_a),
                            recipient_user_id=dev2.id,
                            notification_id=None,
                            actor_user_id=dev1.id,
                            project_id=uuid.UUID(p1),
                            issue_id=uuid.UUID(iss["id"]),
                            visibility="EXTERNAL",
                            email_type="ISSUE_ASSIGNED",
                            recipient_email=dev2.email,
                            subject="In flight check",
                            payload_context_json={"actor_name": "Asha"},
                            status="PROCESSING",
                            locked_at=now - timedelta(seconds=5),
                            available_at=now - timedelta(seconds=5),
                            attempts=1,
                            idempotency_key=build_outbox_idempotency_key("lease-fresh", in_flight_id),
                        ),
                        EmailDeliveryLog(
                            id=stale_id,
                            organization_id=uuid.UUID(org_a),
                            recipient_user_id=dev2.id,
                            notification_id=None,
                            actor_user_id=dev1.id,
                            project_id=uuid.UUID(p1),
                            issue_id=uuid.UUID(iss["id"]),
                            visibility="EXTERNAL",
                            email_type="ISSUE_ASSIGNED",
                            recipient_email=dev2.email,
                            subject="Stale lease check",
                            payload_context_json={"actor_name": "Asha"},
                            status="PROCESSING",
                            locked_at=now - timedelta(seconds=500),
                            available_at=now - timedelta(seconds=500),
                            attempts=1,
                            idempotency_key=build_outbox_idempotency_key("lease-stale", stale_id),
                        ),
                        EmailDeliveryLog(
                            id=dead_id,
                            organization_id=uuid.UUID(org_a),
                            recipient_user_id=dev2.id,
                            notification_id=None,
                            actor_user_id=dev1.id,
                            project_id=uuid.UUID(p1),
                            issue_id=uuid.UUID(iss["id"]),
                            visibility="EXTERNAL",
                            email_type="ISSUE_ASSIGNED",
                            recipient_email=dev2.email,
                            subject="Dead check",
                            payload_context_json={"actor_name": "Asha"},
                            status="DEAD_LETTER",
                            locked_at=None,
                            available_at=now - timedelta(seconds=500),
                            attempts=5,
                            last_error_code="smtp_auth_failed",
                            idempotency_key=build_outbox_idempotency_key("dead-never", dead_id),
                        ),
                        EmailDeliveryLog(
                            id=future_failed_id,
                            organization_id=uuid.UUID(org_a),
                            recipient_user_id=dev2.id,
                            notification_id=None,
                            actor_user_id=dev1.id,
                            project_id=uuid.UUID(p1),
                            issue_id=uuid.UUID(iss["id"]),
                            visibility="EXTERNAL",
                            email_type="ISSUE_ASSIGNED",
                            recipient_email=dev2.email,
                            subject="Future backoff check",
                            payload_context_json={"actor_name": "Asha"},
                            status="FAILED",
                            locked_at=None,
                            available_at=now + timedelta(seconds=600),
                            attempts=1,
                            last_error_code="smtp_timeout",
                            idempotency_key=build_outbox_idempotency_key("future-fail", future_failed_id),
                        ),
                    ]
                )
                await s.commit()

            # Unexpired lease skips delivery cleanly
            res_in_flight = await execute_notification_email_delivery(
                org_a, str(in_flight_id), database_url=TEST_PG_APP_URL, lease_seconds=120
            )
            assert res_in_flight["status"] == "SKIPPED_IN_FLIGHT"
            assert len(mem.sent_messages) == 1

            # Recovery sweep only reclaims stale_id (not in_flight_id, not dead_id, not future_failed_id)
            sweep2 = await execute_email_delivery_recovery_sweep(
                stale_lease_seconds=120,
                app_db_url=TEST_PG_APP_URL,
                sa_db_url=TEST_PG_SUPERADMIN_URL,
            )
            assert sweep2["recovered_stale_total"] == 1
            assert sweep2["dispatched_total"] == 1
            assert len(mem.sent_messages) == 2

            # Disabled notifications prevents recovery dispatch
            monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "false")
            get_settings.cache_clear()
            set_email_backend_override(None)
            sweep_disabled = await execute_email_delivery_recovery_sweep(
                stale_lease_seconds=120,
                app_db_url=TEST_PG_APP_URL,
                sa_db_url=TEST_PG_SUPERADMIN_URL,
            )
            assert sweep_disabled["skipped"] == "email_notifications_disabled"
            monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "true")
            get_settings.cache_clear()

            # 4. Concurrent tasks cannot both send for the same PENDING log
            entered = threading.Event()
            release = threading.Event()
            concurrent_sent: list[EmailMessage] = []

            class _SlowRaceBackend:
                def send(self, msg: EmailMessage):
                    entered.set()
                    release.wait(timeout=3.0)
                    concurrent_sent.append(msg)
                    from app.integrations.email import EmailDeliveryResult
                    return EmailDeliveryResult(status="SENT", message_id="<race-1@taskflow.test>")

            set_email_backend_override(_SlowRaceBackend())
            race_id = uuid.uuid4()
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                s.add(
                    EmailDeliveryLog(
                        id=race_id,
                        organization_id=uuid.UUID(org_a),
                        recipient_user_id=dev2.id,
                        notification_id=None,
                        actor_user_id=dev1.id,
                        project_id=uuid.UUID(p1),
                        issue_id=uuid.UUID(iss["id"]),
                        visibility="EXTERNAL",
                        email_type="ISSUE_ASSIGNED",
                        recipient_email=dev2.email,
                        subject="Race check",
                        payload_context_json={"actor_name": "Asha"},
                        status="PENDING",
                        locked_at=None,
                        available_at=utc_now(),
                        attempts=0,
                        idempotency_key=build_outbox_idempotency_key("race", race_id),
                    )
                )
                await s.commit()

            t1 = asyncio.create_task(
                execute_notification_email_delivery(org_a, str(race_id), database_url=TEST_PG_APP_URL)
            )
            await asyncio.to_thread(entered.wait, 2.0)
            t2 = asyncio.create_task(
                execute_notification_email_delivery(org_a, str(race_id), database_url=TEST_PG_APP_URL)
            )
            r2 = await t2
            assert r2["status"] in ("SKIPPED_IN_FLIGHT", "SKIPPED_DUPLICATE")
            release.set()
            r1 = await t1
            assert r1["status"] == "SENT"
            assert len(concurrent_sent) == 1

            # Cross-tenant sweep isolation: org_b has 0 logs
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_b))
                assert (await s.execute(select(EmailDeliveryLog))).scalars().all() == []
        finally:
            await app_engine.dispose()
    finally:
        set_email_backend_override(None)


@pytest.mark.asyncio
async def test_stage5d_smtp_classification_db_retries_and_at_least_once(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    # 1. Exhaustive permanent vs transient SMTP exception classification unit checks
    assert classify_smtp_exception(smtplib.SMTPAuthenticationError(535, b"Bad")) == (True, "smtp_auth_failed")
    assert classify_smtp_exception(
        smtplib.SMTPRecipientsRefused({"u@x.io": (550, b"5.1.1 Unknown user")})
    ) == (True, "smtp_recipient_rejected_5xx")
    assert classify_smtp_exception(
        smtplib.SMTPRecipientsRefused({"u@x.io": (450, b"4.2.1 Mailbox busy")})
    ) == (False, "smtp_recipient_4xx_temporary")
    assert classify_smtp_exception(smtplib.SMTPSenderRefused(550, b"Rejected", "a@b.com")) == (
        True,
        "smtp_sender_rejected_5xx",
    )
    assert classify_smtp_exception(smtplib.SMTPDataError(451, b"Try later")) == (False, "smtp_4xx_temporary")
    assert classify_smtp_exception(smtplib.SMTPDataError(554, b"Spam rejected")) == (True, "smtp_permanent_5xx")
    assert classify_smtp_exception(smtplib.SMTPServerDisconnected("bye")) == (
        False,
        "smtp_server_disconnected",
    )
    assert classify_smtp_exception(TimeoutError("timeout")) == (False, "smtp_timeout")
    assert classify_smtp_exception(OSError("network unreachable")) == (False, "smtp_network_error")
    assert classify_smtp_exception(ValueError("bad address")) == (True, "invalid_recipient_address")

    ctx = await _bootstrap_stage5d(pg_client, pg_clean_db)
    org_a, p1 = ctx["org_a"], ctx["p1"]
    dev1, dev1_tok = ctx["dev1"]
    dev2, _ = ctx["dev2"]
    iss = (
        await pg_client.post(
            f"/api/v1/organizations/{org_a}/projects/{p1}/issues",
            json={"summary": "Classification & DB retry check", "issue_type": "BUG", "assignee_id": str(dev2.id)},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
    ).json()

    # 2. Permanent 550 vs transient 451 behavior in worker
    monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "true")
    get_settings.cache_clear()
    app_engine = create_async_engine(TEST_PG_APP_URL)
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with app_factory() as s:
            await set_tenant_context(s, uuid.UUID(org_a))
            perm_id = uuid.uuid4()
            temp_id = uuid.uuid4()
            s.add_all(
                [
                    EmailDeliveryLog(
                        id=perm_id,
                        organization_id=uuid.UUID(org_a),
                        recipient_user_id=dev2.id,
                        notification_id=None,
                        actor_user_id=dev1.id,
                        project_id=uuid.UUID(p1),
                        issue_id=uuid.UUID(iss["id"]),
                        visibility="EXTERNAL",
                        email_type="ISSUE_ASSIGNED",
                        recipient_email=dev2.email,
                        subject="550 check",
                        payload_context_json={"actor_name": "Asha"},
                        status="PENDING",
                        available_at=utc_now(),
                        attempts=0,
                        idempotency_key=build_outbox_idempotency_key("perm-550", perm_id),
                    ),
                    EmailDeliveryLog(
                        id=temp_id,
                        organization_id=uuid.UUID(org_a),
                        recipient_user_id=dev2.id,
                        notification_id=None,
                        actor_user_id=dev1.id,
                        project_id=uuid.UUID(p1),
                        issue_id=uuid.UUID(iss["id"]),
                        visibility="EXTERNAL",
                        email_type="ISSUE_ASSIGNED",
                        recipient_email=dev2.email,
                        subject="451 check",
                        payload_context_json={"actor_name": "Asha"},
                        status="PENDING",
                        available_at=utc_now(),
                        attempts=0,
                        idempotency_key=build_outbox_idempotency_key("temp-451", temp_id),
                    ),
                ]
            )
            await s.commit()

        set_email_backend_override(
            InMemoryEmailBackend(fail_with=smtplib.SMTPRecipientsRefused({dev2.email: (550, b"5.1.1 No user")}))
        )
        res_550 = await execute_notification_email_delivery(org_a, str(perm_id), database_url=TEST_PG_APP_URL)
        assert res_550["status"] == "DEAD_LETTER"
        assert res_550["should_retry"] is False
        assert res_550["error_code"] == "smtp_recipient_rejected_5xx"

        set_email_backend_override(
            InMemoryEmailBackend(fail_with=smtplib.SMTPDataError(451, b"4.7.1 Try again later"))
        )
        res_451 = await execute_notification_email_delivery(org_a, str(temp_id), database_url=TEST_PG_APP_URL)
        assert res_451["status"] == "FAILED"
        assert res_451["should_retry"] is True
        assert res_451["error_code"] == "smtp_4xx_temporary"

        # 3. DB startup transient retry vs permanent non-retry in send_notification_email_task
        retry_calls = []

        async def _flaky_db(*_a, **_kw):
            raise OperationalError("SELECT 1", {}, Exception("connection reset"))

        monkeypatch.setattr(worker_tasks, "execute_notification_email_delivery", _flaky_db)

        class _RetrySentinel(Exception):
            pass

        def _capture_retry(*_a, **kw):
            retry_calls.append(kw)
            raise _RetrySentinel("retried")

        monkeypatch.setattr(send_notification_email_task, "retry", _capture_retry)
        with pytest.raises(_RetrySentinel):
            await asyncio.to_thread(send_notification_email_task, org_a, str(temp_id))
        assert len(retry_calls) == 1
        assert retry_calls[0]["max_retries"] == get_settings().EMAIL_MAX_RETRIES - 1

        async def _perm_bad_arg(*_a, **_kw):
            raise ValueError("malformed_uuid_input")

        monkeypatch.setattr(worker_tasks, "execute_notification_email_delivery", _perm_bad_arg)
        with pytest.raises(ValueError, match="malformed_uuid_input"):
            await asyncio.to_thread(send_notification_email_task, org_a, "not-a-uuid")
        assert len(retry_calls) == 1  # Not retried on permanent ValueError

        # 4. SMTP accepts (250 OK) then post-send DB commit fails -> proves at-least-once resend on stale recovery
        monkeypatch.undo()
        monkeypatch.setenv("EMAIL_NOTIFICATIONS_ENABLED", "true")
        monkeypatch.setenv("EMAIL_BACKEND", "smtp")
        get_settings.cache_clear()

        _LocalSMTPHandler.received_messages = []
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _LocalSMTPHandler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
            monkeypatch.setenv("SMTP_PORT", str(port))
            monkeypatch.setenv("SMTP_USERNAME", "")
            monkeypatch.setenv("SMTP_PASSWORD", "test-secret")
            monkeypatch.setenv("SMTP_USE_TLS", "false")
            monkeypatch.setenv("SMTP_USE_SSL", "false")
            get_settings.cache_clear()
            set_email_backend_override(None)

            alo_id = uuid.uuid4()
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                s.add(
                    EmailDeliveryLog(
                        id=alo_id,
                        organization_id=uuid.UUID(org_a),
                        recipient_user_id=dev2.id,
                        notification_id=None,
                        actor_user_id=dev1.id,
                        project_id=uuid.UUID(p1),
                        issue_id=uuid.UUID(iss["id"]),
                        visibility="EXTERNAL",
                        email_type="ISSUE_ASSIGNED",
                        recipient_email=dev2.email,
                        subject="At least once proof",
                        payload_context_json={"actor_name": "Asha"},
                        status="PENDING",
                        available_at=utc_now(),
                        attempts=0,
                        idempotency_key=build_outbox_idempotency_key("at-least-once", alo_id),
                    )
                )
                await s.commit()

            # Inject transient OperationalError on 2nd session.commit() (after SMTP succeeded)
            orig_commit = AsyncSession.commit
            commit_calls = 0

            async def _fail_second_commit(self):
                nonlocal commit_calls
                commit_calls += 1
                if commit_calls == 2:
                    raise OperationalError("COMMIT", {}, Exception("DB dropped after SMTP 250 OK"))
                return await orig_commit(self)

            monkeypatch.setattr(AsyncSession, "commit", _fail_second_commit)
            with pytest.raises(OperationalError):
                await execute_notification_email_delivery(org_a, str(alo_id), database_url=TEST_PG_APP_URL)
            monkeypatch.setattr(AsyncSession, "commit", orig_commit)

            assert len(_LocalSMTPHandler.received_messages) == 1
            # Backdate locked_at to simulate expired PROCESSING lease recovery, then dispatch through recovery sweep using real local SMTP backend
            set_email_backend_override(
                SMTPEmailBackend(host="127.0.0.1", port=port, use_tls=False, use_ssl=False)
            )
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                row = (
                    await s.execute(select(EmailDeliveryLog).where(EmailDeliveryLog.id == alo_id))
                ).scalar_one()
                assert row.status == "PROCESSING"
                row.locked_at = utc_now() - timedelta(seconds=500)
                await s.commit()

            sweep_alo = await execute_email_delivery_recovery_sweep(
                stale_lease_seconds=120,
                app_db_url=TEST_PG_APP_URL,
                sa_db_url=TEST_PG_SUPERADMIN_URL,
            )
            assert sweep_alo["recovered_stale_total"] == 1
            assert sweep_alo["dispatched_total"] == 1
            # At-least-once: recovery delivers cleanly and marks SENT (2nd SMTP transmission expected after DB drop)
            assert len(_LocalSMTPHandler.received_messages) == 2
            async with app_factory() as s:
                await set_tenant_context(s, uuid.UUID(org_a))
                final_row = (
                    await s.execute(select(EmailDeliveryLog).where(EmailDeliveryLog.id == alo_id))
                ).scalar_one()
                assert final_row.status == "SENT"
                assert final_row.locked_at is None
                assert final_row.sent_at is not None
        finally:
            server.shutdown()
            server.server_close()
    finally:
        set_email_backend_override(None)
        await app_engine.dispose()
