import uuid
import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from app.core.security import hash_password
from app.database.session import clear_tenant_context, set_rls_bypass, set_tenant_context
from app.modules.auth.models import User
from app.modules.notifications.audit import record_audit_event
from app.modules.notifications.models import AuditEvent
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.teams.models import Team
from app.workers.tasks import execute_tenant_org_digest
from tests.conftest import TEST_PG_ADMIN_URL, TEST_PG_APP_URL


async def _seed_two_tenants(admin_engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    admin_factory = async_sessionmaker(bind=admin_engine, class_=AsyncSession, expire_on_commit=False)
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    team_a = uuid.uuid4()
    team_b = uuid.uuid4()
    user_id = uuid.uuid4()
    async with admin_factory() as s:
        await set_rls_bypass(s, True)
        s.add(
            User(
                id=user_id,
                email="rls.seed@taskflow.io",
                full_name="RLS Seed",
                password_hash=hash_password("EnterprisePass123"),
            )
        )
        s.add(Organization(id=org_a, name="Tenant A", slug="tenant-a"))
        s.add(Organization(id=org_b, name="Tenant B", slug="tenant-b"))
        await s.flush()
        s.add(OrganizationMembership(organization_id=org_a, user_id=user_id, role="ORG_OWNER"))
        s.add(Team(id=team_a, organization_id=org_a, name="Team Alpha"))
        s.add(Team(id=team_b, organization_id=org_b, name="Team Beta"))
        await record_audit_event(
            s, action="SEED_A", resource_type="org", organization_id=org_a, actor_id=user_id
        )
        await s.commit()
    return org_a, org_b, team_a, team_b


@pytest.mark.asyncio
async def test_postgres_rls_role_and_force_flags_active(pg_clean_db: AsyncEngine):
    async with pg_clean_db.connect() as conn:
        role_row = (
            await conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'taskflow_app'")
            )
        ).first()
        assert role_row is not None
        assert role_row[0] is False
        assert role_row[1] is False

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


@pytest.mark.asyncio
async def test_postgres_rls_blocks_cross_tenant_crud_and_missing_context(pg_clean_db: AsyncEngine):
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        org_a, org_b, _team_a, team_b = await _seed_two_tenants(admin_engine)
        app_factory = async_sessionmaker(bind=pg_clean_db, class_=AsyncSession, expire_on_commit=False)

        # 1. Missing organization context fails closed (0 rows on SELECT, error on INSERT)
        async with app_factory() as s:
            rows = list((await s.execute(select(Team))).scalars().all())
            assert rows == []
            s.add(Team(organization_id=org_a, name="NoContextTeam"))
            with pytest.raises(DBAPIError):
                await s.flush()
            await s.rollback()

        # 2. Scoped to Org A: SELECT only returns Org A teams
        async with app_factory() as s:
            await set_tenant_context(s, org_a)
            visible = list((await s.execute(select(Team))).scalars().all())
            assert [t.name for t in visible] == ["Team Alpha"]

            # Cross-tenant INSERT targeting Org B fails under WITH CHECK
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

        # Verify Org B row remains untouched via admin connection with explicit RLS bypass
        async with admin_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.rls_bypass', 'on', true)"))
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
async def test_postgres_rls_connection_pool_reuse_and_superadmin_bypass(pg_clean_db: AsyncEngine):
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    pooled_engine = create_async_engine(TEST_PG_APP_URL, pool_size=1, max_overflow=0)
    try:
        org_a, org_b, _ta, _tb = await _seed_two_tenants(admin_engine)
        pooled_factory = async_sessionmaker(bind=pooled_engine, class_=AsyncSession, expire_on_commit=False)

        # Request 1 uses Org A on the single pooled physical connection
        async with pooled_factory() as s1:
            pid_1 = (await s1.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            await set_tenant_context(s1, org_a)
            assert [t.name for t in (await s1.execute(select(Team))).scalars().all()] == ["Team Alpha"]
            await s1.commit()
            await clear_tenant_context(s1)

        # Request 2 reuses the exact same backend PID WITHOUT setting context -> must fail closed!
        async with pooled_factory() as s2:
            pid_2 = (await s2.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            assert pid_2 == pid_1
            assert list((await s2.execute(select(Team))).scalars().all()) == []

            # Setting Org B shows only Team Beta
            await set_tenant_context(s2, org_b)
            assert [t.name for t in (await s2.execute(select(Team))).scalars().all()] == ["Team Beta"]

            # Controlled SUPER_ADMIN bypass shows both tenants, then turning it off re-locks to Org B/none
            await set_rls_bypass(s2, True)
            assert len((await s2.execute(select(Team))).scalars().all()) == 2
            await set_rls_bypass(s2, False)
            await clear_tenant_context(s2)
            assert list((await s2.execute(select(Team))).scalars().all()) == []
    finally:
        await pooled_engine.dispose()
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_celery_task_tenant_context_under_postgres_rls(pg_clean_db: AsyncEngine):
    admin_engine = create_async_engine(TEST_PG_ADMIN_URL)
    try:
        org_a, org_b, _ta, _tb = await _seed_two_tenants(admin_engine)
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
    finally:
        await admin_engine.dispose()
