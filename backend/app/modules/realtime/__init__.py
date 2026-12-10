"""Real-time events and WebSocket communications package."""

from __future__ import annotations

from typing import Any

from app.modules.realtime.bus import EventBus, event_bus
from app.modules.realtime.manager import ClientConnection, ConnectionManager, connection_manager


async def broadcast_event(
    event: str,
    data: dict[str, Any],
    target_roles: list[str] | None = None,
) -> None:
    """Broadcast an event across all WebSocket clients and event subscribers."""
    await connection_manager.broadcast(event, data, target_roles=target_roles)
    await event_bus.publish(event, data, target_roles=target_roles)


__all__ = [
    "ClientConnection",
    "ConnectionManager",
    "EventBus",
    "broadcast_event",
    "connection_manager",
    "event_bus",
]
