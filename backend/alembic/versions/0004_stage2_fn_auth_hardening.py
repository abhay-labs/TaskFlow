"""Stage 2 security hardening: bind SECURITY DEFINER user & Super Admin routines to PostgreSQL-verified JWTs and lock down global audit events.

Revision ID: 0004_stage2_fn_auth_hardening
Revises: 0003_stage2_rls_hardening
Create Date: 2026-12-12 12:50:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from app.core.config import get_settings

revision: str = "0004_stage2_fn_auth_hardening"
down_revision: Union[str, None] = "0003_stage2_rls_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    settings = get_settings()

    # 1. Grant minimal table visibility to internal definer role for session/user token checks
    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO taskflow_rls_fn;")
    op.execute("GRANT SELECT ON public.users, public.user_sessions TO taskflow_rls_fn;")

    # 2. Private schema inaccessible to both runtime roles (stores HMAC JWT verification key)
    op.execute("CREATE SCHEMA IF NOT EXISTS internal_security AUTHORIZATION taskflow_rls_fn;")
    op.execute("REVOKE ALL ON SCHEMA internal_security FROM PUBLIC, taskflow_app, taskflow_superadmin;")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS internal_security.auth_secrets (
            key_id TEXT PRIMARY KEY,
            hmac_secret TEXT NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT true,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
        );
        """
    )
    op.execute("ALTER TABLE internal_security.auth_secrets OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON TABLE internal_security.auth_secrets FROM PUBLIC, taskflow_app, taskflow_superadmin;")
    bind.execute(
        sa.text(
            """
            INSERT INTO internal_security.auth_secrets (key_id, hmac_secret, is_active)
            VALUES ('primary', :secret, true)
            ON CONFLICT (key_id) DO UPDATE SET hmac_secret = EXCLUDED.hmac_secret, is_active = true, updated_at = timezone('utc', now())
            """
        ),
        {"secret": settings.JWT_SECRET_KEY},
    )

    # 3. Pure PostgreSQL HS256 JWT cryptographic + active-session verifier (zero GUC trust)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION internal_security.b64url_to_bytes(p_b64url TEXT)
        RETURNS BYTEA
        LANGUAGE plpgsql
        IMMUTABLE
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        DECLARE
            v_b64 TEXT;
            v_rem INT;
        BEGIN
            v_b64 := replace(replace(p_b64url, '-', '+'), '_', '/');
            v_rem := length(v_b64) % 4;
            IF v_rem > 0 THEN
                v_b64 := v_b64 || repeat('=', 4 - v_rem);
            END IF;
            RETURN pg_catalog.decode(v_b64, 'base64');
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION internal_security.b64url_to_bytes(TEXT) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION internal_security.b64url_to_bytes(TEXT) FROM PUBLIC, taskflow_app, taskflow_superadmin;")

    op.execute(
        r"""
        CREATE OR REPLACE FUNCTION internal_security.hmac_sha256(p_key BYTEA, p_msg BYTEA)
        RETURNS BYTEA
        LANGUAGE plpgsql
        IMMUTABLE
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        DECLARE
            v_key BYTEA := p_key;
            v_ipad BYTEA := ''::bytea;
            v_opad BYTEA := ''::bytea;
            v_i INT;
            v_b INT;
        BEGIN
            IF octet_length(v_key) > 64 THEN
                v_key := sha256(v_key);
            END IF;
            WHILE octet_length(v_key) < 64 LOOP
                v_key := v_key || '\x00'::bytea;
            END LOOP;
            FOR v_i IN 0..63 LOOP
                v_b := get_byte(v_key, v_i);
                v_ipad := v_ipad || set_byte('\x00'::bytea, 0, v_b # 54);
                v_opad := v_opad || set_byte('\x00'::bytea, 0, v_b # 92);
            END LOOP;
            RETURN sha256(v_opad || sha256(v_ipad || p_msg));
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION internal_security.hmac_sha256(BYTEA, BYTEA) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION internal_security.hmac_sha256(BYTEA, BYTEA) FROM PUBLIC, taskflow_app, taskflow_superadmin;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION internal_security.verify_access_token_jwt(p_token TEXT)
        RETURNS TABLE (user_id UUID, is_superadmin BOOLEAN, session_id UUID)
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_parts TEXT[];
            v_header JSONB;
            v_payload JSONB;
            v_sig BYTEA;
            v_signing_input BYTEA;
            v_secret RECORD;
            v_expected BYTEA;
            v_diff INT;
            v_i INT;
            v_matched BOOLEAN := false;
            v_uid UUID;
            v_sid UUID;
            v_db_super BOOLEAN;
            v_db_active BOOLEAN;
        BEGIN
            IF p_token IS NULL OR length(trim(p_token)) = 0 THEN
                RAISE EXCEPTION 'Missing access token' USING ERRCODE = '28000';
            END IF;

            v_parts := string_to_array(p_token, '.');
            IF array_length(v_parts, 1) <> 3 THEN
                RAISE EXCEPTION 'Malformed access token' USING ERRCODE = '28000';
            END IF;

            v_header := convert_from(internal_security.b64url_to_bytes(v_parts[1]), 'UTF8')::jsonb;
            IF coalesce(v_header->>'alg', '') <> 'HS256' THEN
                RAISE EXCEPTION 'Unsupported token algorithm' USING ERRCODE = '28000';
            END IF;

            v_sig := internal_security.b64url_to_bytes(v_parts[3]);
            IF octet_length(v_sig) <> 32 THEN
                RAISE EXCEPTION 'Invalid signature length' USING ERRCODE = '28000';
            END IF;

            v_signing_input := convert_to(v_parts[1] || '.' || v_parts[2], 'UTF8');
            FOR v_secret IN SELECT hmac_secret FROM internal_security.auth_secrets WHERE is_active = true LOOP
                v_expected := internal_security.hmac_sha256(convert_to(v_secret.hmac_secret, 'UTF8'), v_signing_input);
                v_diff := 0;
                FOR v_i IN 0..31 LOOP
                    v_diff := v_diff | (get_byte(v_sig, v_i) # get_byte(v_expected, v_i));
                END LOOP;
                IF v_diff = 0 THEN
                    v_matched := true;
                    EXIT;
                END IF;
            END LOOP;

            IF NOT v_matched THEN
                RAISE EXCEPTION 'Invalid access token signature' USING ERRCODE = '28000';
            END IF;

            v_payload := convert_from(internal_security.b64url_to_bytes(v_parts[2]), 'UTF8')::jsonb;
            IF coalesce(v_payload->>'iss', '') <> 'taskflow.api'
               OR coalesce(v_payload->>'aud', '') <> 'taskflow.clients'
               OR coalesce(v_payload->>'type', '') <> 'access' THEN
                RAISE EXCEPTION 'Invalid token claims' USING ERRCODE = '28000';
            END IF;

            IF (v_payload->>'exp')::bigint <= extract(epoch FROM clock_timestamp())::bigint THEN
                RAISE EXCEPTION 'Access token expired' USING ERRCODE = '28000';
            END IF;

            v_uid := (v_payload->>'sub')::uuid;
            v_sid := (v_payload->>'sid')::uuid;

            SELECT u.is_active, u.is_superadmin
            INTO v_db_active, v_db_super
            FROM public.users u
            WHERE u.id = v_uid;

            IF NOT FOUND OR NOT v_db_active THEN
                RAISE EXCEPTION 'User inactive or missing' USING ERRCODE = '28000';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM public.user_sessions us
                WHERE us.id = v_sid
                  AND us.user_id = v_uid
                  AND us.revoked_at IS NULL
                  AND us.expires_at > clock_timestamp()
            ) THEN
                RAISE EXCEPTION 'Session revoked or expired' USING ERRCODE = '28000';
            END IF;

            RETURN QUERY SELECT v_uid, v_db_super, v_sid;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION internal_security.verify_access_token_jwt(TEXT) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION internal_security.verify_access_token_jwt(TEXT) FROM PUBLIC, taskflow_app, taskflow_superadmin;")

    # 4. Drop vulnerable UUID-parameterized bootstrap functions
    op.execute("DROP FUNCTION IF EXISTS public.tf_list_user_memberships(UUID);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_list_user_projects(UUID);")

    # 5. Replace with JWT-bound principal bootstrap functions (cannot query another user's UUID)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_list_my_memberships(p_access_token TEXT)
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
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_uid UUID;
        BEGIN
            SELECT v.user_id INTO v_uid FROM internal_security.verify_access_token_jwt(p_access_token) v;
            RETURN QUERY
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
            WHERE om.user_id = v_uid
              AND om.status = 'ACTIVE'
              AND o.deleted_at IS NULL
            ORDER BY o.name ASC;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_list_my_memberships(TEXT) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_list_my_memberships(TEXT) FROM PUBLIC, taskflow_superadmin;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_my_memberships(TEXT) TO taskflow_app;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_list_my_projects(p_access_token TEXT)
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
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_uid UUID;
        BEGIN
            SELECT v.user_id INTO v_uid FROM internal_security.verify_access_token_jwt(p_access_token) v;
            RETURN QUERY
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
              ON om.organization_id = o.id AND om.user_id = v_uid
            WHERE pm.user_id = v_uid
              AND p.deleted_at IS NULL
              AND o.deleted_at IS NULL
              AND o.status = 'ACTIVE'
              AND om.status = 'ACTIVE'
            ORDER BY o.name ASC, p.key ASC;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_list_my_projects(TEXT) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_list_my_projects(TEXT) FROM PUBLIC, taskflow_superadmin;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_my_projects(TEXT) TO taskflow_app;")

    # 6. Tighten token-hash invite lookups to strict 64-char hex SHA-256 regex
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
        STABLE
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
            WHERE p_token_hash ~ '^[0-9a-f]{64}$'
              AND oi.token_hash = p_token_hash
              AND o.deleted_at IS NULL
            LIMIT 1;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_lookup_org_invite_by_token_hash(VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_lookup_org_invite_by_token_hash(VARCHAR) FROM PUBLIC, taskflow_superadmin;")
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
        STABLE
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
            WHERE p_token_hash ~ '^[0-9a-f]{64}$'
              AND pi.token_hash = p_token_hash
              AND p.deleted_at IS NULL
              AND o.deleted_at IS NULL
            LIMIT 1;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_lookup_project_invite_by_token_hash(VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_lookup_project_invite_by_token_hash(VARCHAR) FROM PUBLIC, taskflow_superadmin;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_lookup_project_invite_by_token_hash(VARCHAR) TO taskflow_app;")

    # 7. Lock down tf_insert_global_audit_event with strict action allowlist + JWT actor binding
    op.execute("DROP FUNCTION IF EXISTS public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB);")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_insert_global_audit_event(
            p_access_token TEXT,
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
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_id UUID := gen_random_uuid();
            v_verified_uid UUID;
            v_final_actor UUID := p_actor_id;
        BEGIN
            IF p_action IN (
                'PASSWORD_CHANGE_FAILED',
                'PASSWORD_CHANGED',
                'SESSION_REVOKED',
                'USER_PROFILE_UPDATED',
                'USER_REGISTERED',
                'LOGIN_SUCCESS'
            ) THEN
                SELECT v.user_id INTO v_verified_uid FROM internal_security.verify_access_token_jwt(p_access_token) v;
                IF p_actor_id IS NOT NULL AND p_actor_id <> v_verified_uid THEN
                    RAISE EXCEPTION 'Audit actor mismatch' USING ERRCODE = '42501';
                END IF;
                v_final_actor := v_verified_uid;
            ELSIF p_action IN (
                'LOGIN_FAILED',
                'LOGIN_BLOCKED',
                'REFRESH_TOKEN_REUSE_DETECTED',
                'LOGOUT',
                'PASSWORD_RESET_REQUESTED',
                'PASSWORD_RESET_COMPLETED'
            ) THEN
                v_final_actor := p_actor_id;
            ELSE
                RAISE EXCEPTION 'Unauthorized global audit action for runtime role' USING ERRCODE = '42501';
            END IF;

            INSERT INTO public.audit_events (
                id, organization_id, actor_id, action, resource_type, resource_id,
                outcome, ip_address, user_agent, metadata_json, created_at
            )
            VALUES (
                v_id, NULL, v_final_actor, p_action, p_resource_type, p_resource_id,
                p_outcome, p_ip_address, p_user_agent, COALESCE(p_metadata_json, '{}'::jsonb), timezone('utc', now())
            );
            RETURN v_id;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_insert_global_audit_event(TEXT, UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_insert_global_audit_event(TEXT, UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) FROM PUBLIC, taskflow_superadmin;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_insert_global_audit_event(TEXT, UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) TO taskflow_app;")

    # 8. Lock down Super Admin functions with cryptographic SUPER_ADMIN JWT check + atomic audit logging
    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_org_slug_exists(VARCHAR);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_list_all_organizations();")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_org_slug_exists(p_access_token TEXT, p_slug VARCHAR(80))
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_is_super BOOLEAN;
        BEGIN
            SELECT v.is_superadmin INTO v_is_super FROM internal_security.verify_access_token_jwt(p_access_token) v;
            IF NOT COALESCE(v_is_super, false) THEN
                RAISE EXCEPTION 'Super Admin privileges required' USING ERRCODE = '42501';
            END IF;
            RETURN EXISTS(
                SELECT 1
                FROM public.organizations o
                WHERE o.slug = lower(trim(p_slug))
                  AND o.deleted_at IS NULL
            );
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_org_slug_exists(TEXT, VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_org_slug_exists(TEXT, VARCHAR) FROM PUBLIC, taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_org_slug_exists(TEXT, VARCHAR) TO taskflow_superadmin;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_list_all_organizations(p_access_token TEXT)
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
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_uid UUID;
            v_is_super BOOLEAN;
        BEGIN
            SELECT v.user_id, v.is_superadmin
            INTO v_uid, v_is_super
            FROM internal_security.verify_access_token_jwt(p_access_token) v;
            IF NOT COALESCE(v_is_super, false) THEN
                RAISE EXCEPTION 'Super Admin privileges required' USING ERRCODE = '42501';
            END IF;

            INSERT INTO public.audit_events (
                id, organization_id, actor_id, action, resource_type, resource_id,
                outcome, ip_address, user_agent, metadata_json, created_at
            )
            VALUES (
                gen_random_uuid(), NULL, v_uid, 'SUPERADMIN_ORG_DIRECTORY_READ', 'organization', NULL,
                'SUCCESS', NULL, NULL, '{}'::jsonb, timezone('utc', now())
            );

            RETURN QUERY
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
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_list_all_organizations(TEXT) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_list_all_organizations(TEXT) FROM PUBLIC, taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_list_all_organizations(TEXT) TO taskflow_superadmin;")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_insert_global_audit_event(
            p_access_token TEXT,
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
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_id UUID := gen_random_uuid();
            v_uid UUID;
            v_is_super BOOLEAN;
        BEGIN
            SELECT v.user_id, v.is_superadmin
            INTO v_uid, v_is_super
            FROM internal_security.verify_access_token_jwt(p_access_token) v;
            IF NOT COALESCE(v_is_super, false) THEN
                RAISE EXCEPTION 'Super Admin privileges required' USING ERRCODE = '42501';
            END IF;

            IF p_action NOT IN ('USER_ACTIVATED', 'USER_DEACTIVATED', 'SUPERADMIN_ORG_DIRECTORY_READ') THEN
                RAISE EXCEPTION 'Invalid Super Admin audit action' USING ERRCODE = '42501';
            END IF;

            INSERT INTO public.audit_events (
                id, organization_id, actor_id, action, resource_type, resource_id,
                outcome, ip_address, user_agent, metadata_json, created_at
            )
            VALUES (
                v_id, NULL, v_uid, p_action, p_resource_type, p_resource_id,
                p_outcome, p_ip_address, p_user_agent, COALESCE(p_metadata_json, '{}'::jsonb), timezone('utc', now())
            );
            RETURN v_id;
        END;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_insert_global_audit_event(TEXT, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_insert_global_audit_event(TEXT, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) FROM PUBLIC, taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_insert_global_audit_event(TEXT, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) TO taskflow_superadmin;")
    op.execute("REVOKE CREATE ON SCHEMA public FROM taskflow_rls_fn;")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO taskflow_rls_fn;")

    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_insert_global_audit_event(TEXT, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_list_all_organizations(TEXT);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_sa_org_slug_exists(TEXT, VARCHAR);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_insert_global_audit_event(TEXT, UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_list_my_projects(TEXT);")
    op.execute("DROP FUNCTION IF EXISTS public.tf_list_my_memberships(TEXT);")
    op.execute("DROP FUNCTION IF EXISTS internal_security.verify_access_token_jwt(TEXT);")
    op.execute("DROP FUNCTION IF EXISTS internal_security.hmac_sha256(BYTEA, BYTEA);")
    op.execute("DROP FUNCTION IF EXISTS internal_security.b64url_to_bytes(TEXT);")
    op.execute("DROP TABLE IF EXISTS internal_security.auth_secrets;")
    op.execute("DROP SCHEMA IF EXISTS internal_security;")

    # Restore 0003 routines on downgrade cleanly
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_insert_global_audit_event(
            p_actor_id UUID, p_action VARCHAR(80), p_resource_type VARCHAR(60),
            p_resource_id VARCHAR(80), p_outcome VARCHAR(20), p_ip_address VARCHAR(64),
            p_user_agent VARCHAR(255), p_metadata_json JSONB
        ) RETURNS UUID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE v_id UUID := gen_random_uuid();
        BEGIN
            INSERT INTO public.audit_events (
                id, organization_id, actor_id, action, resource_type, resource_id,
                outcome, ip_address, user_agent, metadata_json, created_at
            ) VALUES (
                v_id, NULL, p_actor_id, p_action, p_resource_type, p_resource_id,
                p_outcome, p_ip_address, p_user_agent, COALESCE(p_metadata_json, '{}'::jsonb), timezone('utc', now())
            );
            RETURN v_id;
        END; $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_insert_global_audit_event(UUID, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, JSONB) TO taskflow_app;")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_list_user_memberships(p_user_id UUID)
        RETURNS TABLE (membership_id UUID, organization_id UUID, organization_name VARCHAR(120), organization_slug VARCHAR(80),
            organization_status VARCHAR(20), org_description TEXT, created_by_id UUID, org_created_at TIMESTAMPTZ,
            org_updated_at TIMESTAMPTZ, role VARCHAR(20), membership_status VARCHAR(20), joined_at TIMESTAMPTZ)
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
            SELECT om.id, o.id, o.name, o.slug, o.status, o.description, o.created_by_id, o.created_at, o.updated_at, om.role, om.status, om.joined_at
            FROM public.organization_memberships om JOIN public.organizations o ON o.id = om.organization_id
            WHERE om.user_id = p_user_id AND om.status = 'ACTIVE' AND o.deleted_at IS NULL ORDER BY o.name ASC;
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
        RETURNS TABLE (project_id UUID, organization_id UUID, key VARCHAR(10), name VARCHAR(120), description TEXT,
            is_archived BOOLEAN, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ, project_role VARCHAR(20),
            organization_name VARCHAR(120), organization_slug VARCHAR(80), org_role VARCHAR(20))
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
            SELECT p.id, p.organization_id, p.key, p.name, p.description, p.is_archived, p.created_at, p.updated_at, pm.role, o.name, o.slug, om.role
            FROM public.project_memberships pm JOIN public.projects p ON p.id = pm.project_id
            JOIN public.organizations o ON o.id = p.organization_id
            JOIN public.organization_memberships om ON om.organization_id = o.id AND om.user_id = p_user_id
            WHERE pm.user_id = p_user_id AND p.deleted_at IS NULL AND o.deleted_at IS NULL AND o.status = 'ACTIVE' AND om.status = 'ACTIVE'
            ORDER BY o.name ASC, p.key ASC;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_list_user_projects(UUID) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_list_user_projects(UUID) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_list_user_projects(UUID) TO taskflow_app;")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_org_slug_exists(p_slug VARCHAR(80))
        RETURNS BOOLEAN LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
            SELECT EXISTS(SELECT 1 FROM public.organizations o WHERE o.slug = lower(trim(p_slug)) AND o.deleted_at IS NULL);
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_org_slug_exists(VARCHAR) OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_org_slug_exists(VARCHAR) FROM PUBLIC, taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_org_slug_exists(VARCHAR) TO taskflow_superadmin;")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_sa_list_all_organizations()
        RETURNS TABLE (id UUID, name VARCHAR(120), slug VARCHAR(80), description TEXT, status VARCHAR(20), created_by_id UUID, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ)
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
            SELECT o.id, o.name, o.slug, o.description, o.status, o.created_by_id, o.created_at, o.updated_at FROM public.organizations o WHERE o.deleted_at IS NULL ORDER BY o.name ASC;
        $$;
        """
    )
    op.execute("ALTER FUNCTION public.tf_sa_list_all_organizations() OWNER TO taskflow_rls_fn;")
    op.execute("REVOKE ALL ON FUNCTION public.tf_sa_list_all_organizations() FROM PUBLIC, taskflow_app;")
    op.execute("GRANT EXECUTE ON FUNCTION public.tf_sa_list_all_organizations() TO taskflow_superadmin;")
    op.execute("REVOKE CREATE ON SCHEMA public FROM taskflow_rls_fn;")
