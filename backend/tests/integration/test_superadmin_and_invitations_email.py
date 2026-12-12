from datetime import datetime, timedelta, timezone
import logging
import socketserver
import threading
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError
from app.integrations.email import (
    EmailMessage,
    InMemoryEmailBackend,
    SMTPEmailBackend,
    set_email_backend_override,
)
from app.modules.auth.bootstrap import (
    bootstrap_primary_superadmin,
    issue_bootstrap_verification_token,
)
from app.modules.auth.models import User
from app.workers.tasks import deliver_invitation_email_sync
from tests.conftest import TEST_PG_APP_URL, create_user_direct


@pytest.mark.asyncio
async def test_primary_superadmin_bootstrap_security_and_rls(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    monkeypatch.setenv("TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL", "abhayjaiswal919@gmail.com")
    monkeypatch.setenv("BOOTSTRAP_SUPERADMIN_REQUIRE_VERIFIED_EMAIL", "true")
    get_settings.cache_clear()

    try:
        # 1. Public registration with bootstrap email MUST NOT grant is_superadmin
        reg_res = await pg_client.post(
            "/api/v1/auth/register",
            json={
                "email": "abhayjaiswal919@gmail.com",
                "password": "StrongPrimaryPass123!",
                "full_name": "Abhay Jaiswal",
            },
        )
        assert reg_res.status_code == 201, reg_res.text
        user_data = reg_res.json()["user"]
        assert user_data["is_superadmin"] is False
        user_tok = reg_res.json()["access_token"]

        # Unrelated user cannot update email or is_superadmin via PATCH /users/me
        other = await create_user_direct(
            pg_clean_db, email="attacker@acme.io", full_name="Attacker User"
        )
        other_login = await pg_client.post(
            "/api/v1/auth/login",
            json={"email": other.email, "password": "EnterprisePass123"},
        )
        other_tok = other_login.json()["access_token"]
        forged_profile = await pg_client.patch(
            "/api/v1/users/me",
            json={"email": "abhayjaiswal919@gmail.com", "is_superadmin": True},
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        assert forged_profile.status_code == 422

        # Non-superadmin registering bootstrap email still cannot create organizations
        org_denied = await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Premature Org", "slug": "premature-org", "owner_user_id": user_data["id"]},
            headers={"Authorization": f"Bearer {user_tok}"},
        )
        assert org_denied.status_code == 403

        factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
        async with factory() as db:
            # 2. Unverified email ownership cannot activate SUPER_ADMIN
            with pytest.raises(ForbiddenError) as exc_unv:
                await bootstrap_primary_superadmin(
                    db,
                    email="abhayjaiswal919@gmail.com",
                    verified_email_ownership=False,
                )
            assert exc_unv.value.code == "bootstrap_email_unverified"

            # 3. Unrelated user cannot be bootstrapped
            with pytest.raises(ForbiddenError) as exc_mis:
                await bootstrap_primary_superadmin(
                    db,
                    email="attacker@acme.io",
                    verified_email_ownership=True,
                )
            assert exc_mis.value.code == "bootstrap_email_mismatch"

            # 4. First-time creation without explicit password prohibited
            # Delete user temporarily via SQL or test non-existent email edge: update config temporarily
            with pytest.raises(ForbiddenError):
                await bootstrap_primary_superadmin(
                    db,
                    email="abhayjaiswal919@gmail.com",
                    verification_token="forged.jwt.token",
                )

            # 5. Valid signed verification token activates primary Super Admin securely
            vtok = issue_bootstrap_verification_token("abhayjaiswal919@gmail.com")
            activated_user, created_new = await bootstrap_primary_superadmin(
                db,
                email="abhayjaiswal919@gmail.com",
                verification_token=vtok,
            )
            assert created_new is False
            assert activated_user.is_superadmin is True

        # 6. First-time creation requires strong explicit password
        monkeypatch.setenv("TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL", "firsttime.sa@gmail.com")
        get_settings.cache_clear()
        async with factory() as db:
            with pytest.raises(AppError) as exc_pw:
                await bootstrap_primary_superadmin(
                    db,
                    email="firsttime.sa@gmail.com",
                    verified_email_ownership=True,
                )
            assert exc_pw.value.code == "bootstrap_password_required"

        # 7. Activated abhayjaiswal919@gmail.com logs in and creates org; RLS remains intact
        sa_login = await pg_client.post(
            "/api/v1/auth/login",
            json={"email": "abhayjaiswal919@gmail.com", "password": "StrongPrimaryPass123!"},
        )
        assert sa_login.status_code == 200
        assert sa_login.json()["user"]["is_superadmin"] is True
        sa_tok = sa_login.json()["access_token"]

        org_ok = await pg_client.post(
            "/api/v1/organizations",
            json={
                "name": "Primary Workspace",
                "slug": f"primary-ws-{uuid.uuid4().hex[:5]}",
                "owner_user_id": other.id.hex if False else str(other.id),
            },
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
        assert org_ok.status_code == 201, org_ok.text

        # Confirm PostgreSQL fail-closed RLS under taskflow_app (NOBYPASSRLS)
        from sqlalchemy.ext.asyncio import create_async_engine

        app_engine = create_async_engine(TEST_PG_APP_URL, future=True)
        try:
            async with async_sessionmaker(bind=app_engine, class_=AsyncSession)() as app_db:
                cnt = (await app_db.execute(text("SELECT count(*) FROM organizations"))).scalar_one()
                assert cnt == 0
        finally:
            await app_engine.dispose()
    finally:
        get_settings.cache_clear()


class _RecordingSMTPHandler(socketserver.StreamRequestHandler):
    received_data: list[str] = []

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
                    self.__class__.received_data.append("".join(buf))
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


@pytest.mark.asyncio
async def test_invitation_email_sender_templates_auth_and_smtp(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, real_redis, monkeypatch, caplog
):
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("SMTP_FROM_EMAIL", "abhayjaiswal919@gmail.com")
    monkeypatch.setenv("SMTP_FROM_NAME", "TaskFlow")
    monkeypatch.setenv("SMTP_REPLY_TO", "abhayjaiswal919@gmail.com")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()

    mem_email = InMemoryEmailBackend()
    set_email_backend_override(mem_email)

    try:
        sa = await create_user_direct(
            pg_clean_db, email="sa.inv@taskflow.io", full_name="SA Invite", is_superadmin=True
        )
        owner = await create_user_direct(pg_clean_db, email="owner.inv@acme.io", full_name="Owner Invite")
        guest = await create_user_direct(pg_clean_db, email="guest.inv@client.io", full_name="Guest Invite")

        sa_tok = (
            await pg_client.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"})
        ).json()["access_token"]
        owner_tok = (
            await pg_client.post("/api/v1/auth/login", json={"email": owner.email, "password": "EnterprisePass123"})
        ).json()["access_token"]
        guest_tok = (
            await pg_client.post("/api/v1/auth/login", json={"email": guest.email, "password": "EnterprisePass123"})
        ).json()["access_token"]

        org_id = (
            await pg_client.post(
                "/api/v1/organizations",
                json={"name": "Mail Org <Demo>", "slug": f"mail-org-{uuid.uuid4().hex[:5]}", "owner_user_id": str(owner.id)},
                headers={"Authorization": f"Bearer {sa_tok}"},
            )
        ).json()["id"]

        team = (
            await pg_client.post(
                f"/api/v1/organizations/{org_id}/teams",
                json={"name": "Core Platform"},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        ).json()

        proj = (
            await pg_client.post(
                f"/api/v1/organizations/{org_id}/projects",
                json={"key": "MAIL", "name": "Mailer Project"},
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
        ).json()

        # 1. Organization invitation -> triggers TaskFlow <abhayjaiswal919@gmail.com> email
        org_inv = await pg_client.post(
            f"/api/v1/organizations/{org_id}/invitations",
            json={"email": "newmember@acme.io", "role": "MEMBER", "team_id": team["id"], "expires_in_hours": 48},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert org_inv.status_code == 201, org_inv.text
        org_inv_data = org_inv.json()

        # 2. Project / Guest invitation -> triggers TaskFlow <abhayjaiswal919@gmail.com> email
        proj_inv = await pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj['id']}/invitations",
            json={"email": guest.email, "role": "GUEST", "expires_in_hours": 24},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert proj_inv.status_code == 201, proj_inv.text
        proj_inv_data = proj_inv.json()

        assert len(mem_email.sent_messages) == 2
        for msg in mem_email.sent_messages:
            assert msg.from_email == "abhayjaiswal919@gmail.com"
            assert msg.from_name == "TaskFlow"
            assert msg.reply_to == "abhayjaiswal919@gmail.com"
            assert msg.subject == "You're invited to join TaskFlow"
            assert "Accept Invitation" in msg.html_body
            assert "Invited by: Owner Invite" in msg.text_body
            assert "tracking" not in msg.text_body.lower()

        # Verify HTML escaping and team link
        assert "Mail Org &lt;Demo&gt;" in mem_email.sent_messages[0].html_body
        assert "Core Platform Team" in mem_email.sent_messages[0].text_body
        assert f"type=org&token={org_inv_data['invitation_token']}" in mem_email.sent_messages[0].text_body
        assert f"type=project&token={proj_inv_data['invitation_token']}" in mem_email.sent_messages[1].text_body

        # Raw invitation tokens must never appear in logs
        assert org_inv_data["invitation_token"] not in caplog.text
        assert proj_inv_data["invitation_token"] not in caplog.text

        # Idempotent worker re-delivery does not duplicate email
        dup = deliver_invitation_email_sync(
            invitation_id=org_inv_data["id"],
            invitation_kind="team",
            recipient_email="newmember@acme.io",
            target_name="Mail Org <Demo>",
            inviter_name="Owner Invite",
            assigned_role="MEMBER",
            raw_token=org_inv_data["invitation_token"],
        )
        assert dup["status"] == "SKIPPED_DUPLICATE"
        assert len(mem_email.sent_messages) == 2

        # Wrong authenticated user cannot accept guest invite (email mismatch -> 403)
        wrong_user = await create_user_direct(pg_clean_db, email="wrong@client.io", full_name="Wrong User")
        wrong_tok = (
            await pg_client.post("/api/v1/auth/login", json={"email": wrong_user.email, "password": "EnterprisePass123"})
        ).json()["access_token"]
        mismatch = await pg_client.post(
            f"/api/v1/invitations/projects/{proj_inv_data['invitation_token']}/accept",
            headers={"Authorization": f"Bearer {wrong_tok}"},
        )
        assert mismatch.status_code == 403

        # Valid guest accepts once; single-use prevents replay
        accept_ok = await pg_client.post(
            f"/api/v1/invitations/projects/{proj_inv_data['invitation_token']}/accept",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert accept_ok.status_code == 200
        replay = await pg_client.post(
            f"/api/v1/invitations/projects/{proj_inv_data['invitation_token']}/accept",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert replay.status_code == 400

        # Real SMTP protocol test against local recording SMTP server (and unconfigured Gmail safety check)
        unconf_gmail = SMTPEmailBackend(host="smtp.gmail.com", port=587, username="abhayjaiswal919@gmail.com", password="", use_tls=True)
        res_skip = unconf_gmail.send(mem_email.sent_messages[0])
        assert res_skip.status == "SKIPPED_UNCONFIGURED"

        _RecordingSMTPHandler.received_data = []
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), _RecordingSMTPHandler) as srv:
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                local_smtp = SMTPEmailBackend(host="127.0.0.1", port=port, use_tls=False)
                res_sent = local_smtp.send(mem_email.sent_messages[0])
                assert res_sent.status == "SENT"
            finally:
                srv.shutdown()

        assert len(_RecordingSMTPHandler.received_data) == 1
        wire_msg = _RecordingSMTPHandler.received_data[0]
        assert "From: TaskFlow <abhayjaiswal919@gmail.com>" in wire_msg
        assert "Reply-To: abhayjaiswal919@gmail.com" in wire_msg
        assert "To: newmember@acme.io" in wire_msg
    finally:
        set_email_backend_override(None)
        get_settings.cache_clear()
