from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from typing import Any

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "cookie",
    "secret",
    "secret_key",
    "jwt_secret_key",
    "jwt_previous_keys_json",
    "hmac_secret",
    "storage_secret_key",
    "database_url",
    "superadmin_database_url",
    "migration_database_url",
    "client_secret",
    "smtp_password",
    "smtp_username",
    "invitation_token",
    "bootstrap_token",
    "email",
    "description",
    "body",
}


def redact_sensitive(data: dict[str, Any]) -> dict[str, Any]:
    """Redact sensitive credentials, tokens, PII, and private content before logging."""
    redacted: dict[str, Any] = {}
    for k, v in data.items():
        if k.lower() in SENSITIVE_KEYS:
            redacted[k] = "[REDACTED]"
        elif isinstance(v, dict):
            redacted[k] = redact_sensitive(v)
        else:
            redacted[k] = v
    return redacted


class JsonLogFormatter(logging.Formatter):
    """Emit structured JSON log lines for centralized log aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.handlers = [handler]
