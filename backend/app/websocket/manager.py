from collections import defaultdict
import json
from typing import Any
from fastapi import WebSocket


class ConnectionManager:
    """Foundation WebSocket room registry for organization, project, and user channels."""

    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, room: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._rooms[room].add(websocket)

    def disconnect(self, room: str, websocket: WebSocket) -> None:
        conns = self._rooms.get(room)
        if conns:
            conns.discard(websocket)
            if not conns:
                self._rooms.pop(room, None)

    async def broadcast_room(self, room: str, event: dict[str, Any]) -> None:
        payload = json.dumps(event, default=str)
        for ws in list(self._rooms.get(room, ())):
            try:
                await ws.send_text(payload)
            except Exception:
                self.disconnect(room, ws)


ws_manager = ConnectionManager()
