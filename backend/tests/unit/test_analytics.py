"""Unit tests for operational analytics API and aggregations (T-055)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.security import create_access_token
from app.modules.assignments.models import Assignment, AssignmentStatus
from app.modules.incidents.models import (
    Incident,
    IncidentCategory,
    IncidentSeverity,
    IncidentStatus,
)
from app.modules.resources.models import Resource, ResourceStatus, ResourceType
from app.modules.users.models import User, UserRole


def _make_user_token(db_session, *, name: str, email: str, role: UserRole) -> str:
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


def test_analytics_overview_forbidden_for_citizen(make_client, db_session):
    client = make_client(db=db_session)
    token = _make_user_token(
        db_session, name="Citizen", email="cit_ana@example.com", role=UserRole.CITIZEN
    )
    resp = client.get(
        "/api/v1/analytics/overview",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_analytics_overview_computes_latency_utilization_and_hotspots(make_client, db_session):
    client = make_client(db=db_session)
    token = _make_user_token(
        db_session, name="Authority", email="auth_ana@example.com", role=UserRole.AUTHORITY
    )

    now = datetime.now(UTC)

    inc1 = Incident(
        title="Yamuna Flood Zone A",
        description="Water rising rapidly",
        category=IncidentCategory.FLOOD,
        severity=IncidentSeverity.CRITICAL,
        status=IncidentStatus.RESOLVED,
        people_affected=10,
        report_count=4,
        location="POINT(77.2541 28.6812)",
        location_text="Usmanpur Yamuna Bank",
        created_at=now - timedelta(minutes=60),
        updated_at=now - timedelta(minutes=10),
    )
    inc2 = Incident(
        title="Yamuna Flood Zone B",
        description="Nearby stranded family",
        category=IncidentCategory.FLOOD,
        severity=IncidentSeverity.HIGH,
        status=IncidentStatus.NEW,
        people_affected=5,
        report_count=1,
        location="POINT(77.2545 28.6815)",
        location_text="Usmanpur Yamuna Bank",
        created_at=now - timedelta(minutes=30),
        updated_at=now - timedelta(minutes=30),
    )
    db_session.add_all([inc1, inc2])

    res1 = Resource(
        name="NDRF Boat 1",
        type=ResourceType.BOAT,
        status=ResourceStatus.ASSIGNED,
        capacity=8,
    )
    res2 = Resource(
        name="ALS Ambulance 1",
        type=ResourceType.AMBULANCE,
        status=ResourceStatus.AVAILABLE,
        capacity=2,
    )
    res3 = Resource(
        name="Offline Van",
        type=ResourceType.OTHER,
        status=ResourceStatus.OFFLINE,
        capacity=4,
    )
    db_session.add_all([res1, res2, res3])
    db_session.flush()

    # Assignment for inc1: dispatched after 10 mins, completed 25 mins after dispatch
    assign = Assignment(
        incident_id=inc1.id,
        resource_id=res1.id,
        status=AssignmentStatus.COMPLETED,
        assigned_at=now - timedelta(minutes=50),
        completed_at=now - timedelta(minutes=25),
    )
    db_session.add(assign)
    db_session.commit()

    resp = client.get(
        "/api/v1/analytics/overview",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["incidents"]["total"] == 2
    assert data["incidents"]["active"] == 1
    assert data["incidents"]["resolved"] == 1
    assert data["incidents"]["total_citizen_reports"] == 5
    assert data["incidents"]["people_affected"] == 15
    # 3 duplicates merged out of 5 reports = 60.0%
    assert data["incidents"]["dedup_savings_pct"] == 60.0
    assert data["incidents"]["by_category"]["flood"] == 2
    assert data["incidents"]["by_severity"]["CRITICAL"] == 1

    # Dispatch: 10.0 min; Resolution: 25.0 min
    assert data["latency"]["avg_dispatch_minutes"] == 10.0
    assert data["latency"]["avg_resolution_minutes"] == 25.0

    # 1 assigned out of 2 operational (1 assigned + 1 available, offline excluded from utilization denominator)
    assert data["resources"]["total"] == 3
    assert data["resources"]["assigned"] == 1
    assert data["resources"]["available"] == 1
    assert data["resources"]["offline"] == 1
    assert data["resources"]["utilization_pct"] == 50.0

    # Both incidents share rounded coordinate bucket (28.68, 77.25)
    assert len(data["hotspots"]) == 1
    assert data["hotspots"][0]["incident_count"] == 2
    assert data["hotspots"][0]["max_severity"] == "CRITICAL"
