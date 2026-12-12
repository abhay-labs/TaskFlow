from datetime import timedelta
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from app.core.security import create_access_token, hash_password
from app.database.session import clear_tenant_context, set_tenant_context
from app.modules.auth.models import User
from app.modules.notifications.audit import record_audit_event
from app.modules.notifications.models import AuditEvent
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.teams.models import Team
from app.workers.tasks import execute_tenant_org_digest
from tests.conftest import (
    TEST_PG_ADMIN_URL,
    TEST_PG_APP_URL,
    TEST_PG_SUPERADMIN_URL,
    create_user_direct,
)


async def _seed_two_tenants(app_engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    team_a = uuid.uuid4()
    team_b = uuid.uuid4()
    user_id = uuid.uuid4()
    async with app_factory() as s:
        s.add(
            User(
                id=user_id,
                email="rls.seed@taskflow.io",
                full_name="RLS Seed",
                password_hash=hash_password("EnterprisePass123"),
            )
        )
        await set_tenant_context(s, org_a)
        s.add(Organization(id=org_a, name="Tenant A", slug="tenant-a"))
        await s.flush()
        s.add(OrganizationMembership(organization_id=org_a, user_id=user_id, role="ORG_OWNER"))
        s.add(Team(id=team_a, organization_id=org_a, name="Team Alpha"))
        await record_audit_event(
            s, action="SEED_A", resource_type="org", organization_id=org_a, actor_id=user_id
        )
        await s.commit()

        await set_tenant_context(s, org_b)
        s.add(Organization(id=org_b, name="Tenant B", slug="tenant-b"))
        await s.flush()
        s.add(Team(id=team_b, organization_id=org_b, name="Team Beta"))
        await s.commit()
    return org_a, org_b, team_a, team_b


@pytest.mark.asyncio
async def test_postgres_rls_roles_policies_and_function_acls(pg_clean_db: AsyncEngine):
    async with pg_clean_db.connect() as conn:
        roles = {
            r[0]: r[1:]
            for r in (
                await conn.execute(
                    text(
                        "SELECT rolname, rolsuper, rolbypassrls, rolcanlogin "
                        "FROM pg_roles WHERE rolname IN ('taskflow_app','taskflow_superadmin','taskflow_rls_fn')"
                    )
                )
            ).all()
        }
        assert roles["taskflow_app"] == (False, False, True)
        assert roles["taskflow_superadmin"] == (False, False, True)
        assert roles["taskflow_rls_fn"] == (False, True, False)

        # Verify ENABLE + FORCE ROW LEVEL SECURITY on all 10 tenant tables and NO GUC bypass
        rls_tables = (
            await conn.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname IN ("
                    "'organizations','organization_settings','organization_memberships',"
                    "'organization_invitations','teams','team_members','projects',"
                    "'project_memberships','project_invitations','audit_events')"
                )
            )
        ).all()
        assert len(rls_tables) == 10
        for name, enabled, forced in rls_tables:
            assert enabled is True, f"RLS not enabled on {name}"
            assert forced is True, f"FORCE RLS not enabled on {name}"

        policies = (
            await conn.execute(
                text("SELECT tablename, qual, with_check FROM pg_policies WHERE schemaname = 'public'")
            )
        ).all()
        assert len(policies) == 30
        for tbl, qual, with_check in policies:
            assert "rls_bypass" not in (qual or ""), f"Unsafe rls_bypass in {tbl}"
            assert "rls_bypass" not in (with_check or ""), f"Unsafe rls_bypass in {tbl}"
            assert "allow_global_audit_insert" not in (with_check or "")

        # Verify SECURITY DEFINER ownership, search_path, and strict EXECUTE privileges
        procs = {
            row[0]: row[1:]
            for row in (
                await conn.execute(
                    text(
                        "SELECT p.proname, r.rolname, p.prosecdef, "
                        "pg_catalog.has_function_privilege('public', p.oid, 'EXECUTE'), "
                        "pg_catalog.has_function_privilege('taskflow_app', p.oid, 'EXECUTE'), "
                        "pg_catalog.has_function_privilege('taskflow_superadmin', p.oid, 'EXECUTE') "
                        "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                        "JOIN pg_roles r ON r.oid=p.proowner "
                        "WHERE n.nspname='public' AND p.proname LIKE 'tf_%'"
                    )
                )
            ).all()
        }
        assert "tf_list_user_memberships" not in procs
        assert "tf_list_user_projects" not in procs
        assert procs["tf_list_my_memberships"] == ("taskflow_rls_fn", True, False, True, False)
        assert procs["tf_list_my_projects"] == ("taskflow_rls_fn", True, False, True, False)
        assert procs["tf_list_my_issues"] == ("taskflow_rls_fn", True, False, True, False)
        assert procs["tf_lookup_org_invite_by_token_hash"] == ("taskflow_rls_fn", True, False, True, False)
        assert procs["tf_lookup_project_invite_by_token_hash"] == ("taskflow_rls_fn", True, False, True, False)
        assert procs["tf_insert_global_audit_event"] == ("taskflow_rls_fn", True, False, True, False)
        assert procs["tf_sa_org_slug_exists"] == ("taskflow_rls_fn", True, False, False, True)
        assert procs["tf_sa_list_all_organizations"] == ("taskflow_rls_fn", True, False, False, True)
        assert procs["tf_sa_insert_global_audit_event"] == ("taskflow_rls_fn", True, False, False, True)

        # Verify taskflow_app and taskflow_superadmin cannot become taskflow_rls_fn
        members = (
            await conn.execute(
                text(
                    "SELECT m.rolname FROM pg_auth_members am "
                    "JOIN pg_roles r ON r.oid=am.roleid JOIN pg_roles m ON m.oid=am.member "
                    "WHERE r.rolname = 'taskflow_rls_fn'"
                )
            )
        ).scalars().all()
        assert "taskflow_app" not in members
        assert "taskflow_superadmin" not in members


@pytest.mark.asyncio
async def test_cross_user_membership_and_project_isolation_with_jwt_binding(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.xuser@taskflow.io", full_name="SA", is_superadmin=True)
    alice = await create_user_direct(pg_clean_db, email="alice.xuser@acme.io", full_name="Alice")
    bob = await create_user_direct(pg_clean_db, email="bob.xuser@beta.io", full_name="Bob")

    sa_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"})
    ).json()["access_token"]
    alice_login = await pg_client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": "EnterprisePass123"}
    )
    alice_tok = alice_login.json()["access_token"]
    alice_csrf = alice_login.cookies["taskflow_csrf"]
    alice_refresh = alice_login.cookies["taskflow_refresh_token"]
    bob_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": bob.email, "password": "EnterprisePass123"})
    ).json()["access_token"]

    org_a = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Alice Org", "slug": "alice-org", "owner_user_id": str(alice.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_b = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Bob Org", "slug": "bob-org", "owner_user_id": str(bob.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    await pg_client.post(
        f"/api/v1/organizations/{org_a}/projects",
        json={"key": "ALICE", "name": "Alice Secret Project"},
        headers={"Authorization": f"Bearer {alice_tok}"},
    )
    await pg_client.post(
        f"/api/v1/organizations/{org_b}/projects",
        json={"key": "BOB", "name": "Bob Secret Project"},
        headers={"Authorization": f"Bearer {bob_tok}"},
    )

    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    async with app_factory() as s:
        # 1. Runtime role cannot read internal_security schema or secrets
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM internal_security.auth_secrets"))
        await s.rollback()

        # 2. Old UUID-based cross-user lookup function no longer exists
        with pytest.raises(DBAPIError):
            await s.execute(
                text("SELECT * FROM public.tf_list_user_memberships(CAST(:uid AS uuid))"),
                {"uid": str(bob.id)},
            )
        await s.rollback()

        # 3. Alice's JWT returns ONLY Alice's org/project — never Bob's
        mems = (
            await s.execute(
                text("SELECT organization_slug FROM public.tf_list_my_memberships(:tok)"),
                {"tok": alice_tok},
            )
        ).scalars().all()
        assert mems == ["alice-org"]

        projs = (
            await s.execute(
                text("SELECT key FROM public.tf_list_my_projects(:tok)"),
                {"tok": alice_tok},
            )
        ).scalars().all()
        assert projs == ["ALICE"]

        # 4. Tampered signature, forged JWT, or expired JWT are rejected inside PostgreSQL
        tampered = alice_tok[:-4] + "AAAA"
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_list_my_memberships(:tok)"), {"tok": tampered})
        await s.rollback()

        expired_tok, _, _ = create_access_token(str(bob.id), expires_delta=timedelta(minutes=-5))
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_list_my_projects(:tok)"), {"tok": expired_tok})
        await s.rollback()

    # 5. Revoked/logged-out JWT is rejected directly inside PostgreSQL session check too
    logout_resp = await pg_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {alice_tok}", "X-CSRF-Token": alice_csrf},
        cookies={"taskflow_csrf": alice_csrf, "taskflow_refresh_token": alice_refresh},
    )
    assert logout_resp.status_code == 200
    async with app_factory() as s:
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_list_my_memberships(:tok)"), {"tok": alice_tok})
        await s.rollback()


@pytest.mark.asyncio
async def test_global_audit_forgery_and_actor_spoofing_blocked(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.aud@taskflow.io", full_name="SA", is_superadmin=True)
    alice = await create_user_direct(pg_clean_db, email="alice.aud@acme.io", full_name="Alice")
    bob = await create_user_direct(pg_clean_db, email="bob.aud@acme.io", full_name="Bob")

    alice_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": alice.email, "password": "EnterprisePass123"})
    ).json()["access_token"]
    sa_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"})
    ).json()["access_token"]

    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    async with app_factory() as s:
        # Runtime role CANNOT forge privileged Super Admin audit events
        for forbidden_action in ("SUPERADMIN_ORG_DIRECTORY_READ", "USER_DEACTIVATED", "ORGANIZATION_CREATED"):
            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        "SELECT public.tf_insert_global_audit_event("
                        ":tok, CAST(:aid AS uuid), :act, 'user', NULL, 'SUCCESS', NULL, NULL, '{}'::jsonb)"
                    ),
                    {"tok": alice_tok, "aid": str(sa.id), "act": forbidden_action},
                )
            await s.rollback()

        # Runtime role CANNOT spoof another user's actor_id for authenticated actions
        with pytest.raises(DBAPIError):
            await s.execute(
                text(
                    "SELECT public.tf_insert_global_audit_event("
                    ":tok, CAST(:aid AS uuid), 'USER_PROFILE_UPDATED', 'user', NULL, 'SUCCESS', NULL, NULL, '{}'::jsonb)"
                ),
                {"tok": alice_tok, "aid": str(bob.id)},
            )
        await s.rollback()

    # Dedicated taskflow_superadmin rejects non-superadmin JWT and accepts verified SUPER_ADMIN JWT
    sa_engine = create_async_engine(TEST_PG_SUPERADMIN_URL)
    try:
        async with sa_engine.begin() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(
                    text("SELECT * FROM public.tf_sa_list_all_organizations(:tok)"),
                    {"tok": alice_tok},
                )
        async with sa_engine.begin() as conn:
            await conn.execute(
                text(
                    "SELECT public.tf_sa_insert_global_audit_event("
                    ":tok, 'USER_DEACTIVATED', 'user', :rid, 'SUCCESS', NULL, NULL, '{}'::jsonb)"
                ),
                {"tok": sa_tok, "rid": str(bob.id)},
            )
    finally:
        await sa_engine.dispose()


@pytest.mark.asyncio
async def test_invite_lookup_minimal_exposure_and_tenant_mutation_rls(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.inv@taskflow.io", full_name="SA", is_superadmin=True)
    owner = await create_user_direct(pg_clean_db, email="owner.inv@acme.io", full_name="Owner")
    sa_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"})
    ).json()["access_token"]
    owner_tok = (
        await pg_client.post("/api/v1/auth/login", json={"email": owner.email, "password": "EnterprisePass123"})
    ).json()["access_token"]

    org_id = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Invite Sec Org", "slug": "invite-sec-org", "owner_user_id": str(owner.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    inv = await pg_client.post(
        f"/api/v1/organizations/{org_id}/invitations",
        json={"email": "invitee@partner.io", "role": "MEMBER"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert inv.status_code == 201

    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)
    async with app_factory() as s:
        # Malformed or non-64-hex hash patterns return zero rows
        for bad_hash in ("", "abc", "z" * 64, "%"):
            rows = (
                await s.execute(
                    text("SELECT * FROM public.tf_lookup_org_invite_by_token_hash(:h)"),
                    {"h": bad_hash},
                )
            ).all()
            assert rows == []

        # Updating organization_invitations without setting app.current_org_id touches 0 rows
        upd = await s.execute(
            text("UPDATE public.organization_invitations SET role = 'ORG_OWNER'")
        )
        assert upd.rowcount == 0
        await s.rollback()


@pytest.mark.asyncio
async def test_taskflow_app_cannot_enable_rls_bypass_or_call_superadmin_fns(pg_clean_db: AsyncEngine):
    org_a, _org_b, _ta, _tb = await _seed_two_tenants(pg_clean_db)
    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

    async with app_factory() as s:
        await s.execute(text("SELECT set_config('app.rls_bypass', 'on', true)"))
        await s.execute(text("SELECT set_config('app.allow_global_audit_insert', 'on', true)"))

        assert list((await s.execute(select(Team))).scalars().all()) == []
        assert list((await s.execute(select(Organization))).scalars().all()) == []
        assert list((await s.execute(select(AuditEvent))).scalars().all()) == []

        s.add(Team(organization_id=org_a, name="AttemptedBypassTeam"))
        with pytest.raises(DBAPIError):
            await s.flush()
        await s.rollback()

        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_sa_list_all_organizations('fake')"))
        await s.rollback()

        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT public.tf_sa_org_slug_exists('fake', 'tenant-a')"))
        await s.rollback()


@pytest.mark.asyncio
async def test_postgres_rls_blocks_cross_tenant_crud_and_missing_context(pg_clean_db: AsyncEngine):
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        org_a, org_b, _team_a, team_b = await _seed_two_tenants(pg_clean_db)
        app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

        async with app_factory() as s:
            assert list((await s.execute(select(Team))).scalars().all()) == []
            s.add(Team(organization_id=org_a, name="NoContextTeam"))
            with pytest.raises(DBAPIError):
                await s.flush()
            await s.rollback()

        async with app_factory() as s:
            await set_tenant_context(s, org_a)
            visible = list((await s.execute(select(Team))).scalars().all())
            assert [t.name for t in visible] == ["Team Alpha"]

            s.add(Team(organization_id=org_b, name="CrossInsertTeam"))
            with pytest.raises(DBAPIError):
                await s.flush()
            await s.rollback()

        async with app_factory() as s:
            await set_tenant_context(s, org_a)
            upd = await s.execute(
                update(Team).where(Team.id == team_b).values(name="Hijacked Beta")
            )
            assert upd.rowcount == 0
            dele = await s.execute(delete(Team).where(Team.id == team_b))
            assert dele.rowcount == 0
            await s.commit()

        async with admin_engine.begin() as conn:
            name_b = (
                await conn.execute(
                    text("SELECT name FROM teams WHERE id = :tid"), {"tid": team_b}
                )
            ).scalar_one()
            assert name_b == "Team Beta"

        async with app_factory() as s:
            await set_tenant_context(s, org_a)
            with pytest.raises(DBAPIError):
                await s.execute(
                    update(AuditEvent).where(AuditEvent.organization_id == org_a).values(action="TAMPERED")
                )
            await s.rollback()
    finally:
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_superadmin_privileged_path_audited_and_pool_reuse_safe(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    sa = await create_user_direct(pg_clean_db, email="sa.audit@taskflow.io", full_name="SA", is_superadmin=True)
    ordinary = await create_user_direct(pg_clean_db, email="user.audit@taskflow.io", full_name="Ordinary")

    sa_tok = (
        await pg_client.post(
            "/api/v1/auth/login", json={"email": sa.email, "password": "EnterprisePass123"}
        )
    ).json()["access_token"]
    user_tok = (
        await pg_client.post(
            "/api/v1/auth/login", json={"email": ordinary.email, "password": "EnterprisePass123"}
        )
    ).json()["access_token"]

    assert (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Blocked Org", "slug": "blocked-org"},
            headers={"Authorization": f"Bearer {user_tok}"},
        )
    ).status_code == 403

    org_1 = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "First Tenant", "slug": "first-tenant", "owner_user_id": str(ordinary.id)},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]
    org_2 = (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Second Tenant", "slug": "second-tenant"},
            headers={"Authorization": f"Bearer {sa_tok}"},
        )
    ).json()["id"]

    sa_list = await pg_client.get(
        "/api/v1/organizations", headers={"Authorization": f"Bearer {sa_tok}"}
    )
    assert sa_list.status_code == 200
    assert {o["id"] for o in sa_list.json()} == {org_1, org_2}

    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        async with admin_engine.connect() as conn:
            evt_count = (
                await conn.execute(
                    text("SELECT count(*) FROM audit_events WHERE action = 'SUPERADMIN_ORG_DIRECTORY_READ'")
                )
            ).scalar_one()
            assert evt_count == 1
    finally:
        await admin_engine.dispose()

    sa_engine = create_async_engine(TEST_PG_SUPERADMIN_URL)
    try:
        async with sa_engine.connect() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text("SELECT * FROM teams"))
    finally:
        await sa_engine.dispose()

    pooled_engine = create_async_engine(TEST_PG_APP_URL, pool_size=1, max_overflow=0)
    try:
        pooled_factory = async_sessionmaker(bind=pooled_engine, class_=AsyncSession, expire_on_commit=False)
        async with pooled_factory() as s1:
            pid_1 = (await s1.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            await set_tenant_context(s1, org_1)
            assert len((await s1.execute(select(Organization))).scalars().all()) == 1
            await s1.commit()
            await clear_tenant_context(s1)

        async with pooled_factory() as s2:
            pid_2 = (await s2.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            assert pid_2 == pid_1
            assert list((await s2.execute(select(Organization))).scalars().all()) == []
            await set_tenant_context(s2, org_2)
            assert [o.slug for o in (await s2.execute(select(Organization))).scalars().all()] == ["second-tenant"]
            await clear_tenant_context(s2)
    finally:
        await pooled_engine.dispose()


@pytest.mark.asyncio
async def test_celery_task_tenant_context_under_postgres_rls(pg_clean_db: AsyncEngine):
    org_a, org_b, _ta, _tb = await _seed_two_tenants(pg_clean_db)
    digest_a = await execute_tenant_org_digest(str(org_a), database_url=TEST_PG_APP_URL)
    assert digest_a["organization_id"] == str(org_a)
    assert digest_a["active_members_visible"] == 1
    assert digest_a["audit_events_visible"] == 1

    digest_b = await execute_tenant_org_digest(str(org_b), database_url=TEST_PG_APP_URL)
    assert digest_b["organization_id"] == str(org_b)
    assert digest_b["active_members_visible"] == 0
    assert digest_b["audit_events_visible"] == 0

    with pytest.raises(ValueError):
        await execute_tenant_org_digest("not-a-uuid", database_url=TEST_PG_APP_URL)
