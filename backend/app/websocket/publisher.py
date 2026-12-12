from datetime import datetime, timezone
import json
from typing import Any, Optional
import uuid
from app.database.redis import get_redis
from app.websocket.manager import ws_manager

WS_REDIS_CHANNEL = "taskflow:ws:events"


async def publish_realtime_event(
    *,
    event_type: str,
    organization_id: uuid.UUID,
    project_id: Optional[uuid.UUID] = None,
    board_id: Optional[uuid.UUID] = None,
    recipient_user_id: Optional[uuid.UUID] = None,
    visibility: str = "EXTERNAL",
    payload: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Broadcast minimal authorized realtime event via Redis Pub/Sub with local fallback."""
    envelope: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "organization_id": str(organization_id),
        "project_id": str(project_id) if project_id else None,
        "board_id": str(board_id) if board_id else None,
        "recipient_user_id": str(recipient_user_id) if recipient_user_id else None,
        "visibility": visibility,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload or {},
    }
    raw = json.dumps(envelope, default=str)

    published_to_active_listener = False
    try:
        redis = await get_redis()
        if hasattr(redis, "publish"):
            subscribers = await redis.publish(WS_REDIS_CHANNEL, raw)
            if subscribers and ws_manager.is_pubsub_active_for_current_loop():
                published_to_active_listener = True
    except Exception:
        published_to_active_listener = False

    if not published_to_active_listener:
        await ws_manager.dispatch_event(envelope)

    return envelope
