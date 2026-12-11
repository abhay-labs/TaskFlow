import json
import logging
import uuid
import pytest
from app.core.config import Settings
from app.core.logging import JsonLogFormatter, redact_sensitive, request_id_ctx
from app.core.permissions import OrgPermission, org_role_has_permission
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.database.session import clear_tenant_context, set_tenant_context
from app.workers.celery_app import ping_worker


def test_argon2_and_jwt_helpers():
    hashed = hash_password("EnterprisePass!2026")
    assert hashed.startswith("$argon2")
    assert verify_password("EnterprisePass!2026", hashed) is True
    assert verify_password("WrongPass", hashed) is False

    token, jti, _ = create_access_token("user-abc", {"is_superadmin": False})
    claims = decode_access_token(token)
    assert claims["sub"] == "user-abc"
    assert claims["jti"] == jti


def test_extensible_project_creation_permissions():
    # ADR-008: Only ORG_ADMIN and ORG_OWNER can create projects initially
    assert org_role_has_permission("ORG_OWNER", OrgPermission.CREATE_PROJECT) is True
    assert org_role_has_permission("ORG_ADMIN", OrgPermission.CREATE_PROJECT) is True
    assert org_role_has_permission("MEMBER", OrgPermission.CREATE_PROJECT) is False
    assert org_role_has_permission("GUEST", OrgPermission.CREATE_PROJECT) is False


def test_structured_json_logger_includes_request_id():
    token = request_id_ctx.set("req-12345")
    try:
        formatter = JsonLogFormatter()
        record = logging.LogRecord(
            name="taskflow.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        parsed = json.loads(formatter.format(record))
        assert parsed["message"] == "hello world"
        assert parsed["request_id"] == "req-12345"
        assert parsed["level"] == "INFO"
    finally:
        request_id_ctx.reset(token)


def test_dev_and_prod_settings_validation():
    dev = Settings(APP_ENV="development", DEBUG=True, COOKIE_SECURE=False)
    prod = Settings(
        APP_ENV="production",
        DEBUG=False,
        COOKIE_SECURE=True,
        JWT_SECRET_KEY="x" * 64,
    )
    assert dev.APP_ENV == "development"
    assert prod.APP_ENV == "production"
    assert prod.AUTOMATION_MAX_DEPTH == 3


def test_celery_foundation_task_registered():
    assert ping_worker.run() == "pong"


def test_sensitive_log_redaction():
    cleaned = redact_sensitive(
        {
            "request_id": "req-1",
            "password": "secret",
            "authorization": "Bearer xyz",
            "nested": {"email": "a@b.com", "status": "ok"},
        }
    )
    assert cleaned["request_id"] == "req-1"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["authorization"] == "[REDACTED]"
    assert cleaned["nested"]["email"] == "[REDACTED]"
    assert cleaned["nested"]["status"] == "ok"


@pytest.mark.asyncio
async def test_tenant_context_fail_closed_validation(db_session):
    with pytest.raises(ValueError):
        await set_tenant_context(db_session, "not-a-valid-uuid")

    org_id = uuid.uuid4()
    resolved = await set_tenant_context(db_session, org_id)
    assert resolved == org_id
    assert db_session.info["current_org_id"] == str(org_id)

    await clear_tenant_context(db_session)
    assert "current_org_id" not in db_session.info
