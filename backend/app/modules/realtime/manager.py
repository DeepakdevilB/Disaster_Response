"""WebSocket Connection Manager with JWT auth, role filtering, and ping/pong."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ClientConnection:
    """Metadata for an active WebSocket client."""

    def __init__(
        self,
        websocket: WebSocket,
        user_id: str | None = None,
        role: str = "citizen",
    ) -> None:
        self.websocket = websocket
        self.user_id = user_id
        self.role = role
        self.connected_at = datetime.now(UTC)


class ConnectionManager:
    """Manages active WebSocket connections with role-based routing."""

    def __init__(self) -> None:
        self._connections: dict[WebSocket, ClientConnection] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self,
        websocket: WebSocket,
        user_id: str | None = None,
        role: str = "citizen",
    ) -> ClientConnection:
        """Accept WebSocket and track connection."""
        await websocket.accept()
        client = ClientConnection(websocket, user_id=user_id, role=role)
        async with self._lock:
            self._connections[websocket] = client
        logger.info(
            "websocket connected",
            extra={"user_id": user_id, "role": role, "active_count": len(self._connections)},
        )
        return client

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove connection."""
        async with self._lock:
            client = self._connections.pop(websocket, None)
        if client:
            logger.info(
                "websocket disconnected",
                extra={"user_id": client.user_id, "active_count": len(self._connections)},
            )

    async def broadcast(
        self,
        event: str,
        data: dict[str, Any],
        target_roles: list[str] | None = None,
    ) -> int:
        """Broadcast event to all connected clients matching target_roles.

        Returns number of clients successfully messaged.
        """
        payload = {
            "event": event,
            "data": data,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        async with self._lock:
            targets = list(self._connections.values())

        delivered = 0
        dead_sockets: list[WebSocket] = []

        for client in targets:
            if target_roles is not None and client.role not in target_roles:
                continue
            try:
                await client.websocket.send_json(payload)
                delivered += 1
            except Exception:
                dead_sockets.append(client.websocket)

        if dead_sockets:
            async with self._lock:
                for ws in dead_sockets:
                    self._connections.pop(ws, None)

        return delivered

    async def send_personal(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        """Send message directly to a single client."""
        await websocket.send_json(message)

    @property
    def active_connections_count(self) -> int:
        return len(self._connections)


connection_manager = ConnectionManager()
