import logging
import time
import uuid
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from app.core.logging import request_id_ctx
from app.core.metrics import metrics_registry

logger = logging.getLogger("taskflow.http")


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
