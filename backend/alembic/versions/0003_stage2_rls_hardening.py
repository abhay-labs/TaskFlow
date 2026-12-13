"""Stage 2 security hardening: remove GUC-based RLS bypass and replace with least-privilege SECURITY DEFINER routines.

Revision ID: 0003_stage2_rls_hardening
Revises: 0002_stage2
Create Date: 2026-12-12 00:08:00
"""
import os
from typing import Sequence, Union
from urllib.parse import unquote, urlparse
from alembic import op
import sqlalchemy as sa

revision: str = "0003_stage2_rls_hardening"
down_revision: Union[str, None] = "0002_stage2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TENANT_RLS_TABLES = [
    "organization_settings",
    "organization_memberships",
    "organization_invitations",
    "teams",
    "team_members",
    "projects",
    "project_memberships",
    "project_invitations",
    "audit_events",
]


def _resolve_bootstrap_superadmin_password() -> str:
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    raw = (os.environ.get("POSTGRES_SUPERADMIN_PASSWORD") or "").strip()
    if not raw and os.environ.get("SUPERADMIN_DATABASE_URL"):
        parsed = urlparse(os.environ["SUPERADMIN_DATABASE_URL"].strip())
        if parsed.password is not None:
            raw = unquote(parsed.password).strip()
    lower = raw.lower()
    disallowed = {
        "",
        "taskflow_superadmin_dev_password",
        "taskflow_dev_password",
        "postgres",
        "password",
        "changeme",
        "secret",
    }
    if app_env == "production":
        if lower in disallowed or "replace_with" in lower or "change-me" in lower:
            raise RuntimeError(
                "Production migration requires explicit non-default POSTGRES_SUPERADMIN_PASSWORD or SUPERADMIN_DATABASE_URL to create missing role 'taskflow_superadmin'"
            )
    return raw or "taskflow_superadmin_dev_password"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # 1. Create dedicated non-superuser definer role (NOLOGIN + BYPASSRLS) and dedicated Super Admin app role (LOGIN + NOBYPASSRLS)
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'taskflow_rls_fn') THEN
                CREATE ROLE taskflow_rls_fn NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
            END IF;
            EXECUTE format('GRANT taskflow_rls_fn TO %I WITH SET TRUE', current_user);
        END
        $$;
        """
    )
    sa_exists = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'taskflow_superadmin')")
    ).scalar()
    if not sa_exists:
        sa_pw = _resolve_bootstrap_superadmin_password()
        bind.execute(sa.text("SELECT set_config('taskflow.bootstrap_sa_pw', :pw, true)"), {"pw": sa_pw})
        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'taskflow_superadmin') THEN
                    EXECUTE format(
                        'CREATE ROLE taskflow_superadmin WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;',
                        current_setting('taskflow.bootstrap_sa_pw')
                    );
                END IF;
                PERFORM set_config('taskflow.bootstrap_sa_pw', '', true);
            END
            $$;
            """
        )
    op.execute("GRANT USAGE ON SCHEMA public TO taskflow_superadmin;")
    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO taskflow_rls_fn;")
    op.execute(
        "GRANT SELECT ON public.organizations, public.organization_memberships, "
        "public.organization_invitations, public.projects, public.project_memberships, "
        "public.project_invitations TO taskflow_rls_fn;"
    )
    op.execute("GRANT INSERT ON public.audit_events TO taskflow_rls_fn;")

    # 2. Replace ALL RLS policies to eliminate user-controlled `app.rls_bypass` and `app.allow_global_audit_insert` GUCs
    op.execute("DROP POLICY IF EXISTS org_tenant_isolation ON organizations;")
    op.execute(
        """
        CREATE POLICY org_tenant_isolation ON organizations
        USING (id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
        WITH CHECK (id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
        """
    )

    for tbl in TENANT_RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl};")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {tbl}
            USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
            WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
            """
        )

    # 3. Tightly scoped runtime bootstrap SECURITY DEFINER functions (callable by taskflow_app; NO cross-tenant enumeration)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_insert_global_audit_event(
            p_actor_id UUID,
            p_action VARCHAR(80),
            p_resource_type VARCHAR(60),
            p_resource_id VARCHAR(80),
            p_outcome VARCHAR(20),
            p_ip_address VARCHAR(64),
            p_user_agent VARCHAR(255),
            p_metadata_json JSONB
        )
        RETURNS UUID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_id UUID := gen_random_uuid();
        BEGIN
            INSERT INTO public.audit_events (
                id, organization_id, actor_id, action, resource_type, resource_id,
                outcome, ip_address, user_agent, metadata_json, created_at
            )
            VALUES (
                v_id, NULL, p_actor_id, p_action, p_resource_type, p_resource_id,
                p_outcome, p_ip_address, p_user_agent, COALESCE(p_metadata_json, '{}'::jsonb), timezone('utc', now())
            );
            RETURN v_id;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) TO taskflow_app;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_list_user_memberships(p_user_id UUID)
        RETURNS TABLE (
            membership_id UUID,
            organization_id UUID,
            organization_name VARCHAR(120),
            organization_slug VARCHAR(80),
            organization_status VARCHAR(20),
            org_description TEXT,
            created_by_id UUID,
            org_created_at TIMESTAMPTZ,
            org_updated_at TIMESTAMPTZ,
            role VARCHAR(20),
            membership_status VARCHAR(20),
            joined_at TIMESTAMPTZ
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                om.id,
                o.id,
                o.name,
                o.slug,
                o.status,
                o.description,
                o.created_by_id,
                o.created_at,
                o.updated_at,
                om.role,
                om.status,
                om.joined_at
            FROM public.organization_memberships om
            JOIN public.organizations o ON o.id = om.organization_id
            WHERE om.user_id = p_user_id
              AND om.status = 'ACTIVE'
              AND o.deleted_at IS NULL
            ORDER BY o.name ASC;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_list_user_memberships(UUID) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_list_user_memberships(UUID) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_user_memberships(UUID) TO taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_user_memberships(UUID) TO taskflow_superadmin;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_list_user_projects(p_user_id UUID)
        RETURNS TABLE (
            project_id UUID,
            organization_id UUID,
            key VARCHAR(10),
            name VARCHAR(120),
            description TEXT,
            is_archived BOOLEAN,
            created_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ,
            project_role VARCHAR(20),
            organization_name VARCHAR(120),
            organization_slug VARCHAR(80),
            org_role VARCHAR(20)
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                p.id,
                p.organization_id,
                p.key,
                p.name,
                p.description,
                p.is_archived,
                p.created_at,
                p.updated_at,
                pm.role,
                o.name,
                o.slug,
                om.role
            FROM public.project_memberships pm
            JOIN public.projects p ON p.id = pm.project_id
            JOIN public.organizations o ON o.id = p.organization_id
            JOIN public.organization_memberships om
              ON om.organization_id = o.id AND om.user_id = p_user_id
            WHERE pm.user_id = p_user_id
              AND p.deleted_at IS NULL
              AND o.deleted_at IS NULL
              AND o.status = 'ACTIVE'
              AND om.status = 'ACTIVE'
            ORDER BY o.name ASC, p.key ASC;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_list_user_projects(UUID) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_list_user_projects(UUID) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_user_projects(UUID) TO taskflow_app;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_lookup_org_invite_by_token_hash(p_token_hash VARCHAR(64))
        RETURNS TABLE (
            invitation_id UUID,
            organization_id UUID,
            email VARCHAR(255),
            role VARCHAR(20),
            team_id UUID,
            expires_at TIMESTAMPTZ,
            accepted_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ,
            org_name VARCHAR(120),
            org_status VARCHAR(20)
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                oi.id,
                oi.organization_id,
                oi.email,
                oi.role,
                oi.team_id,
                oi.expires_at,
                oi.accepted_at,
                oi.revoked_at,
                o.name,
                o.status
            FROM public.organization_invitations oi
            JOIN public.organizations o ON o.id = oi.organization_id
            WHERE length(p_token_hash) = 64
              AND oi.token_hash = p_token_hash
              AND o.deleted_at IS NULL
            LIMIT 1;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_lookup_org_invite_by_token_hash(VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_lookup_org_invite_by_token_hash(VARCHAR) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_lookup_org_invite_by_token_hash(VARCHAR) TO taskflow_app;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_lookup_project_invite_by_token_hash(p_token_hash VARCHAR(64))
        RETURNS TABLE (
            invitation_id UUID,
            organization_id UUID,
            project_id UUID,
            email VARCHAR(255),
            role VARCHAR(20),
            expires_at TIMESTAMPTZ,
            accepted_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ,
            project_name VARCHAR(120),
            project_key VARCHAR(10),
            org_name VARCHAR(120),
            org_status VARCHAR(20)
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                pi.id,
                pi.organization_id,
                pi.project_id,
                pi.email,
                pi.role,
                pi.expires_at,
                pi.accepted_at,
                pi.revoked_at,
                p.name,
                p.key,
                o.name,
                o.status
            FROM public.project_invitations pi
            JOIN public.projects p ON p.id = pi.project_id
            JOIN public.organizations o ON o.id = pi.organization_id
            WHERE length(p_token_hash) = 64
              AND pi.token_hash = p_token_hash
              AND p.deleted_at IS NULL
              AND o.deleted_at IS NULL
            LIMIT 1;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_lookup_project_invite_by_token_hash(VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_lookup_project_invite_by_token_hash(VARCHAR) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_lookup_project_invite_by_token_hash(VARCHAR) TO taskflow_app;")

    # 4. Dedicated Super Admin cross-tenant SECURITY DEFINER functions (callable ONLY by taskflow_superadmin; DENIED to taskflow_app)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_org_slug_exists(p_slug VARCHAR(80))
        RETURNS BOOLEAN
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT EXISTS(
                SELECT 1
                FROM public.organizations o
                WHERE o.slug = lower(trim(p_slug))
                  AND o.deleted_at IS NULL
            );
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_org_slug_exists(VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_org_slug_exists(VARCHAR) FROM PUBLIC;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_org_slug_exists(VARCHAR) FROM taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_org_slug_exists(VARCHAR) TO taskflow_superadmin;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_list_all_organizations()
        RETURNS TABLE (
            id UUID,
            name VARCHAR(120),
            slug VARCHAR(80),
            description TEXT,
            status VARCHAR(20),
            created_by_id UUID,
            created_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                o.id,
                o.name,
                o.slug,
                o.description,
                o.status,
                o.created_by_id,
                o.created_at,
                o.updated_at
            FROM public.organizations o
            WHERE o.deleted_at IS NULL
            ORDER BY o.name ASC;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_list_all_organizations() OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_list_all_organizations() FROM PUBLIC;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_list_all_organizations() FROM taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_list_all_organizations() TO taskflow_superadmin;")
    op.execute("REVOKE CREATE ON SCHEMA public FROM taskflow_rls_fn;")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_list_all_organizations();")
    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_org_slug_exists(VARCHAR);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_lookup_project_invite_by_token_hash(VARCHAR);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_lookup_org_invite_by_token_hash(VARCHAR);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_list_user_projects(UUID);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_list_user_memberships(UUID);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB);")

    op.execute("DROP POLICY IF EXISTS org_tenant_isolation ON organizations;")
    op.execute(
        """
        CREATE POLICY org_tenant_isolation ON organizations
        USING (
            current_setting('app.rls_bypass', true) = 'on'
            OR id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('app.rls_bypass', true) = 'on'
            OR id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
        );
        """
    )
    for tbl in TENANT_RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl};")
        if tbl == "audit_events":
            op.execute(
                """
                CREATE POLICY tenant_isolation ON audit_events
                USING (
                    current_setting('app.rls_bypass', true) = 'on'
                    OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
                )
                WITH CHECK (
                    current_setting('app.rls_bypass', true) = 'on'
                    OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
                    OR (
                        organization_id IS NULL
                        AND current_setting('app.allow_global_audit_insert', true) = 'on'
                    )
                );
                """
            )
        else:
            op.execute(
                f"""
                CREATE POLICY tenant_isolation ON {tbl}
                USING (
                    current_setting('app.rls_bypass', true) = 'on'
                    OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
                )
                WITH CHECK (
                    current_setting('app.rls_bypass', true) = 'on'
                    OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
                );
                """
            )
