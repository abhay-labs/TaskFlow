from contextlib import asynccontextmanager
import logging
from fastapi import Depends, FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.metrics import metrics_registry
from app.core.middleware import RequestContextMiddleware
from app.database.redis import close_redis, get_redis, init_redis
from app.database.session import AsyncSessionLocal, get_db
from app.integrations.storage import get_storage_backend
from app.modules.auth.jwt_keyring import check_postgres_jwt_sync
from app.modules.attachments.router import router as attachments_router
from app.modules.auth.router import router as auth_router
from app.modules.automation.router import router as automation_router
from app.modules.boards.router import router as boards_router
from app.modules.comments.router import router as comments_router
from app.modules.issues.router import router as issues_router
from app.modules.notifications.router import (
    notifications_router,
    router as audit_router,
)
from app.modules.organizations.router import router as orgs_router
from app.modules.projects.router import router as projects_router
from app.modules.reports.router import router as reports_router
from app.modules.sprints.router import router as sprints_router
from app.modules.teams.router import router as teams_router
from app.modules.users.router import router as users_router
from app.modules.workflows.router import router as workflows_router
from app.websocket.manager import ws_manager
from app.websocket.router import router as ws_router

settings = get_settings()
configure_logging(settings.LOG_LEVEL)
logger = logging.getLogger("taskflow.app")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cfg = get_settings()
    if not cfg.DATABASE_URL.strip().lower().startswith("sqlite"):
        try:
            async with AsyncSessionLocal() as session:
                is_sync, status_code = await check_postgres_jwt_sync(session, cfg)
        except Exception as exc:
            if cfg.APP_ENV == "production":
                raise RuntimeError(
                    f"Startup failed: unable to verify PostgreSQL JWT keyring sync ({type(exc).__name__})"
                ) from exc
            logger.warning("PostgreSQL JWT keyring sync check skipped at startup: %s", type(exc).__name__)
        else:
            if not is_sync:
                if cfg.APP_ENV == "production":
                    raise RuntimeError(
                        f"Startup blocked: PostgreSQL JWT keyring out of sync ({status_code}). "
                        "Run 'python -m app.modules.auth.jwt_keyring sync' before starting production."
                    )
                logger.warning(
                    "PostgreSQL JWT keyring out of sync (%s); run 'python -m app.modules.auth.jwt_keyring sync'",
                    status_code,
                )

    try:
        redis = await init_redis()
        await redis.ping()
        await ws_manager.ensure_pubsub_listener()
    except Exception as exc:
        logger.warning("Redis unavailable at startup: %s", exc)
    yield
    await ws_manager.stop_pubsub_listener()
    await close_redis()


def create_app() -> FastAPI:
    cfg = get_settings()
    app = FastAPI(
        title=f"{cfg.APP_NAME} API",
        version="0.1.0-foundation",
        description="Enterprise Project & Engineering Management Platform",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    if cfg.PROXY_HEADERS_ENABLED and cfg.trusted_proxy_ip_list:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=cfg.trusted_proxy_ip_list)
    register_exception_handlers(app)

    @app.get("/health/live", tags=["Health"], summary="Application liveness probe")
    async def health_live() -> dict[str, str]:
        return {"status": "alive", "service": cfg.APP_NAME, "env": cfg.APP_ENV}

    @app.get("/metrics", tags=["Observability"], summary="Prometheus metrics endpoint")
    async def metrics() -> Response:
        return Response(
            content=metrics_registry.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    @app.get("/health/ready", tags=["Health"], summary="Infrastructure readiness probe")
    async def health_ready(db: AsyncSession = Depends(get_db)) -> JSONResponse:
        current_cfg = get_settings()
        checks: dict[str, str] = {}
        overall_ok = True

        # Database connectivity & JWT keyring synchronization check
        try:
            await db.execute(text("SELECT 1"))
            checks["database"] = "ok"
            if db.bind and db.bind.dialect.name == "postgresql":
                is_sync, sync_code = await check_postgres_jwt_sync(db, current_cfg)
                if not is_sync:
                    checks["jwt_sync"] = f"error: {sync_code}"
                    overall_ok = False
                else:
                    checks["jwt_sync"] = "ok"
        except Exception as exc:
            checks["database"] = f"error: {type(exc).__name__}"
            overall_ok = False

        # Redis connectivity check
        try:
            redis = await get_redis()
            await redis.ping()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = f"error: {type(exc).__name__}"
            overall_ok = False

        # Object Storage (MinIO / S3) connectivity check
        try:
            storage_ok = get_storage_backend().check_health()
            checks["storage"] = "ok" if storage_ok else "unreachable"
            if not storage_ok:
                overall_ok = False
        except Exception as exc:
            checks["storage"] = f"error: {type(exc).__name__}"
            overall_ok = False

        return JSONResponse(
            status_code=status.HTTP_200_OK if overall_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "ready" if overall_ok else "degraded",
                "service": current_cfg.APP_NAME,
                "env": current_cfg.APP_ENV,
                "checks": checks,
            },
        )

    @app.get(
        f"{cfg.API_V1_PREFIX}/foundation/status",
        tags=["Foundation"],
        summary="Verify API v1 connectivity and capability flags",
    )
    async def foundation_status() -> dict:
        return {
            "service": cfg.APP_NAME,
            "version": "0.1.0-foundation",
            "env": cfg.APP_ENV,
            "auth_modes": {
                "local_password": True,
                "oidc_ready": True,
                "oidc_enabled": cfg.OIDC_ENABLED,
                "oidc_provider": cfg.OIDC_PROVIDER_NAME,
            },
            "storage_backend": "s3-compatible",
        }

    app.include_router(auth_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(users_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(orgs_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(teams_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(projects_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(workflows_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(boards_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(sprints_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(issues_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(comments_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(attachments_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(notifications_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(reports_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(automation_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(audit_router, prefix=cfg.API_V1_PREFIX)
    app.include_router(ws_router, prefix=cfg.API_V1_PREFIX)

    return app


app = create_app()
