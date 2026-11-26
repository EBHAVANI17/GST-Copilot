"""IAM and Multi-Tenancy Foundation (Proposed Baseline v3.5 Milestone 1.0).

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Role Provisioning (Idempotent DO block)
    op.execute("""
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_app_user') THEN
        CREATE ROLE gst_app_user WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE
            NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_control_plane_user') THEN
        CREATE ROLE gst_control_plane_user WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_migrator') THEN
        CREATE ROLE gst_migrator WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_schema_owner') THEN
        CREATE ROLE gst_schema_owner WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE;
    END IF;
    GRANT gst_schema_owner TO gst_migrator;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_ledger_writer') THEN
        CREATE ROLE gst_ledger_writer WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE
            NOBYPASSRLS;
    END IF;
    GRANT gst_ledger_writer TO gst_migrator;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_identity_verifier') THEN
        CREATE ROLE gst_identity_verifier WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB
            NOCREATEROLE NOBYPASSRLS;
    END IF;
END $$;
    """)

    # 2. Extension
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    # 3. Create IAM & Multi-Tenancy Tables
    op.create_table(
        "tenants",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("primary_gstin", sa.String(15), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "tenant_memberships",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            sa.String(64),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(64),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("invited_by", sa.String(64)),
        sa.Column("invited_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by", sa.String(64)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_user"),
        sa.CheckConstraint(
            "role IN ('TENANT_ADMIN', 'ACCOUNTANT', 'REVIEWER', 'AUDITOR', 'READ_ONLY')",
            name="chk_valid_role",
        ),
        sa.CheckConstraint(
            "status IN ('INVITED', 'ACTIVE', 'SUSPENDED', 'REVOKED')",
            name="chk_membership_status",
        ),
    )

    op.create_table(
        "identity_signing_keys",
        sa.Column("key_id", sa.String(64), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(64),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("key_material", sa.LargeBinary(), nullable=False),
        sa.Column(
            "algorithm",
            sa.String(20),
            nullable=False,
            server_default="HMAC_SHA256",
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "not_before", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("not_after", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("algorithm = 'HMAC_SHA256'", name="chk_signing_key_algorithm"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="chk_signing_key_status"),
        sa.CheckConstraint("octet_length(key_material) = 32", name="chk_key_material_length"),
        sa.CheckConstraint("not_after IS NULL OR not_after >= not_before", name="chk_key_window"),
    )

    op.create_table(
        "identity_assertion_nonces",
        sa.Column(
            "key_id",
            sa.String(64),
            sa.ForeignKey("identity_signing_keys.key_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("nonce", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(64),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column(
            "consumed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "tenant_membership_audit_log",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            sa.String(64),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("actor_user_id", sa.String(64), nullable=False),
        sa.Column("target_user_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("old_role", sa.String(30)),
        sa.Column("new_role", sa.String(30)),
        sa.Column("old_status", sa.String(20)),
        sa.Column("new_status", sa.String(20)),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor_jwt_jti", sa.String(64)),
        sa.Column("client_ip", sa.String(45)),
        sa.Column(
            "timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    # 4. Truncate & Immutability Trigger Functions
    op.execute("""
CREATE OR REPLACE FUNCTION trg_prevent_truncate_immutable()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only. TRUNCATE operations are forbidden.',
        TG_TABLE_NAME;
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE FUNCTION trg_prevent_delete_immutable()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only. DELETE operations are forbidden.',
        TG_TABLE_NAME;
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE FUNCTION trg_prevent_update_immutable()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only. UPDATE operations are forbidden.',
        TG_TABLE_NAME;
END;
$$;
    """)

    # 5. Attach Triggers & Arm with ENABLE ALWAYS
    op.execute("""
CREATE TRIGGER trg_tenants_notruncate BEFORE TRUNCATE ON tenants
    FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();
    """)
    op.execute("""
CREATE TRIGGER trg_users_notruncate BEFORE TRUNCATE ON users
    FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();
    """)
    op.execute("""
CREATE TRIGGER trg_tenant_memberships_notruncate BEFORE TRUNCATE ON tenant_memberships
    FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();
    """)
    op.execute("""
CREATE TRIGGER trg_tenant_membership_audit_notruncate BEFORE TRUNCATE ON tenant_membership_audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();
    """)
    op.execute("ALTER TABLE tenants ENABLE ALWAYS TRIGGER trg_tenants_notruncate;")
    op.execute("ALTER TABLE users ENABLE ALWAYS TRIGGER trg_users_notruncate;")
    op.execute(
        "ALTER TABLE tenant_memberships ENABLE ALWAYS TRIGGER trg_tenant_memberships_notruncate;"
    )
    op.execute(
        "ALTER TABLE tenant_membership_audit_log ENABLE ALWAYS TRIGGER"
        " trg_tenant_membership_audit_notruncate;"
    )
    op.execute("""
CREATE TRIGGER trg_tenant_membership_audit_nodelete BEFORE DELETE ON tenant_membership_audit_log
    FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();
    """)
    op.execute("""
CREATE TRIGGER trg_tenant_membership_audit_noupdate BEFORE UPDATE ON tenant_membership_audit_log
    FOR EACH ROW EXECUTE FUNCTION trg_prevent_update_immutable();
    """)
    op.execute(
        "ALTER TABLE tenant_membership_audit_log ENABLE ALWAYS TRIGGER"
        " trg_tenant_membership_audit_nodelete;"
    )
    op.execute(
        "ALTER TABLE tenant_membership_audit_log ENABLE ALWAYS TRIGGER"
        " trg_tenant_membership_audit_noupdate;"
    )

    # 6. HMAC Assertion Functions
    op.execute("""
CREATE OR REPLACE FUNCTION fn_verify_identity_assertion(
    p_tenant_id VARCHAR(64),
    p_user_id VARCHAR(64),
    p_assertion JSONB
) RETURNS VARCHAR(64)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_key      identity_signing_keys%ROWTYPE;
    v_key_id   VARCHAR(64);
    v_nonce    UUID;
    v_iat      BIGINT;
    v_exp      BIGINT;
    v_sig      BYTEA;
    v_role     TEXT;
    v_reqhash  TEXT;
    v_payload  TEXT;
    v_inserted INTEGER;
BEGIN
    IF p_assertion IS NULL OR jsonb_typeof(p_assertion) <> 'object' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: identity assertion is missing or malformed'
            USING ERRCODE = '42501';
    END IF;

    BEGIN
        v_key_id  := p_assertion->>'key_id';
        v_nonce   := (p_assertion->>'nonce')::UUID;
        v_iat     := (p_assertion->>'issued_at')::BIGINT;
        v_exp     := (p_assertion->>'expires_at')::BIGINT;
        v_sig     := decode(p_assertion->>'signature', 'base64');
        v_role    := COALESCE(p_assertion->>'role', '');
        v_reqhash := COALESCE(p_assertion->>'request_hash', '');
    EXCEPTION WHEN others THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: identity assertion fields are malformed'
            USING ERRCODE = '42501';
    END;

    IF (p_assertion->>'v') IS DISTINCT FROM '1'
       OR (p_assertion->>'tenant_id') IS DISTINCT FROM p_tenant_id
       OR (p_assertion->>'user_id') IS DISTINCT FROM p_user_id
       OR v_role = ''
       OR v_reqhash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: assertion subject, version or request
            binding is invalid'
            USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_key FROM identity_signing_keys WHERE key_id = v_key_id;
    IF NOT FOUND
       OR v_key.tenant_id <> p_tenant_id
       OR NOT (v_key.status = 'ACTIVE'
               OR (v_key.status = 'RETIRED' AND v_key.not_after IS NOT NULL AND NOW() <=
                   v_key.not_after))
       OR v_key.not_before > NOW() THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: signing key is unknown, out of window or
            bound to another tenant'
            USING ERRCODE = '42501';
    END IF;

    -- Maximum assertion lifetime is 300 seconds; 60 seconds of clock skew is tolerated on
    -- issued_at only.
    IF v_exp <= v_iat OR v_exp - v_iat > 300
       OR to_timestamp(v_iat) < NOW() - INTERVAL '60 seconds'
       OR to_timestamp(v_exp) < NOW() THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: identity assertion is outside its validity
            window'
            USING ERRCODE = '42501';
    END IF;

    v_payload := 'v1|'
        || octet_length(p_tenant_id) || ':' || p_tenant_id || '|'
        || octet_length(p_user_id) || ':' || p_user_id || '|'
        || octet_length(v_role) || ':' || v_role || '|'
        || v_nonce::TEXT || '|'
        || v_iat::TEXT || '|'
        || v_exp::TEXT || '|'
        || v_reqhash;

    IF hmac(v_payload, v_key.key_material, 'sha256') IS DISTINCT FROM v_sig THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: identity assertion signature is invalid'
            USING ERRCODE = '42501';
    END IF;

    INSERT INTO identity_assertion_nonces (key_id, nonce, tenant_id, user_id, expires_at)
    VALUES (v_key_id, v_nonce, p_tenant_id, p_user_id, to_timestamp(v_exp))
    ON CONFLICT (key_id, nonce) DO NOTHING;
    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    IF v_inserted = 0 THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: identity assertion nonce has already been
            consumed'
            USING ERRCODE = '42501';
    END IF;

    RETURN v_key_id;
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE FUNCTION fn_assert_actor(
    p_tenant_id VARCHAR(64),
    p_user_id VARCHAR(64),
    p_assertion JSONB
) RETURNS VOID
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    PERFORM fn_verify_identity_assertion(p_tenant_id, p_user_id, p_assertion);
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE FUNCTION fn_transaction_identity_assertion()
RETURNS JSONB
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_raw TEXT;
BEGIN
    v_raw := NULLIF(current_setting('app.identity_assertion', true), '');
    IF v_raw IS NULL THEN
        RETURN NULL;
    END IF;
    BEGIN
        RETURN v_raw::JSONB;
    EXCEPTION WHEN others THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: app.identity_assertion is not valid JSON'
            USING ERRCODE = '42501';
    END;
END;
$$;
    """)

    # 7. Administrative Stored Procedures
    op.execute("""
CREATE OR REPLACE PROCEDURE sp_admin_invite_member(
    p_tenant_id VARCHAR(64),
    p_target_email VARCHAR(255),
    p_target_full_name VARCHAR(255),
    p_role VARCHAR(30),
    p_actor_user_id VARCHAR(64),
    p_reason TEXT,
    p_jwt_jti VARCHAR(64),
    p_client_ip VARCHAR(45)
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_actor_role VARCHAR(30);
    v_actor_status VARCHAR(20);
    v_target_user_id VARCHAR(64);
BEGIN
    IF current_setting('app.current_tenant_id', true) IS NULL OR
       p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'Tenant context mismatch: Parameter tenant % does not match authenticated
            session tenant %',
                        p_tenant_id, current_setting('app.current_tenant_id', true);
    END IF;

    IF current_setting('app.authenticated_user_id', true) IS NULL OR
       p_actor_user_id IS DISTINCT FROM current_setting('app.authenticated_user_id', true) THEN
        RAISE EXCEPTION 'Authentication mismatch: Caller-supplied actor % does not match
            authenticated session identity %',
                        p_actor_user_id, current_setting('app.authenticated_user_id', true);
    END IF;

    SELECT role, status INTO v_actor_role, v_actor_status
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_actor_user_id;

    IF v_actor_role IS NULL OR v_actor_role != 'TENANT_ADMIN' OR v_actor_status != 'ACTIVE' THEN
        RAISE EXCEPTION 'Privilege violation: Only active TENANT_ADMIN can invite new members.';
    END IF;

    IF p_role NOT IN ('TENANT_ADMIN', 'ACCOUNTANT', 'REVIEWER', 'AUDITOR', 'READ_ONLY') THEN
        RAISE EXCEPTION 'Invalid role specified: %', p_role;
    END IF;

    SELECT id INTO v_target_user_id FROM public.users WHERE email = p_target_email;
    IF v_target_user_id IS NULL THEN
        v_target_user_id := 'usr_' || gen_random_uuid()::text;
        INSERT INTO public.users (id, email, full_name, is_active)
        VALUES (v_target_user_id, p_target_email, p_target_full_name, TRUE);
    END IF;

    IF EXISTS (
        SELECT 1 FROM public.tenant_memberships
        WHERE tenant_id = p_tenant_id AND user_id = v_target_user_id AND status = 'ACTIVE'
    ) THEN
        RAISE EXCEPTION 'User % is already an active member of tenant %', p_target_email,
            p_tenant_id;
    END IF;

    INSERT INTO public.tenant_memberships (
        tenant_id, user_id, role, status, invited_by, invited_at, updated_at
    ) VALUES (
        p_tenant_id, v_target_user_id, p_role, 'INVITED', p_actor_user_id, NOW(), NOW()
    ) ON CONFLICT (tenant_id, user_id) DO UPDATE
    SET role = EXCLUDED.role, status = 'INVITED', invited_by = EXCLUDED.invited_by,
        invited_at = EXCLUDED.invited_at, updated_at = NOW();

    INSERT INTO public.tenant_membership_audit_log (
        tenant_id, actor_user_id, target_user_id, action, new_role, new_status,
        reason, actor_jwt_jti, client_ip
    ) VALUES (
        p_tenant_id, p_actor_user_id, v_target_user_id, 'INVITE', p_role, 'INVITED',
        p_reason, p_jwt_jti, p_client_ip
    );
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE PROCEDURE sp_admin_accept_invitation(
    p_tenant_id VARCHAR(64),
    p_user_id VARCHAR(64),
    p_jwt_jti VARCHAR(64),
    p_client_ip VARCHAR(45)
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_current_status VARCHAR(20);
    v_role VARCHAR(30);
BEGIN
    IF current_setting('app.current_tenant_id', true) IS NULL OR
       p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'Tenant context mismatch: Parameter tenant % does not match authenticated
            session tenant %',
                        p_tenant_id, current_setting('app.current_tenant_id', true);
    END IF;

    IF current_setting('app.authenticated_user_id', true) IS NULL OR
       p_user_id IS DISTINCT FROM current_setting('app.authenticated_user_id', true) THEN
        RAISE EXCEPTION 'Authentication mismatch: Caller % cannot accept invitation on behalf of
            user %',
                        current_setting('app.authenticated_user_id', true), p_user_id;
    END IF;

    SELECT status, role INTO v_current_status, v_role
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_user_id;

    IF v_current_status IS NULL THEN
        RAISE EXCEPTION 'Membership invitation not found for user % in tenant %', p_user_id,
            p_tenant_id;
    END IF;

    IF v_current_status != 'INVITED' THEN
        RAISE EXCEPTION 'Cannot accept invitation: membership is currently in % status',
            v_current_status;
    END IF;

    UPDATE public.tenant_memberships
    SET status = 'ACTIVE', updated_at = NOW()
    WHERE tenant_id = p_tenant_id AND user_id = p_user_id;

    INSERT INTO public.tenant_membership_audit_log (
        tenant_id, actor_user_id, target_user_id, action, old_status, new_status,
        new_role, reason, actor_jwt_jti, client_ip
    ) VALUES (
        p_tenant_id, p_user_id, p_user_id, 'ACCEPT', 'INVITED', 'ACTIVE',
        v_role, 'User accepted membership invitation', p_jwt_jti, p_client_ip
    );
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE PROCEDURE sp_admin_update_membership_role(
    p_tenant_id VARCHAR(64),
    p_target_user_id VARCHAR(64),
    p_new_role VARCHAR(30),
    p_actor_user_id VARCHAR(64),
    p_reason TEXT,
    p_jwt_jti VARCHAR(64),
    p_client_ip VARCHAR(45)
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_actor_role VARCHAR(30);
    v_actor_status VARCHAR(20);
    v_old_role VARCHAR(30);
    v_target_status VARCHAR(20);
BEGIN
    IF current_setting('app.current_tenant_id', true) IS NULL OR
       p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'Tenant context mismatch: Parameter tenant % does not match authenticated
            session tenant %',
                        p_tenant_id, current_setting('app.current_tenant_id', true);
    END IF;

    IF current_setting('app.authenticated_user_id', true) IS NULL OR
       p_actor_user_id IS DISTINCT FROM current_setting('app.authenticated_user_id', true) THEN
        RAISE EXCEPTION 'Authentication mismatch: Caller-supplied actor % does not match
            authenticated session identity %',
                        p_actor_user_id, current_setting('app.authenticated_user_id', true);
    END IF;

    SELECT role, status INTO v_actor_role, v_actor_status
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_actor_user_id;

    IF v_actor_role IS NULL OR v_actor_role != 'TENANT_ADMIN' OR v_actor_status != 'ACTIVE' THEN
        RAISE EXCEPTION 'Privilege violation: Only active TENANT_ADMIN can modify memberships.';
    END IF;

    IF p_target_user_id = p_actor_user_id THEN
        RAISE EXCEPTION 'Privilege violation: Administrators cannot alter their own membership
            role.';
    END IF;

    IF p_new_role NOT IN ('TENANT_ADMIN', 'ACCOUNTANT', 'REVIEWER', 'AUDITOR', 'READ_ONLY') THEN
        RAISE EXCEPTION 'Invalid role specified: %', p_new_role;
    END IF;

    SELECT role, status INTO v_old_role, v_target_status
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_target_user_id;

    IF v_old_role IS NULL OR v_target_status != 'ACTIVE' THEN
        RAISE EXCEPTION 'Target user membership not found or inactive for tenant %', p_tenant_id;
    END IF;

    UPDATE public.tenant_memberships
    SET role = p_new_role, updated_at = NOW()
    WHERE tenant_id = p_tenant_id AND user_id = p_target_user_id;

    INSERT INTO public.tenant_membership_audit_log (
        tenant_id, actor_user_id, target_user_id, action, old_role, new_role,
        old_status, new_status, reason, actor_jwt_jti, client_ip
    ) VALUES (
        p_tenant_id, p_actor_user_id, p_target_user_id, 'ROLE_CHANGE', v_old_role, p_new_role,
        v_target_status, v_target_status, p_reason, p_jwt_jti, p_client_ip
    );
END;
$$;
    """)
    op.execute("""
CREATE OR REPLACE PROCEDURE sp_admin_revoke_or_suspend_membership(
    p_tenant_id VARCHAR(64),
    p_target_user_id VARCHAR(64),
    p_new_status VARCHAR(20),
    p_actor_user_id VARCHAR(64),
    p_reason TEXT,
    p_jwt_jti VARCHAR(64),
    p_client_ip VARCHAR(45)
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_actor_role VARCHAR(30);
    v_actor_status VARCHAR(20);
    v_old_status VARCHAR(20);
    v_target_role VARCHAR(30);
    v_admin_count INTEGER;
BEGIN
    IF current_setting('app.current_tenant_id', true) IS NULL OR
       p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'Tenant context mismatch: Parameter tenant % does not match authenticated
            session tenant %',
                        p_tenant_id, current_setting('app.current_tenant_id', true);
    END IF;

    IF current_setting('app.authenticated_user_id', true) IS NULL OR
       p_actor_user_id IS DISTINCT FROM current_setting('app.authenticated_user_id', true) THEN
        RAISE EXCEPTION 'Authentication mismatch: Caller-supplied actor % does not match
            authenticated session identity %',
                        p_actor_user_id, current_setting('app.authenticated_user_id', true);
    END IF;

    SELECT role, status INTO v_actor_role, v_actor_status
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_actor_user_id;

    IF v_actor_role IS NULL OR v_actor_role != 'TENANT_ADMIN' OR v_actor_status != 'ACTIVE' THEN
        RAISE EXCEPTION 'Privilege violation: Only active TENANT_ADMIN can revoke memberships.';
    END IF;

    IF p_new_status NOT IN ('SUSPENDED', 'REVOKED') THEN
        RAISE EXCEPTION 'Invalid status specified: % (must be SUSPENDED or REVOKED)', p_new_status;
    END IF;

    SELECT role, status INTO v_target_role, v_old_status
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_target_user_id;

    IF v_old_status IS NULL THEN
        RAISE EXCEPTION 'Target membership not found for user % in tenant %', p_target_user_id,
            p_tenant_id;
    END IF;

    IF v_target_role = 'TENANT_ADMIN' AND v_old_status = 'ACTIVE' THEN
        SELECT COUNT(*) INTO v_admin_count
        FROM public.tenant_memberships
        WHERE tenant_id = p_tenant_id AND role = 'TENANT_ADMIN' AND status = 'ACTIVE' AND user_id
            != p_target_user_id;

        IF v_admin_count = 0 THEN
            RAISE EXCEPTION 'Anti-lockout violation: Cannot revoke or suspend the sole active
                TENANT_ADMIN for tenant %', p_tenant_id;
        END IF;
    END IF;

    UPDATE public.tenant_memberships
    SET status = p_new_status, revoked_by = p_actor_user_id, revoked_at = NOW(), updated_at = NOW()
    WHERE tenant_id = p_tenant_id AND user_id = p_target_user_id;

    INSERT INTO public.tenant_membership_audit_log (
        tenant_id, actor_user_id, target_user_id, action, old_role, new_role,
        old_status, new_status, reason, actor_jwt_jti, client_ip
    ) VALUES (
        p_tenant_id, p_actor_user_id, p_target_user_id,
        CASE WHEN p_new_status = 'SUSPENDED' THEN 'SUSPEND' ELSE 'REVOKE' END,
        v_target_role, v_target_role, v_old_status, p_new_status, p_reason, p_jwt_jti, p_client_ip
    );
END;
$$;
    """)

    # 8. Ownership Assignment
    op.execute("ALTER TABLE tenants OWNER TO gst_schema_owner;")
    op.execute("ALTER TABLE users OWNER TO gst_schema_owner;")
    op.execute("ALTER TABLE tenant_memberships OWNER TO gst_schema_owner;")
    op.execute("ALTER TABLE tenant_membership_audit_log OWNER TO gst_schema_owner;")
    op.execute("ALTER TABLE identity_signing_keys OWNER TO gst_schema_owner;")
    op.execute("ALTER TABLE identity_assertion_nonces OWNER TO gst_schema_owner;")

    op.execute(
        "ALTER FUNCTION fn_verify_identity_assertion(VARCHAR, VARCHAR, JSONB)"
        " OWNER TO gst_identity_verifier;"
    )
    op.execute("ALTER FUNCTION fn_assert_actor(VARCHAR, VARCHAR, JSONB) OWNER TO gst_schema_owner;")
    op.execute("ALTER FUNCTION fn_transaction_identity_assertion() OWNER TO gst_schema_owner;")

    op.execute("ALTER PROCEDURE sp_admin_invite_member OWNER TO gst_schema_owner;")
    op.execute("ALTER PROCEDURE sp_admin_accept_invitation OWNER TO gst_schema_owner;")
    op.execute("ALTER PROCEDURE sp_admin_update_membership_role OWNER TO gst_schema_owner;")
    op.execute("ALTER PROCEDURE sp_admin_revoke_or_suspend_membership OWNER TO gst_schema_owner;")

    op.execute("ALTER FUNCTION trg_prevent_truncate_immutable OWNER TO gst_schema_owner;")
    op.execute("ALTER FUNCTION trg_prevent_delete_immutable OWNER TO gst_schema_owner;")
    op.execute("ALTER FUNCTION trg_prevent_update_immutable OWNER TO gst_schema_owner;")

    # 9. Row Level Security Enablement
    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE tenants FORCE ROW LEVEL SECURITY;")

    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY;")

    op.execute("ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE tenant_memberships FORCE ROW LEVEL SECURITY;")

    op.execute("ALTER TABLE tenant_membership_audit_log ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE tenant_membership_audit_log FORCE ROW LEVEL SECURITY;")

    op.execute("ALTER TABLE identity_signing_keys ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE identity_signing_keys FORCE ROW LEVEL SECURITY;")

    op.execute("ALTER TABLE identity_assertion_nonces ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE identity_assertion_nonces FORCE ROW LEVEL SECURITY;")

    # 10. RLS Policies
    op.execute("""
CREATE POLICY tenants_isolation_policy ON tenants FOR SELECT TO gst_app_user
    USING (id = current_setting('app.current_tenant_id', true));
    """)
    op.execute("""
CREATE POLICY users_shared_tenant_policy ON users FOR SELECT TO gst_app_user
    USING (id IN (
        SELECT tm.user_id FROM tenant_memberships tm
        WHERE tm.tenant_id = current_setting('app.current_tenant_id', true)
    ));
    """)
    op.execute("""
CREATE POLICY tenant_memberships_select_policy ON tenant_memberships FOR SELECT TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true));
    """)
    op.execute("""
CREATE POLICY admin_schema_owner_memberships_policy ON tenant_memberships
    FOR ALL TO gst_schema_owner
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
    """)
    op.execute("""
CREATE POLICY admin_schema_owner_membership_audit_policy ON tenant_membership_audit_log
    FOR ALL TO gst_schema_owner
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
    """)
    op.execute("""
CREATE POLICY admin_schema_owner_users_policy ON users
    FOR ALL TO gst_schema_owner
    USING (true)
    WITH CHECK (true);
    """)
    op.execute("""
CREATE POLICY tenant_membership_audit_policy ON tenant_membership_audit_log FOR SELECT TO
    gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true));
    """)
    op.execute("""
CREATE POLICY owner_identity_keys_policy ON identity_signing_keys
    FOR ALL TO gst_schema_owner, gst_migrator
    USING (TRUE) WITH CHECK (TRUE);
    """)
    op.execute("""
CREATE POLICY identity_verifier_keys_policy ON identity_signing_keys
    FOR SELECT TO gst_identity_verifier
    USING (TRUE);
    """)
    op.execute("""
CREATE POLICY owner_identity_nonces_policy ON identity_assertion_nonces
    FOR ALL TO gst_schema_owner, gst_migrator
    USING (TRUE) WITH CHECK (TRUE);
    """)
    op.execute("""
CREATE POLICY identity_verifier_nonces_policy ON identity_assertion_nonces
    FOR ALL TO gst_identity_verifier
    USING (TRUE) WITH CHECK (TRUE);
    """)

    # 11. Role Privileges and Least-Privilege Grants
    op.execute(
        "GRANT USAGE ON SCHEMA public TO gst_migrator, gst_control_plane_user, gst_app_user,"
        " gst_identity_verifier;"
    )
    op.execute(
        "GRANT SELECT ON tenants, users, tenant_memberships, tenant_membership_audit_log"
        " TO gst_app_user;"
    )
    op.execute("GRANT SELECT ON identity_signing_keys TO gst_identity_verifier;")
    op.execute("GRANT SELECT, INSERT ON identity_assertion_nonces TO gst_identity_verifier;")

    op.execute(
        "REVOKE ALL ON FUNCTION fn_verify_identity_assertion(VARCHAR, VARCHAR, JSONB) FROM PUBLIC;"
    )
    op.execute("REVOKE ALL ON FUNCTION fn_assert_actor(VARCHAR, VARCHAR, JSONB) FROM PUBLIC;")
    op.execute("REVOKE ALL ON FUNCTION fn_transaction_identity_assertion() FROM PUBLIC;")

    op.execute(
        "GRANT EXECUTE ON FUNCTION fn_verify_identity_assertion(VARCHAR, VARCHAR, JSONB)"
        " TO gst_app_user, gst_ledger_writer;"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION fn_assert_actor(VARCHAR, VARCHAR, JSONB)"
        " TO gst_app_user, gst_ledger_writer;"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION fn_transaction_identity_assertion()"
        " TO gst_app_user, gst_ledger_writer;"
    )

    op.execute("REVOKE ALL ON PROCEDURE sp_admin_invite_member FROM PUBLIC, gst_app_user;")
    op.execute("REVOKE ALL ON PROCEDURE sp_admin_accept_invitation FROM PUBLIC, gst_app_user;")
    op.execute("REVOKE ALL ON PROCEDURE sp_admin_update_membership_role FROM PUBLIC, gst_app_user;")
    op.execute(
        "REVOKE ALL ON PROCEDURE sp_admin_revoke_or_suspend_membership FROM PUBLIC, gst_app_user;"
    )

    op.execute("GRANT EXECUTE ON PROCEDURE sp_admin_invite_member TO gst_control_plane_user;")
    op.execute("GRANT EXECUTE ON PROCEDURE sp_admin_accept_invitation TO gst_control_plane_user;")
    op.execute(
        "GRANT EXECUTE ON PROCEDURE sp_admin_update_membership_role TO gst_control_plane_user;"
    )
    op.execute(
        "GRANT EXECUTE ON PROCEDURE sp_admin_revoke_or_suspend_membership"
        " TO gst_control_plane_user;"
    )


def downgrade() -> None:
    # 1. Drop Procedures
    op.execute(
        "DROP PROCEDURE IF EXISTS sp_admin_revoke_or_suspend_membership("
        "VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT, VARCHAR, VARCHAR);"
    )
    op.execute(
        "DROP PROCEDURE IF EXISTS sp_admin_update_membership_role("
        "VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT, VARCHAR, VARCHAR);"
    )
    op.execute(
        "DROP PROCEDURE IF EXISTS sp_admin_accept_invitation(VARCHAR, VARCHAR, VARCHAR, VARCHAR);"
    )
    op.execute(
        "DROP PROCEDURE IF EXISTS sp_admin_invite_member("
        "VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT, VARCHAR, VARCHAR);"
    )

    # 2. Drop Functions
    op.execute("DROP FUNCTION IF EXISTS fn_transaction_identity_assertion();")
    op.execute("DROP FUNCTION IF EXISTS fn_assert_actor(VARCHAR, VARCHAR, JSONB);")
    op.execute("DROP FUNCTION IF EXISTS fn_verify_identity_assertion(VARCHAR, VARCHAR, JSONB);")
    op.execute("DROP FUNCTION IF EXISTS trg_prevent_update_immutable() CASCADE;")
    op.execute("DROP FUNCTION IF EXISTS trg_prevent_delete_immutable() CASCADE;")
    op.execute("DROP FUNCTION IF EXISTS trg_prevent_truncate_immutable() CASCADE;")

    # 3. Drop Policies with cross-table dependencies
    op.execute("DROP POLICY IF EXISTS users_shared_tenant_policy ON users;")

    # 4. Drop Tables (in reverse dependency order)
    op.drop_table("tenant_membership_audit_log")
    op.drop_table("identity_assertion_nonces")
    op.drop_table("identity_signing_keys")
    op.drop_table("tenant_memberships")
    op.drop_table("users")
    op.drop_table("tenants")
