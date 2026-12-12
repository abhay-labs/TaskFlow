import logging
import time
from typing import Optional
import uuid
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from app.core.exceptions import AppError
from app.core.logging import request_id_ctx
from app.core.metrics import metrics_registry
from app.database.redis import get_redis

logger = logging.getLogger("taskflow.http")


class RateLimitExceededError(AppError):
    def __init__(self, message: str = "Rate limit exceeded. Please retry shortly."):
        super().__init__(message=message, code="rate_limit_exceeded", status_code=429)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach correlation request_id, structured access logging, metrics, and security headers."""

    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            elapsed_sec = time.perf_counter() - start
            elapsed_ms = round(elapsed_sec * 1000, 2)
            response.headers["X-Request-ID"] = req_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            metrics_registry.observe_request(
                request.method, request.url.path, response.status_code, elapsed_sec
            )
            logger.info(
                "%s %s -> %s (%.2fms)",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
            return response
        finally:
            request_id_ctx.reset(token)


def get_client_ip(request: Optional[Request]) -> Optional[str]:
    """Return resolved client IP (honoring Uvicorn ProxyHeadersMiddleware only for trusted proxies)."""
    if request is None or request.client is None:
        return None
    return request.client.host


async def enforce_rate_limit(key: str, limit: int, window_seconds: int = 60) -> None:
    """Fixed-window Redis rate limiter for authentication & sensitive endpoints."""
    redis = await get_redis()
    redis_key = f"taskflow:rl:{key}"
    count = await redis.incr(redis_key)
    if count == 1:
        await redis.expire(redis_key, window_seconds)
    if count > limit:
        raise RateLimitExceededError(
            f"Too many attempts. Please wait {window_seconds} seconds before retrying."
        )
