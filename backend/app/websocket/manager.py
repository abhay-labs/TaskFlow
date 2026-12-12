import asyncio
from collections import defaultdict
import contextlib
import json
import logging
from typing import Any, Optional
from fastapi import WebSocket
from app.database.redis import get_redis

logger = logging.getLogger("taskflow.ws")
WS_REDIS_CHANNEL = "taskflow:ws:events"


class ConnectionManager:
    """Tenant- and role-aware WebSocket room registry backed by Redis Pub/Sub."""

    def __init__(self) -> None:
        self._rooms: dict[str, dict[WebSocket, str]] = defaultdict(dict)
        self._listener_task: Optional[asyncio.Task] = None
        self._listener_loop: Optional[asyncio.AbstractEventLoop] = None
        self._listener_subscribed: bool = False

    async def connect(self, room: str, websocket: WebSocket, *, role: str = "MEMBER") -> None:
        await websocket.accept()
        self._rooms[room][websocket] = role

    def disconnect(self, room: str, websocket: WebSocket) -> None:
        conns = self._rooms.get(room)
        if conns:
            conns.pop(websocket, None)
            if not conns:
                self._rooms.pop(room, None)

    def is_pubsub_active_for_current_loop(self) -> bool:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        return (
            self._listener_task is not None
            and not self._listener_task.done()
            and self._listener_loop is loop
            and self._listener_subscribed
        )

    async def ensure_pubsub_listener(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if (
            self._listener_task is not None
            and not self._listener_task.done()
            and self._listener_loop is loop
        ):
            return
        if self._listener_task is not None and not self._listener_task.done():
            self._listener_task.cancel()
            with contextlib.suppress(BaseException):
                await self._listener_task
        self._listener_subscribed = False
        self._listener_loop = loop
        self._listener_task = loop.create_task(self._pubsub_loop())

    async def stop_pubsub_listener(self) -> None:
        self._listener_subscribed = False
        if self._listener_task is not None and not self._listener_task.done():
            self._listener_task.cancel()
            with contextlib.suppress(BaseException):
                await self._listener_task
        self._listener_task = None
        self._listener_loop = None

    async def _pubsub_loop(self) -> None:
        try:
            redis = await get_redis()
            if not hasattr(redis, "pubsub"):
                return
            pubsub = redis.pubsub()
            await pubsub.subscribe(WS_REDIS_CHANNEL)
            self._listener_subscribed = True
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if msg and msg.get("type") == "message":
                    raw = msg.get("data")
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8")
                    if isinstance(raw, str):
                        try:
                            event = json.loads(raw)
                            await self.dispatch_event(event)
                        except Exception:
                            logger.warning("Failed to dispatch WS Pub/Sub message", exc_info=True)
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            raise
        except Exception:
            self._listener_subscribed = False
            logger.debug("Redis Pub/Sub listener stopped cleanly", exc_info=True)

    async def broadcast_room(self, room: str, event: dict[str, Any]) -> None:
        conns = dict(self._rooms.get(room, {}))
        if not conns:
            return
        visibility = event.get("visibility", "EXTERNAL")
        payload = json.dumps(event, default=str)
        for ws, role in list(conns.items()):
            # Enforce server-side guest isolation on every realtime delivery
            if visibility == "INTERNAL" and role == "GUEST":
                continue
            try:
                await ws.send_text(payload)
            except Exception:
                self.disconnect(room, ws)

    async def dispatch_event(self, event: dict[str, Any]) -> None:
        org_id = event.get("organization_id")
        if not org_id:
            return
        rooms: list[str] = []
        proj_id = event.get("project_id")
        board_id = event.get("board_id")
        recipient_id = event.get("recipient_user_id")
        if proj_id:
            rooms.append(f"org:{org_id}:project:{proj_id}")
        if board_id:
            rooms.append(f"org:{org_id}:board:{board_id}")
        if recipient_id:
            rooms.append(f"org:{org_id}:user:{recipient_id}")
        for room in rooms:
            await self.broadcast_room(room, event)


ws_manager = ConnectionManager()
