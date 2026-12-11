import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from app.core.security import hash_password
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
async def test_postgres_rls_roles_policies_and_no_bypass_guc(pg_clean_db: AsyncEngine):
    async with pg_clean_db.connect() as conn:
        # 1. Verify runtime roles are non-superuser and NOBYPASSRLS, while internal definer is NOLOGIN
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

        # 2. Verify ENABLE + FORCE ROW LEVEL SECURITY on all 10 tenant tables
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

        # 3. Verify NO RLS policy references app.rls_bypass or app.allow_global_audit_insert
        policies = (
            await conn.execute(
                text(
                    "SELECT tablename, qual, with_check FROM pg_policies WHERE schemaname = 'public'"
                )
            )
        ).all()
        assert len(policies) == 10
        for tbl, qual, with_check in policies:
            assert "rls_bypass" not in (qual or ""), f"Unsafe rls_bypass in {tbl}"
            assert "rls_bypass" not in (with_check or ""), f"Unsafe rls_bypass in {tbl}"
            assert "allow_global_audit_insert" not in (with_check or "")


@pytest.mark.asyncio
async def test_taskflow_app_cannot_enable_rls_bypass_or_call_superadmin_fns(pg_clean_db: AsyncEngine):
    org_a, _org_b, _ta, _tb = await _seed_two_tenants(pg_clean_db)
    app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

    async with app_factory() as s:
        # Even if an attacker or buggy query executes SET LOCAL app.rls_bypass = 'on' as taskflow_app...
        await s.execute(text("SELECT set_config('app.rls_bypass', 'on', true)"))
        await s.execute(text("SELECT set_config('app.allow_global_audit_insert', 'on', true)"))

        # ...PostgreSQL STILL returns zero cross-tenant rows and blocks un-scoped writes!
        assert list((await s.execute(select(Team))).scalars().all()) == []
        assert list((await s.execute(select(Organization))).scalars().all()) == []
        assert list((await s.execute(select(AuditEvent))).scalars().all()) == []

        s.add(Team(organization_id=org_a, name="AttemptedBypassTeam"))
        with pytest.raises(DBAPIError):
            await s.flush()
        await s.rollback()

        # Runtime role taskflow_app is ALSO denied EXECUTE on Super Admin functions
        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT * FROM public.tf_sa_list_all_organizations()"))
        await s.rollback()

        with pytest.raises(DBAPIError):
            await s.execute(text("SELECT public.tf_sa_org_slug_exists('tenant-a')"))
        await s.rollback()


@pytest.mark.asyncio
async def test_postgres_rls_blocks_cross_tenant_crud_and_missing_context(pg_clean_db: AsyncEngine):
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        org_a, org_b, _team_a, team_b = await _seed_two_tenants(pg_clean_db)
        app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

        # 1. Missing organization context fails closed
        async with app_factory() as s:
            assert list((await s.execute(select(Team))).scalars().all()) == []
            s.add(Team(organization_id=org_a, name="NoContextTeam"))
            with pytest.raises(DBAPIError):
                await s.flush()
            await s.rollback()

        # 2. Scoped to Org A: SELECT only returns Org A teams; INSERT targeting Org B fails WITH CHECK
        async with app_factory() as s:
            await set_tenant_context(s, org_a)
            visible = list((await s.execute(select(Team))).scalars().all())
            assert [t.name for t in visible] == ["Team Alpha"]

            s.add(Team(organization_id=org_b, name="CrossInsertTeam"))
            with pytest.raises(DBAPIError):
                await s.flush()
            await s.rollback()

        # 3. Cross-tenant UPDATE and DELETE while scoped to Org A affect 0 rows on Org B
        async with app_factory() as s:
            await set_tenant_context(s, org_a)
            upd = await s.execute(
                update(Team).where(Team.id == team_b).values(name="Hijacked Beta")
            )
            assert upd.rowcount == 0
            dele = await s.execute(delete(Team).where(Team.id == team_b))
            assert dele.rowcount == 0
            await s.commit()

        # Verify Org B row remains untouched via admin role
        async with admin_engine.begin() as conn:
            name_b = (
                await conn.execute(
                    text("SELECT name FROM teams WHERE id = :tid"), {"tid": team_b}
                )
            ).scalar_one()
            assert name_b == "Team Beta"

        # 4. Audit logs are append-only: taskflow_app cannot UPDATE or DELETE even in its own org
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

    # Ordinary user cannot invoke organization creation (privileged op)
    assert (
        await pg_client.post(
            "/api/v1/organizations",
            json={"name": "Blocked Org", "slug": "blocked-org"},
            headers={"Authorization": f"Bearer {user_tok}"},
        )
    ).status_code == 403

    # SUPER_ADMIN creates two organizations and reads cross-tenant list via taskflow_superadmin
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

    # Verify cross-tenant Super Admin read was audited (visible via admin check)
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

    # Verify dedicated taskflow_superadmin role STILL cannot read tenant tables directly (no SELECT grants)
    sa_engine = create_async_engine(TEST_PG_SUPERADMIN_URL)
    try:
        async with sa_engine.connect() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text("SELECT * FROM teams"))
    finally:
        await sa_engine.dispose()

    # Pooled taskflow_app connection reuse after Super Admin ops never leaks context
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
