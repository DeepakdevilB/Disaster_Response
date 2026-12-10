"""OWASP Top-10 security regression tests against FastAPI routes (T-064)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Environment
from app.core.security import create_access_token
from app.modules.users.models import User, UserRole


def _user_token(db_session, *, name: str, email: str, role: UserRole) -> str:
    user = User(
        name=name,
        email=email,
        password_hash="fake-hash",
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return create_access_token(subject=str(user.id), role=role.value, email=user.email)


def test_production_rejects_placeholder_secrets(make_settings):
    """Ensure PRODUCTION fails fast if default 'change-me-*' passwords remain."""
    with pytest.raises(ValidationError):
        make_settings(environment=Environment.PRODUCTION)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/admin/users"),
        ("GET", "/api/v1/incidents/ranked"),
        ("GET", "/api/v1/analytics/overview"),
        ("POST", "/api/v1/allocations/recommend"),
        ("POST", "/api/v1/events/broadcast"),
        ("POST", "/api/v1/predictions/incidents/nl-query"),
    ],
)
def test_protected_endpoints_deny_unauthenticated_and_citizen(
    make_client, db_session, method, path
):
    """OWASP A01 Broken Access Control: deny-by-default on privileged routes."""
    client = make_client(db=db_session)
    citizen_token = _user_token(
        db_session, name="SecCitizen", email="sec_cit@example.com", role=UserRole.CITIZEN
    )

    unauth = client.request(method, path)
    assert unauth.status_code in (401, 403)

    cit_resp = client.request(
        method,
        path,
        headers={"Authorization": f"Bearer {citizen_token}"},
        json={"query": "flood", "title": "test", "message": "alert message"}
        if method == "POST"
        else None,
    )
    assert cit_resp.status_code == 403


def test_nl_query_parameterized_orm_blocks_sql_injection(make_client, db_session):
    """OWASP A03 Injection: SQL payloads do not cause DB errors or bypass ORM."""
    client = make_client(db=db_session)
    auth_token = _user_token(
        db_session, name="SecAuth", email="sec_auth@example.com", role=UserRole.AUTHORITY
    )

    payloads = [
        "flood'; DROP TABLE incidents; --",
        "1 OR 1=1 UNION SELECT password_hash FROM users",
    ]
    for p in payloads:
        resp = client.post(
            "/api/v1/predictions/incidents/nl-query",
            headers={"Authorization": f"Bearer {auth_token}"},
            json={"query": p},
        )
        assert resp.status_code == 200
        assert resp.json()["parsed_filter"]["location_keyword"] is None


def test_security_headers_and_cors_allowlist(make_client, db_session):
    """Verify unknown cross-origin preflights are rejected and X-Request-ID is echoed."""
    client = make_client(db=db_session)

    health = client.get("/health")
    assert health.status_code == 200
    assert "x-request-id" in {k.lower() for k in health.headers}

    bad_cors = client.options(
        "/api/v1/incidents",
        headers={
            "Origin": "https://attacker.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in {k.lower() for k in bad_cors.headers}
