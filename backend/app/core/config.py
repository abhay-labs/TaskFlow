from functools import lru_cache
from typing import Literal, Optional
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EMAIL_TASK_SOFT_TIME_LIMIT_SECONDS = 25
EMAIL_TASK_HARD_TIME_LIMIT_SECONDS = 40
EMAIL_LEASE_SAFETY_MARGIN_SECONDS = 20
MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS = (
    EMAIL_TASK_HARD_TIME_LIMIT_SECONDS + EMAIL_LEASE_SAFETY_MARGIN_SECONDS
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.development", "../.env", "../.env.development"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "TaskFlow"
    APP_ENV: Literal["development", "test", "production"] = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    APP_BASE_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    LOG_LEVEL: str = "INFO"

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
    JWT_SECRET_KEY: str = "taskflow-dev-secret-key-at-least-32-chars-long"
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

    @property
    def allowed_attachment_extensions(self) -> set[str]:
        return {e.strip().lower() for e in self.ATTACHMENT_ALLOWED_EXTENSIONS.split(",") if e.strip()}

    @property
    def allowed_attachment_mime_types(self) -> set[str]:
        return {m.strip().lower() for m in self.ATTACHMENT_ALLOWED_MIME_TYPES.split(",") if m.strip()}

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
