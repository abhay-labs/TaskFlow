"""Stage 5E P0-A: kid-aware JWT keyring rotation, issuer/audience policy, and sync status verification.

Revision ID: 0012_stage5e_jwt_keyring
Revises: 0011_stage5d_email_reliability
Create Date: 2026-12-12 23:55:00
"""
from typing import Sequence, Union
from alembic import op

revision: str = "0012_stage5e_jwt_keyring"
down_revision: Union[str, None] = "0011_stage5d_email_reliability"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO taskflow_rls_fn;")

    # 1. Extend internal_security.auth_secrets for explicit signing vs time-bounded verify rotation keys
    op.execute(
        """
        ALTER TABLE internal_security.auth_secrets
            ADD COLUMN IF NOT EXISTS key_role TEXT NOT NULL DEFAULT 'verify',
            ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ NULL;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'ck_internal_auth_secrets_key_role'
            ) THEN
                ALTER TABLE internal_security.auth_secrets
                    ADD CONSTRAINT ck_internal_auth_secrets_key_role
                    CHECK (key_role IN ('signing', 'verify', 'retired'));
            END IF;
        END
        $$;
        """
    )
    op.execute(
        """
        WITH chosen AS (
            SELECT key_id
            FROM internal_security.auth_secrets
            WHERE is_active = true
            ORDER BY (key_id = 'primary') DESC, updated_at DESC
            LIMIT 1
        )
        UPDATE internal_security.auth_secrets a
        SET key_role = CASE
            WHEN a.key_id IN (SELECT key_id FROM chosen) THEN 'signing'
            WHEN a.is_active THEN 'verify'
            ELSE 'retired'
        END;
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_internal_auth_secrets_one_signing
            ON internal_security.auth_secrets ((key_role))
            WHERE key_role = 'signing' AND is_active = true;
        """
    )

    # 2. Store expected non-secret JWT issuer/audience policy inside internal_security
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS internal_security.auth_jwt_policy (
            policy_id BOOLEAN PRIMARY KEY DEFAULT true CHECK (policy_id = true),
            issuer TEXT NOT NULL,
            audience TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
        );
        """
    )
    op.execute("ALTER TABLE internal_security.auth_jwt_policy OWNER TO taskflow_rls_fn;")
    op.execute(
        "REVOKE ALL ON TABLE internal_security.auth_jwt_policy FROM PUBLIC, taskflow_app, taskflow_superadmin;"
    )
    op.execute(
        """
        INSERT INTO internal_security.auth_jwt_policy (policy_id, issuer, audience)
        VALUES (true, 'taskflow.api', 'taskflow.clients')
        ON CONFLICT (policy_id) DO NOTHING;
        """
    )

    # 3. Upgrade verify_access_token_jwt to enforce kid matching, rotation expiry, and policy iss/aud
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
            v_kid TEXT;
            v_sig BYTEA;
            v_signing_input BYTEA;
            v_hmac_secret TEXT;
            v_expected BYTEA;
            v_diff INT := 0;
            v_i INT;
            v_issuer TEXT;
            v_audience TEXT;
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

            v_kid := NULLIF(trim(coalesce(v_header->>'kid', '')), '');
            IF v_kid IS NULL THEN
                RAISE EXCEPTION 'Missing token key identifier' USING ERRCODE = '28000';
            END IF;

            v_sig := internal_security.b64url_to_bytes(v_parts[3]);
            IF octet_length(v_sig) <> 32 THEN
                RAISE EXCEPTION 'Invalid signature length' USING ERRCODE = '28000';
            END IF;

            SELECT s.hmac_secret
            INTO v_hmac_secret
            FROM internal_security.auth_secrets s
            WHERE s.key_id = v_kid
              AND s.is_active = true
              AND s.key_role IN ('signing', 'verify')
              AND (s.expires_at IS NULL OR s.expires_at > clock_timestamp())
            LIMIT 1;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Unknown or retired token key identifier' USING ERRCODE = '28000';
            END IF;

            v_signing_input := convert_to(v_parts[1] || '.' || v_parts[2], 'UTF8');
            v_expected := internal_security.hmac_sha256(convert_to(v_hmac_secret, 'UTF8'), v_signing_input);
            FOR v_i IN 0..31 LOOP
                v_diff := v_diff | (get_byte(v_sig, v_i) # get_byte(v_expected, v_i));
            END LOOP;
            IF v_diff <> 0 THEN
                RAISE EXCEPTION 'Invalid access token signature' USING ERRCODE = '28000';
            END IF;

            SELECT p.issuer, p.audience
            INTO v_issuer, v_audience
            FROM internal_security.auth_jwt_policy p
            WHERE p.policy_id = true;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'JWT policy not initialized' USING ERRCODE = '28000';
            END IF;

            v_payload := convert_from(internal_security.b64url_to_bytes(v_parts[2]), 'UTF8')::jsonb;
            IF coalesce(v_payload->>'iss', '') <> v_issuer
               OR coalesce(v_payload->>'aud', '') <> v_audience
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
    op.execute(
        "REVOKE ALL ON FUNCTION internal_security.verify_access_token_jwt(TEXT) "
        "FROM PUBLIC, taskflow_app, taskflow_superadmin;"
    )

    # 4. Non-secret synchronization verification function callable by runtime taskflow_app
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.tf_check_jwt_keyring_status(
            p_expected_active_kid TEXT,
            p_expected_active_digest TEXT,
            p_expected_issuer TEXT,
            p_expected_audience TEXT,
            p_expected_verify_kids TEXT[],
            p_expected_verify_digests TEXT[]
        )
        RETURNS TABLE (is_synchronized BOOLEAN, status_code TEXT)
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public, internal_security
        AS $$
        DECLARE
            v_issuer TEXT;
            v_audience TEXT;
            v_active_kid TEXT;
            v_active_digest TEXT;
            v_expected_len INT;
            v_db_verify_count INT;
            v_matched_count INT;
        BEGIN
            SELECT p.issuer, p.audience
            INTO v_issuer, v_audience
            FROM internal_security.auth_jwt_policy p
            WHERE p.policy_id = true;

            IF NOT FOUND THEN
                RETURN QUERY SELECT false, 'policy_not_initialized'::TEXT;
                RETURN;
            END IF;

            IF v_issuer <> coalesce(p_expected_issuer, '')
               OR v_audience <> coalesce(p_expected_audience, '') THEN
                RETURN QUERY SELECT false, 'issuer_audience_mismatch'::TEXT;
                RETURN;
            END IF;

            SELECT
                s.key_id,
                pg_catalog.encode(
                    pg_catalog.sha256(
                        pg_catalog.convert_to('taskflow-keyring-v1|' || s.key_id || '|' || s.hmac_secret, 'UTF8')
                    ),
                    'hex'
                )
            INTO v_active_kid, v_active_digest
            FROM internal_security.auth_secrets s
            WHERE s.key_role = 'signing'
              AND s.is_active = true
              AND (s.expires_at IS NULL OR s.expires_at > clock_timestamp())
            LIMIT 1;

            IF NOT FOUND THEN
                RETURN QUERY SELECT false, 'missing_active_signing_key'::TEXT;
                RETURN;
            END IF;

            IF v_active_kid <> coalesce(p_expected_active_kid, '') THEN
                RETURN QUERY SELECT false, 'active_key_id_mismatch'::TEXT;
                RETURN;
            END IF;

            IF v_active_digest <> coalesce(p_expected_active_digest, '') THEN
                RETURN QUERY SELECT false, 'active_key_secret_mismatch'::TEXT;
                RETURN;
            END IF;

            v_expected_len := COALESCE(array_length(p_expected_verify_kids, 1), 0);
            IF v_expected_len <> COALESCE(array_length(p_expected_verify_digests, 1), 0) THEN
                RETURN QUERY SELECT false, 'invalid_verify_keyring_input'::TEXT;
                RETURN;
            END IF;

            SELECT COUNT(*)::INT
            INTO v_db_verify_count
            FROM internal_security.auth_secrets s
            WHERE s.key_role = 'verify'
              AND s.is_active = true
              AND (s.expires_at IS NULL OR s.expires_at > clock_timestamp());

            IF v_db_verify_count <> v_expected_len THEN
                RETURN QUERY SELECT false, 'verify_keyring_mismatch'::TEXT;
                RETURN;
            END IF;

            IF v_expected_len > 0 THEN
                WITH expected_pairs AS (
                    SELECT
                        p_expected_verify_kids[idx] AS kid,
                        p_expected_verify_digests[idx] AS digest
                    FROM pg_catalog.generate_series(1, v_expected_len) AS idx
                )
                SELECT COUNT(*)::INT
                INTO v_matched_count
                FROM internal_security.auth_secrets s
                JOIN expected_pairs e
                  ON e.kid = s.key_id
                 AND e.digest = pg_catalog.encode(
                        pg_catalog.sha256(
                            pg_catalog.convert_to('taskflow-keyring-v1|' || s.key_id || '|' || s.hmac_secret, 'UTF8')
                        ),
                        'hex'
                     )
                WHERE s.key_role = 'verify'
                  AND s.is_active = true
                  AND (s.expires_at IS NULL OR s.expires_at > clock_timestamp());

                IF v_matched_count <> v_expected_len THEN
                    RETURN QUERY SELECT false, 'verify_keyring_mismatch'::TEXT;
                    RETURN;
                END IF;
            END IF;

            RETURN QUERY SELECT true, 'ok'::TEXT;
        END;
        $$;
        """
    )
    op.execute(
        "ALTER FUNCTION public.tf_check_jwt_keyring_status(TEXT, TEXT, TEXT, TEXT, TEXT[], TEXT[]) "
        "OWNER TO taskflow_rls_fn;"
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public.tf_check_jwt_keyring_status(TEXT, TEXT, TEXT, TEXT, TEXT[], TEXT[]) "
        "FROM PUBLIC, taskflow_superadmin;"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.tf_check_jwt_keyring_status(TEXT, TEXT, TEXT, TEXT, TEXT[], TEXT[]) "
        "TO taskflow_app;"
    )
    op.execute("REVOKE CREATE ON SCHEMA public FROM taskflow_rls_fn;")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO taskflow_rls_fn;")
    op.execute(
        "DROP FUNCTION IF EXISTS public.tf_check_jwt_keyring_status(TEXT, TEXT, TEXT, TEXT, TEXT[], TEXT[]);"
    )

    # Restore 0004 verify_access_token_jwt cleanly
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
    op.execute(
        "REVOKE ALL ON FUNCTION internal_security.verify_access_token_jwt(TEXT) "
        "FROM PUBLIC, taskflow_app, taskflow_superadmin;"
    )

    op.execute("DROP TABLE IF EXISTS internal_security.auth_jwt_policy;")
    op.execute("DROP INDEX IF EXISTS internal_security.uq_internal_auth_secrets_one_signing;")
    op.execute(
        "ALTER TABLE internal_security.auth_secrets DROP CONSTRAINT IF EXISTS ck_internal_auth_secrets_key_role;"
    )
    op.execute(
        """
        ALTER TABLE internal_security.auth_secrets
            DROP COLUMN IF EXISTS expires_at,
            DROP COLUMN IF EXISTS key_role;
        """
    )
    op.execute("REVOKE CREATE ON SCHEMA public FROM taskflow_rls_fn;")
