"""Unit tests for Natural-Language Query Filter (T-053) and Global Situation Summary (T-054)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.ai.nl_query import parse_nl_query
from app.core.security import create_access_token
from app.modules.incidents.models import (
    Incident,
    IncidentCategory,
    IncidentSeverity,
    IncidentStatus,
)
from app.modules.users.models import User, UserRole


def _make_token(db_session, *, name: str, email: str, role: UserRole) -> str:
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


def test_nl_parser_extracts_category_severity_location_and_time():
    parsed = parse_nl_query("critical flood near Yamuna in the last 3 hours priority > 80")
    assert parsed.category == IncidentCategory.FLOOD
    assert parsed.severity == IncidentSeverity.CRITICAL
    assert parsed.location_keyword == "yamuna"
    assert parsed.hours_ago == 3
    assert parsed.min_priority == 80.0


def test_nl_parser_handles_hinglish_and_rejects_sql_injection():
    hinglish = parse_nl_query("urgent aag fire near mayapuri")
    assert hinglish.category == IncidentCategory.FIRE
    assert hinglish.severity == IncidentSeverity.CRITICAL
    assert hinglish.location_keyword == "mayapuri"

    sqli = parse_nl_query("show near '; DROP TABLE incidents; --")
    assert sqli.location_keyword is None


def test_nl_query_endpoint_filters_incidents_safely(make_client, db_session):
    client = make_client(db=db_session)
    auth_token = _make_token(
        db_session, name="Authority", email="auth_nl@example.com", role=UserRole.AUTHORITY
    )
    cit_token = _make_token(
        db_session, name="Citizen", email="cit_nl@example.com", role=UserRole.CITIZEN
    )

    now = datetime.now(UTC)
    inc_match = Incident(
        title="Yamuna Embankment Flood",
        description="Severe inundation",
        category=IncidentCategory.FLOOD,
        severity=IncidentSeverity.CRITICAL,
        status=IncidentStatus.NEW,
        priority_score=Decimal("92.00"),
        location_text="Usmanpur Yamuna Bank",
        created_at=now - timedelta(minutes=30),
    )
    inc_other = Incident(
        title="Mayapuri Warehouse Fire",
        description="Chemical fire",
        category=IncidentCategory.FIRE,
        severity=IncidentSeverity.HIGH,
        status=IncidentStatus.VERIFIED,
        priority_score=Decimal("85.00"),
        location_text="Mayapuri Phase II",
        created_at=now - timedelta(hours=10),
    )
    db_session.add_all([inc_match, inc_other])
    db_session.commit()

    # Citizen blocked by RBAC
    assert (
        client.post(
            "/api/v1/predictions/incidents/nl-query",
            headers={"Authorization": f"Bearer {cit_token}"},
            json={"query": "critical flood near yamuna"},
        ).status_code
        == 403
    )

    # Authority queries natural language filter
    resp = client.post(
        "/api/v1/predictions/incidents/nl-query",
        headers={"Authorization": f"Bearer {auth_token}"},
        json={"query": "critical flood near yamuna last 2 hours"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "Yamuna Embankment Flood"
    assert data["parsed_filter"]["category"] == "flood"
    assert data["parsed_filter"]["location_keyword"] == "yamuna"


def test_situation_now_endpoint_grounded_in_db(make_client, db_session):
    client = make_client(db=db_session)
    auth_token = _make_token(
        db_session, name="Authority2", email="auth_sit@example.com", role=UserRole.AUTHORITY
    )

    db_session.add(
        Incident(
            title="AIIMS Ring Road Trauma",
            description="Multi-vehicle collision",
            category=IncidentCategory.MEDICAL,
            severity=IncidentSeverity.CRITICAL,
            status=IncidentStatus.NEW,
            people_affected=4,
            priority_score=Decimal("87.00"),
            location_text="AIIMS Flyover",
        )
    )
    db_session.commit()

    resp = client.get(
        "/api/v1/predictions/situation-now",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["stats"]["total"] == 1
    assert body["stats"]["active"] == 1
    assert body["briefing"]["primary_category"] == "medical"
    assert body["briefing"]["severity"] == "CRITICAL"
