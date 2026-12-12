import pytest
from app.core.config import (
    EMAIL_LEASE_SAFETY_MARGIN_SECONDS,
    EMAIL_TASK_HARD_TIME_LIMIT_SECONDS,
    EMAIL_TASK_SOFT_TIME_LIMIT_SECONDS,
    MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS,
    Settings,
)
from app.workers.tasks import send_notification_email_task


def test_email_lease_default_configuration_and_task_limits():
    assert send_notification_email_task.soft_time_limit == EMAIL_TASK_SOFT_TIME_LIMIT_SECONDS == 25
    assert send_notification_email_task.time_limit == EMAIL_TASK_HARD_TIME_LIMIT_SECONDS == 40
    assert EMAIL_LEASE_SAFETY_MARGIN_SECONDS == 20
    assert MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS == 60

    cfg = Settings(JWT_SECRET_KEY="x" * 32)
    assert cfg.EMAIL_PROCESSING_LEASE_SECONDS == 120
    assert cfg.EMAIL_CONNECTION_TIMEOUT == 15


def test_email_lease_rejects_values_below_or_equal_to_hard_time_limit_or_margin():
    # Below hard time limit (40s)
    with pytest.raises(ValueError, match="EMAIL_PROCESSING_LEASE_SECONDS"):
        Settings(EMAIL_PROCESSING_LEASE_SECONDS=30, JWT_SECRET_KEY="x" * 32)

    # Equal to hard time limit (40s)
    with pytest.raises(ValueError, match="EMAIL_PROCESSING_LEASE_SECONDS"):
        Settings(EMAIL_PROCESSING_LEASE_SECONDS=40, JWT_SECRET_KEY="x" * 32)

    # Above hard time limit (40s) but below required 20s safety margin (60s)
    with pytest.raises(ValueError, match="EMAIL_PROCESSING_LEASE_SECONDS"):
        Settings(EMAIL_PROCESSING_LEASE_SECONDS=59, JWT_SECRET_KEY="x" * 32)


def test_email_lease_with_required_safety_margin_passes():
    cfg = Settings(
        EMAIL_PROCESSING_LEASE_SECONDS=MIN_SAFE_EMAIL_PROCESSING_LEASE_SECONDS,
        EMAIL_CONNECTION_TIMEOUT=15,
        JWT_SECRET_KEY="x" * 32,
    )
    assert cfg.EMAIL_PROCESSING_LEASE_SECONDS == 60


def test_smtp_timeout_validation_and_cross_field_timeout_guard():
    with pytest.raises(ValueError, match="EMAIL_CONNECTION_TIMEOUT"):
        Settings(EMAIL_CONNECTION_TIMEOUT=0, JWT_SECRET_KEY="x" * 32)

    with pytest.raises(ValueError, match="EMAIL_CONNECTION_TIMEOUT"):
        Settings(EMAIL_CONNECTION_TIMEOUT=121, JWT_SECRET_KEY="x" * 32)

    # Rejects lease <= connection timeout even when lease >= 60s
    with pytest.raises(ValueError, match="EMAIL_CONNECTION_TIMEOUT"):
        Settings(
            EMAIL_CONNECTION_TIMEOUT=120,
            EMAIL_PROCESSING_LEASE_SECONDS=120,
            JWT_SECRET_KEY="x" * 32,
        )

    cfg = Settings(
        EMAIL_CONNECTION_TIMEOUT=120,
        EMAIL_PROCESSING_LEASE_SECONDS=150,
        JWT_SECRET_KEY="x" * 32,
    )
    assert cfg.EMAIL_CONNECTION_TIMEOUT == 120
    assert cfg.EMAIL_PROCESSING_LEASE_SECONDS == 150
