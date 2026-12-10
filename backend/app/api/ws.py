"""WebSocket and Server-Sent Events real-time endpoints (T-049 & T-056)."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.rbac import require_roles
from app.core.security import TokenError, decode_token
from app.modules.audit.service import record_audit_log
from app.modules.realtime import broadcast_event, connection_manager, event_bus
from app.modules.users.models import User, UserRole

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])


class BroadcastAlertRequest(BaseModel):
    """Schema for broadcasting an emergency alert to all connected users (T-056)."""

    title: str = Field(..., min_length=3, max_length=150)
    message: str = Field(..., min_length=5, max_length=1000)
    severity: str = Field(default="HIGH", description="CRITICAL, HIGH, MEDIUM, LOW")
    target_zone: str | None = Field(default=None, description="Optional geographic zone filter")


@router.websocket("/ws")
async def websocket_gateway(
    websocket: WebSocket,
    token: str | None = Query(
        default=None, description="Optional JWT bearer token for role verification"
    ),
) -> None:
    """Duplex WebSocket connection for real-time live incident, resource, and alert feeds.

    - Authenticated users gain access to role-filtered feeds (authority recommendations).
    - Anonymous users default to citizen tier public emergency alerts.
    """
    user_id: str | None = None
    role: str = "citizen"

    if token:
        try:
            payload = decode_token(token)
            user_id = payload.get("sub")
            role = payload.get("role", "citizen")
        except TokenError:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Invalid or expired authorization token",
            )
            return

    await connection_manager.connect(websocket, user_id=user_id, role=role)

    # Send initial connection acknowledgment
    await connection_manager.send_personal(
        websocket,
        {
            "type": "connection_ack",
            "status": "connected",
            "role": role,
            "user_id": user_id,
            "server_time": datetime.now(UTC).isoformat(),
        },
    )

    try:
        while True:
            raw_data = await websocket.receive_text()
            try:
                msg = json.loads(raw_data)
            except json.JSONDecodeError:
                continue

            # Heartbeat ping / pong
            if msg.get("type") == "ping":
                await connection_manager.send_personal(
                    websocket,
                    {"type": "pong", "timestamp": datetime.now(UTC).isoformat()},
                )
    except WebSocketDisconnect:
        await connection_manager.disconnect(websocket)
    except Exception as exc:
        logger.warning("websocket connection closed unexpectedly: %s", exc)
        await connection_manager.disconnect(websocket)


@router.get(
    "/events/stream",
    summary="Server-Sent Events (SSE) stream for real-time telemetry",
)
async def sse_event_stream(
    request: Request,
    token: str | None = Query(default=None, description="Optional JWT token for authentication"),
) -> StreamingResponse:
    """Read-only SSE stream pushing live system events formatted as text/event-stream."""
    role = "citizen"
    if token:
        try:
            payload = decode_token(token)
            role = payload.get("role", "citizen")
        except TokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            ) from exc

    async def event_generator():
        q = await event_bus.subscribe()
        try:
            # Send initial keepalive
            yield f": keepalive {datetime.now(UTC).isoformat()}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                    # Filter by target_roles if defined
                    if item.get("target_roles") and role not in item["target_roles"]:
                        continue
                    payload_json = json.dumps(item)
                    yield f"event: {item['event']}\ndata: {payload_json}\n\n"
                except TimeoutError:
                    # Keep-alive heartbeat ping every 15s to keep proxy connections open
                    yield f": heartbeat {datetime.now(UTC).isoformat()}\n\n"
        finally:
            await event_bus.unsubscribe(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/events/broadcast",
    summary="Broadcast an emergency announcement to all connected clients (T-056)",
)
async def broadcast_announcement(
    payload: BroadcastAlertRequest,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(UserRole.AUTHORITY, UserRole.ADMIN))],
) -> dict[str, Any]:
    """Broadcast live emergency advisories from authority/admin to citizens and rescue teams."""
    alert_data = {
        "title": payload.title,
        "message": payload.message,
        "severity": payload.severity,
        "target_zone": payload.target_zone,
        "broadcast_by": str(current_user.id),
        "author_email": current_user.email,
        "timestamp": datetime.now(UTC).isoformat(),
    }

    await broadcast_event("alert:broadcast", alert_data)

    record_audit_log(
        db,
        actor_id=current_user.id,
        action="broadcast_alert",
        entity="alert",
        entity_id=None,
        payload=alert_data,
    )

    return {
        "status": "broadcasted",
        "recipients_count": connection_manager.active_connections_count,
        "alert": alert_data,
    }
