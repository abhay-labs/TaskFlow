from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import ipaddress
import json
import re
from typing import Literal, Optional
from urllib.parse import unquote, urlparse
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EMAIL_TASK_SOFT_TIME_LIMIT_SECONDS = 25
EMAIL_TASK_HARD_TIME_LIMIT_SECONDS = 40
EMAIL_LEASE_SAFETY_MARGIN_SECONDS = 20
MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS = (
    EMAIL_TASK_HARD_TIME_LIMIT_SECONDS + EMAIL_LEASE_SAFETY_MARGIN_SECONDS
)

JWT_KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
DEV_JWT_SECRET_DEFAULT = "taskflow-dev-secret-key-at-least-32-chars-long"
_PLACEHOLDER_MARKERS = (
    "replace_with",
    "changeme",
    "change-me",
    "your-secret",
    "dev-secret",
    "example-secret",
    "secret-key-at-least",
)
_DEV_DB_PASSWORDS = {
    "",
    "taskflow_dev_password",
    "taskflow_app_dev_password",
    "taskflow_superadmin_dev_password",
    "postgres",
    "password",
    "changeme",
    "secret",
}
_DEV_STORAGE_ACCESS_KEYS = {
    "",
    "taskflow_minio",
    "taskflow_minio_root",
    "minioadmin",
}
_DEV_STORAGE_SECRET_KEYS = {
    "",
    "taskflow_minio_secret",
    "taskflow_minio_root_dev_password",
    "taskflow_minio_app_dev_password",
    "minioadmin",
    "minioadmin123",
}
_DEV_REDIS_PASSWORDS = {"", "redis", "password", "changeme", "secret", "taskflow_redis_dev_password"}


@dataclass(frozen=True)
class PreviousJWTKey:
    kid: str
    secret: str
    expires_at: Optional[datetime] = None


def _contains_placeholder_marker(value: str) -> bool:
    lowered = value.strip().lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _is_weak_or_placeholder_secret(value: str) -> bool:
    stripped = value.strip()
    if len(stripped) < 32:
        return True
    if stripped == DEV_JWT_SECRET_DEFAULT or _contains_placeholder_marker(stripped):
        return True
    if len(set(stripped)) < 8:
        return True
    return False


def _extract_url_password(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.password is None:
        return None
    return unquote(parsed.password)


def _is_dev_or_placeholder_credential(value: Optional[str], dev_defaults: set[str]) -> bool:
    if value is None:
        return True
    cleaned = value.strip()
    if cleaned.lower() in dev_defaults:
        return True
    return _contains_placeholder_marker(cleaned)


def parse_previous_jwt_keys(
    raw_json: str, *, active_kid: str
) -> list[PreviousJWTKey]:
    try:
        parsed = json.loads(raw_json or "[]")
    except json.JSONDecodeError as exc:
        raise ValueError("JWT_PREVIOUS_KEYS_JSON must be valid JSON") from exc
    if not isinstance(parsed, list):
        raise ValueError("JWT_PREVIOUS_KEYS_JSON must be a JSON array")

    keys: list[PreviousJWTKey] = []
    seen_kids: set[str] = set()
    for item in parsed:
        if not isinstance(item, dict):
            raise ValueError("Each entry in JWT_PREVIOUS_KEYS_JSON must be a JSON object")
        kid = str(item.get("kid", "")).strip()
        secret = item.get("secret")
        raw_expires = item.get("expires_at")

        if not JWT_KEY_ID_PATTERN.match(kid):
            raise ValueError("JWT_PREVIOUS_KEYS_JSON entry kid must match ^[A-Za-z0-9._-]{1,64}$")
        if kid == active_kid:
            raise ValueError("JWT_PREVIOUS_KEYS_JSON entry kid must differ from active JWT_KEY_ID")
        if kid in seen_kids:
            raise ValueError("JWT_PREVIOUS_KEYS_JSON contains duplicate kid entries")
        seen_kids.add(kid)

        if not isinstance(secret, str) or len(secret) < 32:
            raise ValueError("Each entry in JWT_PREVIOUS_KEYS_JSON must have a secret of at least 32 characters")

        expires_dt: Optional[datetime] = None
        if raw_expires is not None and str(raw_expires).strip() != "":
            try:
                norm = str(raw_expires).strip()
                if norm.endswith("Z"):
                    norm = norm[:-1] + "+00:00"
                expires_dt = datetime.fromisoformat(norm)
            except ValueError as exc:
                raise ValueError(
                    "JWT_PREVIOUS_KEYS_JSON expires_at must be an ISO-8601 timestamp with timezone"
                ) from exc
            if expires_dt.tzinfo is None:
                raise ValueError("JWT_PREVIOUS_KEYS_JSON expires_at must include UTC/timezone offset")
            expires_dt = expires_dt.astimezone(timezone.utc)

        keys.append(PreviousJWTKey(kid=kid, secret=secret, expires_at=expires_dt))
    return keys


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.development", "../.env", "../.env.development"),
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    APP_NAME: str = "TaskFlow"
    APP_ENV: Literal["development", "test", "production"] = "development"
    TASKFLOW_RUNTIME_ROLE: Literal["api", "worker"] = "api"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    APP_BASE_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    LOG_LEVEL: str = "INFO"

    # Edge Reverse-Proxy & Trusted Proxy Configuration (P0-B)
    EDGE_TLS_MODE: Literal["disabled", "external_ingress", "nginx_tls"] = "disabled"
    PROXY_HEADERS_ENABLED: bool = False
    TRUSTED_PROXY_IPS: str = ""

    # Database (separate runtime NOBYPASSRLS role, dedicated Super Admin role, and migration owner role)
    DATABASE_URL: str = "postgresql+asyncpg://taskflow_app:taskflow_app_dev_password@localhost:5432/taskflow"
    SUPERADMIN_DATABASE_URL: Optional[str] = (
        "postgresql+asyncpg://taskflow_superadmin:taskflow_superadmin_dev_password@localhost:5432/taskflow"
    )
    MIGRATION_DATABASE_URL: Optional[str] = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # S3-Compatible Object Storage (MinIO / AWS S3)
    STORAGE_BACKEND: Literal["s3", "memory"] = "s3"
    STORAGE_ENDPOINT_URL: Optional[str] = "http://localhost:9000"
    STORAGE_PUBLIC_ENDPOINT_URL: Optional[str] = None
    STORAGE_ACCESS_KEY: str = "taskflow_minio"
    STORAGE_SECRET_KEY: str = "taskflow_minio_secret"
    STORAGE_BUCKET: str = "taskflow-attachments"
    STORAGE_REGION: str = "us-east-1"
    STORAGE_SECURE: bool = False
    MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024
    ATTACHMENT_PRESIGN_EXPIRY_SECONDS: int = 120
    UPLOAD_ABANDONED_TTL_SECONDS: int = 3600
    ATTACHMENT_ALLOWED_EXTENSIONS: str = ".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.csv,.md,.json,.zip,.docx,.xlsx"
    ATTACHMENT_ALLOWED_MIME_TYPES: str = (
        "image/png,image/jpeg,image/gif,image/webp,application/pdf,"
        "text/plain,text/csv,text/markdown,application/json,application/zip,"
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document,"
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    RATE_LIMIT_UPLOAD_PER_MIN: int = 20

    # Security & JWT
    JWT_KEY_ID: str = "primary"
    JWT_SECRET_KEY: str = "taskflow-dev-secret-key-at-least-32-chars-long"
    JWT_PREVIOUS_KEYS_JSON: str = "[]"
    JWT_ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "taskflow.api"
    JWT_AUDIENCE: str = "taskflow.clients"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    RATE_LIMIT_LOGIN_PER_MIN: int = 10
    RATE_LIMIT_REGISTER_PER_MIN: int = 5
    RATE_LIMIT_FORGOT_PER_MIN: int = 5

    # Primary Super Admin Bootstrap Configuration
    TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL: Optional[str] = None
    BOOTSTRAP_SUPERADMIN_REQUIRE_VERIFIED_EMAIL: bool = True

    # Outbound Email / Invitation & Notification SMTP Configuration
    EMAIL_BACKEND: Literal["smtp", "memory", "disabled"] = "smtp"
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "abhayjaiswal919@gmail.com"
    SMTP_FROM_NAME: str = "TaskFlow"
    SMTP_REPLY_TO: str = "abhayjaiswal919@gmail.com"
    SMTP_USE_TLS: bool = True
    SMTP_USE_SSL: bool = False
    EMAIL_FROM_NAME: Optional[str] = None
    EMAIL_FROM_ADDRESS: Optional[str] = None
    EMAIL_REPLY_TO: Optional[str] = None
    EMAIL_NOTIFICATIONS_ENABLED: bool = False
    EMAIL_CONNECTION_TIMEOUT: int = 15
    EMAIL_MAX_RETRIES: int = 5
    EMAIL_PROCESSING_LEASE_SECONDS: int = 120

    # Future OIDC Configuration (Keycloak / Microsoft Entra ID / Okta)
    OIDC_ENABLED: bool = False
    OIDC_PROVIDER_NAME: Optional[str] = None
    OIDC_ISSUER_URL: Optional[str] = None
    OIDC_CLIENT_ID: Optional[str] = None
    OIDC_CLIENT_SECRET: Optional[str] = None

    # Automation Guardrails
    AUTOMATION_MAX_DEPTH: int = 3
    AUTOMATION_MAX_RETRIES: int = 3
    AUTOMATION_PROCESSING_LEASE_SECONDS: int = 120
    AUTOMATION_PROJECT_RATE_LIMIT_PER_MIN: int = 100
    AUTOMATION_ISSUE_WINDOW_LIMIT: int = 20

    @model_validator(mode="after")
    def validate_automation_lease(self) -> "Settings":
        # Must strictly exceed Celery hard task_time_limit (45s) + 15s safety margin
        if self.AUTOMATION_PROCESSING_LEASE_SECONDS <= 60:
            raise ValueError(
                "AUTOMATION_PROCESSING_LEASE_SECONDS must be greater than 60 (Celery hard limit + safety margin)"
            )
        if self.AUTOMATION_MAX_DEPTH < 1 or self.AUTOMATION_MAX_DEPTH > 10:
            raise ValueError("AUTOMATION_MAX_DEPTH must be between 1 and 10")
        return self

    @property
    def effective_from_name(self) -> str:
        return (self.EMAIL_FROM_NAME or self.SMTP_FROM_NAME or "TaskFlow").strip()

    @property
    def effective_from_email(self) -> str:
        return (self.EMAIL_FROM_ADDRESS or self.SMTP_FROM_EMAIL).strip()

    @property
    def effective_reply_to(self) -> str:
        return (self.EMAIL_REPLY_TO or self.SMTP_REPLY_TO or self.effective_from_email).strip()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def parsed_previous_jwt_keys(self) -> list[PreviousJWTKey]:
        return parse_previous_jwt_keys(self.JWT_PREVIOUS_KEYS_JSON, active_kid=self.JWT_KEY_ID)

    @property
    def trusted_proxy_ip_list(self) -> list[str]:
        return [item.strip() for item in self.TRUSTED_PROXY_IPS.split(",") if item.strip()]

    @field_validator("TRUSTED_PROXY_IPS")
    @classmethod
    def validate_trusted_proxy_ips(cls, value: str) -> str:
        entries = [item.strip() for item in (value or "").split(",") if item.strip()]
        for entry in entries:
            if entry == "*":
                continue
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(
                    "TRUSTED_PROXY_IPS contains an invalid IP address or CIDR block"
                ) from exc
        return ",".join(entries)

    @property
    def allowed_attachment_extensions(self) -> set[str]:
        return {e.strip().lower() for e in self.ATTACHMENT_ALLOWED_EXTENSIONS.split(",") if e.strip()}

    @property
    def allowed_attachment_mime_types(self) -> set[str]:
        return {m.strip().lower() for m in self.ATTACHMENT_ALLOWED_MIME_TYPES.split(",") if m.strip()}

    @field_validator("JWT_KEY_ID")
    @classmethod
    def validate_jwt_key_id(cls, value: str) -> str:
        clean = value.strip()
        if not JWT_KEY_ID_PATTERN.match(clean):
            raise ValueError("JWT_KEY_ID must match ^[A-Za-z0-9._-]{1,64}$")
        return clean

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        clean = value.strip().upper()
        if clean != "HS256":
            raise ValueError("JWT_ALGORITHM must be HS256")
        return clean

    @field_validator("SMTP_PORT")
    @classmethod
    def validate_smtp_port(cls, value: int) -> int:
        if value < 1 or value > 65535:
            raise ValueError("SMTP_PORT must be between 1 and 65535")
        return value

    @field_validator("EMAIL_CONNECTION_TIMEOUT")
    @classmethod
    def validate_email_timeout(cls, value: int) -> int:
        if value < 1 or value > 120:
            raise ValueError("EMAIL_CONNECTION_TIMEOUT must be between 1 and 120 seconds")
        return value

    @field_validator("EMAIL_MAX_RETRIES")
    @classmethod
    def validate_email_retries(cls, value: int) -> int:
        if value < 1 or value > 20:
            raise ValueError("EMAIL_MAX_RETRIES must be between 1 and 20")
        return value

    @field_validator("EMAIL_PROCESSING_LEASE_SECONDS")
    @classmethod
    def validate_email_lease_seconds(cls, value: int) -> int:
        if value < 10 or value > 3600:
            raise ValueError("EMAIL_PROCESSING_LEASE_SECONDS must be between 10 and 3600 seconds")
        return value

    @model_validator(mode="after")
    def validate_email_lease_safety(self) -> "Settings":
        if self.EMAIL_PROCESSING_LEASE_SECONDS < MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS:
            raise ValueError(
                f"EMAIL_PROCESSING_LEASE_SECONDS ({self.EMAIL_PROCESSING_LEASE_SECONDS}s) must be at least "
                f"{MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS}s (Celery hard time_limit "
                f"{EMAIL_TASK_HARD_TIME_LIMIT_SECONDS}s + {EMAIL_LEASE_SAFETY_MARGIN_SECONDS}s safety margin)"
            )
        if self.EMAIL_PROCESSING_LEASE_SECONDS <= self.EMAIL_CONNECTION_TIMEOUT:
            raise ValueError(
                f"EMAIL_PROCESSING_LEASE_SECONDS ({self.EMAIL_PROCESSING_LEASE_SECONDS}s) must be strictly "
                f"greater than EMAIL_CONNECTION_TIMEOUT ({self.EMAIL_CONNECTION_TIMEOUT}s)"
            )
        return self

    @model_validator(mode="after")
    def validate_jwt_and_production_security(self) -> "Settings":
        previous_keys = parse_previous_jwt_keys(
            self.JWT_PREVIOUS_KEYS_JSON, active_kid=self.JWT_KEY_ID
        )

        if self.COOKIE_SAMESITE == "none" and not self.COOKIE_SECURE:
            raise ValueError("COOKIE_SECURE must be True when COOKIE_SAMESITE is 'none'")

        if self.APP_ENV != "production":
            return self

        if self.DEBUG:
            raise ValueError("DEBUG must be False when APP_ENV=production")

        if self.TASKFLOW_RUNTIME_ROLE == "api":
            proxy_entries = self.trusted_proxy_ip_list
            if "*" in proxy_entries:
                raise ValueError(
                    "TRUSTED_PROXY_IPS must never allow unrestricted '*' wildcard in production"
                )
            if self.PROXY_HEADERS_ENABLED and not proxy_entries:
                raise ValueError(
                    "TRUSTED_PROXY_IPS must list explicit proxy IPs or CIDRs when PROXY_HEADERS_ENABLED=True in production"
                )
            if self.EDGE_TLS_MODE in ("external_ingress", "nginx_tls") and (
                not self.PROXY_HEADERS_ENABLED or not proxy_entries
            ):
                raise ValueError(
                    "Selected EDGE_TLS_MODE requires PROXY_HEADERS_ENABLED=True and explicit TRUSTED_PROXY_IPS in production"
                )

            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE must be True when APP_ENV=production")

            if _is_weak_or_placeholder_secret(self.JWT_SECRET_KEY):
                raise ValueError(
                    "JWT_SECRET_KEY must be a high-entropy non-default secret (>=32 chars) in production"
                )
            for prev in previous_keys:
                if _is_weak_or_placeholder_secret(prev.secret):
                    raise ValueError(
                        "JWT_PREVIOUS_KEYS_JSON secrets must not use development or placeholder values in production"
                    )
                if prev.secret == self.JWT_SECRET_KEY:
                    raise ValueError(
                        "JWT_PREVIOUS_KEYS_JSON must not duplicate the active JWT_SECRET_KEY in production"
                    )
                if prev.expires_at is None:
                    raise ValueError(
                        "JWT_PREVIOUS_KEYS_JSON entries must define an explicit expires_at timestamp in production"
                    )

            issuer = (self.JWT_ISSUER or "").strip()
            if len(issuer) < 3 or _contains_placeholder_marker(issuer):
                raise ValueError("JWT_ISSUER must be set to a valid non-placeholder identifier in production")

            audience = (self.JWT_AUDIENCE or "").strip()
            if len(audience) < 3 or _contains_placeholder_marker(audience):
                raise ValueError("JWT_AUDIENCE must be set to a valid non-placeholder identifier in production")

            origins = self.cors_origin_list
            if not origins or any(o == "*" or _contains_placeholder_marker(o) for o in origins):
                raise ValueError("CORS_ORIGINS must specify explicit non-wildcard origins in production")

        if not self.DATABASE_URL or not self.DATABASE_URL.strip().lower().startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL connection URL in production")
        if _is_dev_or_placeholder_credential(_extract_url_password(self.DATABASE_URL), _DEV_DB_PASSWORDS):
            raise ValueError("DATABASE_URL must not use development or placeholder credentials in production")

        if not self.SUPERADMIN_DATABASE_URL or not self.SUPERADMIN_DATABASE_URL.strip().lower().startswith("postgresql"):
            raise ValueError("SUPERADMIN_DATABASE_URL must be a PostgreSQL connection URL in production")
        if _is_dev_or_placeholder_credential(
            _extract_url_password(self.SUPERADMIN_DATABASE_URL), _DEV_DB_PASSWORDS
        ):
            raise ValueError(
                "SUPERADMIN_DATABASE_URL must not use development or placeholder credentials in production"
            )

        if self.MIGRATION_DATABASE_URL and _is_dev_or_placeholder_credential(
            _extract_url_password(self.MIGRATION_DATABASE_URL), _DEV_DB_PASSWORDS
        ):
            raise ValueError(
                "MIGRATION_DATABASE_URL must not use development or placeholder credentials in production"
            )

        if self.STORAGE_BACKEND == "s3":
            if _is_dev_or_placeholder_credential(self.STORAGE_ACCESS_KEY, _DEV_STORAGE_ACCESS_KEYS):
                raise ValueError(
                    "STORAGE_ACCESS_KEY must not use development or placeholder credentials in production"
                )
            if _is_dev_or_placeholder_credential(self.STORAGE_SECRET_KEY, _DEV_STORAGE_SECRET_KEYS):
                raise ValueError(
                    "STORAGE_SECRET_KEY must not use development or placeholder credentials in production"
                )
            if not (self.STORAGE_BUCKET or "").strip() or _contains_placeholder_marker(self.STORAGE_BUCKET):
                raise ValueError("STORAGE_BUCKET must be configured without placeholders in production")

        for field_name, val in (
            ("REDIS_URL", self.REDIS_URL),
            ("CELERY_BROKER_URL", self.CELERY_BROKER_URL),
            ("CELERY_RESULT_BACKEND", self.CELERY_RESULT_BACKEND),
        ):
            cleaned_url = (val or "").strip()
            if not cleaned_url or _contains_placeholder_marker(cleaned_url):
                raise ValueError(f"{field_name} must be configured without placeholders in production")
            parsed_scheme = urlparse(cleaned_url).scheme.lower()
            if parsed_scheme not in ("redis", "rediss"):
                raise ValueError(f"{field_name} must use a redis:// or rediss:// URL in production")
            if _is_dev_or_placeholder_credential(_extract_url_password(cleaned_url), _DEV_REDIS_PASSWORDS):
                raise ValueError(
                    f"{field_name} must include a non-default Redis authentication password in production"
                )

        if not (self.APP_BASE_URL or "").strip() or _contains_placeholder_marker(self.APP_BASE_URL):
            raise ValueError("APP_BASE_URL must be configured without placeholders in production")

        if self.EMAIL_NOTIFICATIONS_ENABLED and self.EMAIL_BACKEND == "smtp":
            if not (self.SMTP_PASSWORD or "").strip() or _contains_placeholder_marker(self.SMTP_PASSWORD):
                raise ValueError("SMTP_PASSWORD must be configured without placeholders when SMTP notifications are enabled in production")

        return self

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_secret_length(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return value

    @field_validator("TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL")
    @classmethod
    def normalize_bootstrap_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        clean = value.strip().lower()
        return clean or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
