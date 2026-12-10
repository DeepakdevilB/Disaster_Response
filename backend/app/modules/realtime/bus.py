"""Asynchronous in-memory and Redis pub/sub event bus for real-time updates."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


class EventBus:
    """Lightweight asynchronous event bus for broadcasting emergency updates.

    Supports in-process subscribers (async queues) for WebSockets and SSE streams,
    with an interface designed to mirror distributed Redis Pub/Sub channels.
    """

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._lock = asyncio.Lock()

    async def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Register an async subscriber queue."""
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        async with self._lock:
            self._subscribers.add(q)
        return q

    async def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        """Deregister an async subscriber queue."""
        async with self._lock:
            self._subscribers.discard(q)

    async def publish(
        self,
        event: str,
        data: dict[str, Any],
        target_roles: list[str] | None = None,
    ) -> None:
        """Publish an event to all subscribers."""
        message = {
            "event": event,
            "data": data,
            "target_roles": target_roles,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        async with self._lock:
            dead_queues = []
            for q in self._subscribers:
                try:
                    q.put_nowait(message)
                except asyncio.QueueFull:
                    dead_queues.append(q)
            for dead in dead_queues:
                self._subscribers.discard(dead)

    async def stream_events(self) -> AsyncIterator[dict[str, Any]]:
        """Async iterator yielding events for an SSE client."""
        q = await self.subscribe()
        try:
            while True:
                item = await q.get()
                yield item
        finally:
            await self.unsubscribe(q)


event_bus = EventBus()
