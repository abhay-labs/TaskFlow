from celery import Celery
from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "taskflow_workers",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="celery",
    task_routes={
        "taskflow.email.*": {"queue": "email"},
        "taskflow.files.*": {"queue": "file_cleanup"},
    },
)


@celery_app.task(name="taskflow.foundation.ping")
def ping_worker() -> str:
    """Foundation diagnostic task verifying Celery worker execution."""
    return "pong"
