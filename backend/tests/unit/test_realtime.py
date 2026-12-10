"""Unit tests for WebSocket and Real-time event gateway (T-049 & T-056)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core.security import create_access_token
from app.modules.realtime.bus import EventBus
from app.modules.realtime.manager import ConnectionManager
from app.modules.users.models import User, UserRole


def _create_user_token(db_session, *, name: str, email: str, role: UserRole) -> str:
    user = User(
        name=name,
        email=email,
        password_hash="password123",
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return create_access_token(subject=str(user.id), role=role.value, email=user.email)


@pytest.mark.anyio
async def test_connection_manager_connect_and_disconnect():
    manager = ConnectionManager()
    mock_ws = AsyncMock()

    client = await manager.connect(mock_ws, user_id="user-123", role="authority")
    assert client.user_id == "user-123"
    assert client.role == "authority"
    assert manager.active_connections_count == 1

    await manager.disconnect(mock_ws)
    assert manager.active_connections_count == 0


@pytest.mark.anyio
async def test_connection_manager_role_filtering():
    manager = ConnectionManager()
    citizen_ws = AsyncMock()
    authority_ws = AsyncMock()

    await manager.connect(citizen_ws, user_id="citizen-1", role="citizen")
    await manager.connect(authority_ws, user_id="authority-1", role="authority")

    # Broadcast to authority only
    delivered = await manager.broadcast(
        event="incident:classified",
        data={"incident_id": "inc-1"},
        target_roles=["authority", "admin"],
    )
    assert delivered == 1
    authority_ws.send_json.assert_called_once()
    citizen_ws.send_json.assert_not_called()

    # Broadcast to all
    delivered_all = await manager.broadcast(
        event="alert:broadcast",
        data={"alert": "Evacuate sector 4"},
        target_roles=None,
    )
    assert delivered_all == 2


@pytest.mark.anyio
async def test_event_bus_pub_sub():
    bus = EventBus()
    queue = await bus.subscribe()

    await bus.publish("test:event", {"msg": "hello world"})
    received = await asyncio.wait_for(queue.get(), timeout=1.0)

    assert received["event"] == "test:event"
    assert received["data"]["msg"] == "hello world"
    assert "timestamp" in received

    await bus.unsubscribe(queue)


def test_websocket_anonymous_connect_and_ping_pong(make_client, db_session):
    client = make_client(db=db_session)
    with client.websocket_connect("/api/v1/ws") as ws:
        ack = ws.receive_json()
        assert ack["type"] == "connection_ack"
        assert ack["status"] == "connected"
        assert ack["role"] == "citizen"

        ws.send_json({"type": "ping"})
        reply = ws.receive_json()
        assert reply["type"] == "pong"
        assert "timestamp" in reply


def test_websocket_authenticated_connect(make_client, db_session):
    client = make_client(db=db_session)
    token = _create_user_token(
        db_session,
        name="Authority Commander",
        email="authority_ws@disasterflow.gov",
        role=UserRole.AUTHORITY,
    )
    with client.websocket_connect(f"/api/v1/ws?token={token}") as ws:
        ack = ws.receive_json()
        assert ack["type"] == "connection_ack"
        assert ack["role"] == "authority"


def test_websocket_invalid_token_closed(make_client, db_session):
    client = make_client(db=db_session)
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect("/api/v1/ws?token=invalid.signature.token"),
    ):
        pass
    assert exc_info.value.code == 1008


def test_broadcast_announcement_as_authority_delivers_over_ws(make_client, db_session):
    client = make_client(db=db_session)
    token = _create_user_token(
        db_session,
        name="Authority Commander",
        email="authority_ws@disasterflow.gov",
        role=UserRole.AUTHORITY,
    )

    with client.websocket_connect("/api/v1/ws") as ws:
        ack = ws.receive_json()
        assert ack["type"] == "connection_ack"

        response = client.post(
            "/api/v1/events/broadcast",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "title": "Severe Flash Flood Warning",
                "message": "Yamuna river water level crossed danger mark; evacuate low-lying banks.",
                "severity": "CRITICAL",
                "target_zone": "Yamuna Khadar",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "broadcasted"
        assert data["recipients_count"] >= 1
        assert data["alert"]["title"] == "Severe Flash Flood Warning"
        assert data["alert"]["severity"] == "CRITICAL"

        ws_msg = ws.receive_json()
        assert ws_msg["event"] == "alert:broadcast"
        assert ws_msg["data"]["title"] == "Severe Flash Flood Warning"


def test_broadcast_announcement_forbidden_for_citizen(make_client, db_session):
    client = make_client(db=db_session)
    token = _create_user_token(
        db_session,
        name="Citizen User",
        email="citizen_ws@disasterflow.org",
        role=UserRole.CITIZEN,
    )

    response = client.post(
        "/api/v1/events/broadcast",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "title": "Unauthorized alert",
            "message": "This should be blocked by RBAC.",
            "severity": "LOW",
        },
    )
    assert response.status_code == 403
