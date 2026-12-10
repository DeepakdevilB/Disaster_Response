"""Unit tests for Phase 5 production hardening: Rate Limiting (T-060) & Metrics (T-061)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.metrics import metrics_registry
from app.core.rate_limit import RateLimitMiddleware, SlidingWindowLimiter
from app.core.security import create_access_token


def test_prometheus_metrics_endpoint(make_client, db_session):
    metrics_registry.reset()
    client = make_client(db=db_session)

    # Trigger two normal requests
    r1 = client.get("/health")
    assert r1.status_code == 200
    assert r1.headers.get("X-Request-ID")

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "text/plain" in metrics_resp.headers["content-type"]

    body = metrics_resp.text
    assert 'http_requests_total{method="GET",path="/health",status="200"}' in body
    assert "http_request_duration_ms_bucket" in body
    assert "active_websocket_connections" in body


def test_metrics_normalizes_uuid_segments():
    metrics_registry.reset()
    metrics_registry.observe_http_request(
        method="GET",
        path="/api/v1/incidents/123e4567-e89b-12d3-a456-426614174000",
        status_code=200,
        duration_ms=12.5,
    )
    rendered = metrics_registry.render_prometheus()
    assert "/api/v1/incidents/{id}" in rendered
    assert "123e4567-e89b-12d3-a456-426614174000" not in rendered


def test_per_role_rate_limit_enforces_429_and_exempts_health():
    metrics_registry.reset()
    limiter = SlidingWindowLimiter(
        role_limits={"citizen": 2, "authority": 5, "anonymous": 2},
        window_seconds=60,
    )

    test_app = FastAPI()

    @test_app.get("/api/v1/ping")
    def ping():
        return {"ok": True}

    @test_app.get("/health")
    def health():
        return {"status": "ok"}

    test_app.add_middleware(RateLimitMiddleware, limiter=limiter, enabled=True)
    client = TestClient(test_app)

    cit_token = create_access_token(
        subject="cit-rate-1", role="citizen", email="cit_rate@example.com"
    )
    auth_token = create_access_token(
        subject="auth-rate-1", role="authority", email="auth_rate@example.com"
    )

    # Citizen limit = 2: first two pass with headers, third gets 429
    res1 = client.get("/api/v1/ping", headers={"Authorization": f"Bearer {cit_token}"})
    assert res1.status_code == 200
    assert res1.headers["x-ratelimit-limit"] == "2"
    assert res1.headers["x-ratelimit-remaining"] == "1"

    res2 = client.get("/api/v1/ping", headers={"Authorization": f"Bearer {cit_token}"})
    assert res2.status_code == 200
    assert res2.headers["x-ratelimit-remaining"] == "0"

    res3 = client.get("/api/v1/ping", headers={"Authorization": f"Bearer {cit_token}"})
    assert res3.status_code == 429
    assert int(res3.headers["retry-after"]) >= 1
    assert res3.json()["role"] == "citizen"

    # Authority still has independent 5-request quota
    for _ in range(5):
        ok_resp = client.get("/api/v1/ping", headers={"Authorization": f"Bearer {auth_token}"})
        assert ok_resp.status_code == 200

    # Health probes are exempt even when caller is rate-limited
    for _ in range(5):
        assert (
            client.get("/health", headers={"Authorization": f"Bearer {cit_token}"}).status_code
            == 200
        )

    assert 'rate_limit_rejections_total{role="citizen"} 1' in metrics_registry.render_prometheus()
