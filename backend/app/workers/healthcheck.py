"""Bounded container healthcheck for Celery worker responsiveness."""

import socket
import sys

from app.workers.celery_app import celery_app


def check_worker_health(timeout_seconds: float = 3.0) -> bool:
    """Ping only the local worker node without broker connection retries."""
    node_name = f"celery@{socket.gethostname()}"
    connect_timeout = min(timeout_seconds, 1.5)
    try:
        with celery_app.connection_for_write() as conn:
            conn.transport_options = {
                **dict(conn.transport_options or {}),
                "socket_connect_timeout": connect_timeout,
                "socket_timeout": timeout_seconds,
                "retry_on_timeout": False,
            }
            conn.ensure_connection(max_retries=0)
            replies = celery_app.control.inspect(
                destination=[node_name],
                timeout=timeout_seconds,
                connection=conn,
            ).ping()
        if not isinstance(replies, dict):
            return False
        node_reply = replies.get(node_name)
        return isinstance(node_reply, dict) and node_reply.get("ok") == "pong"
    except Exception:
        return False


def main() -> int:
    return 0 if check_worker_health() else 1


if __name__ == "__main__":
    sys.exit(main())
