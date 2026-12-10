"""Local SQLite development server for testing the full app without Docker.

Creates `data/local_dev.db`, seeds demo users, Delhi NCR incidents, fleet resources,
and active assignments, then starts FastAPI + WebSockets on http://127.0.0.1:8000.

Usage:
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\run_local_sqlite.py
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import uvicorn
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

# Ensure backend root is on sys.path
BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.db.registry  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.assignments.models import Assignment, AssignmentStatus  # noqa: E402
from app.modules.incidents.models import (  # noqa: E402
    Incident,
    IncidentCategory,
    IncidentSeverity,
    IncidentStatus,
)
from app.modules.resources.models import Resource, ResourceStatus, ResourceType  # noqa: E402
from app.modules.users.models import User, UserRole  # noqa: E402

DB_PATH = REPO_ROOT / "data" / "local_dev.db"


def _seed_if_empty(session_factory) -> None:
    db = session_factory()
    try:
        if db.scalar(select(User.id).limit(1)) is not None:
            return

        users = [
            User(
                name="Authority Commander",
                email="authority@disasterflow.gov",
                password_hash=hash_password("Disaster@123"),
                role=UserRole.AUTHORITY,
                is_active=True,
            ),
            User(
                name="Citizen Reporter",
                email="citizen@disasterflow.org",
                password_hash=hash_password("Disaster@123"),
                role=UserRole.CITIZEN,
                is_active=True,
            ),
            User(
                name="Rescue Team Alpha",
                email="rescue@disasterflow.gov",
                password_hash=hash_password("Disaster@123"),
                role=UserRole.RESCUE,
                is_active=True,
            ),
        ]
        db.add_all(users)

        now = datetime.now(UTC)
        inc_flood = Incident(
            title="Severe Yamuna River Flood - 6 Trapped on Rooftop",
            description="Water levels rising near Usmanpur embankment. Family of 6 stranded.",
            category=IncidentCategory.FLOOD,
            severity=IncidentSeverity.CRITICAL,
            status=IncidentStatus.NEW,
            priority_score=Decimal("94.50"),
            people_affected=6,
            report_count=4,
            location="POINT(77.2541 28.6812)",
            location_text="Usmanpur 2nd Pusta, Old Yamuna Bank, Delhi",
            created_at=now - timedelta(minutes=12),
        )
        inc_fire = Incident(
            title="Industrial Chemical Warehouse Fire & Dense Smoke",
            description="Solvent storage fire in Mayapuri Phase II. Fire tender foam units needed.",
            category=IncidentCategory.FIRE,
            severity=IncidentSeverity.CRITICAL,
            status=IncidentStatus.VERIFIED,
            priority_score=Decimal("91.00"),
            people_affected=25,
            report_count=9,
            location="POINT(77.1126 28.6289)",
            location_text="Mayapuri Phase II Industrial Area, Delhi",
            created_at=now - timedelta(minutes=28),
        )
        inc_trauma = Incident(
            title="Multi-Vehicle Pileup on Ring Road Flyover",
            description="Four vehicles collided near AIIMS flyover; 5 injured requiring ambulance.",
            category=IncidentCategory.MEDICAL,
            severity=IncidentSeverity.HIGH,
            status=IncidentStatus.ASSIGNED,
            priority_score=Decimal("82.00"),
            people_affected=5,
            report_count=3,
            location="POINT(77.2100 28.5672)",
            location_text="AIIMS Flyover, Ring Road, New Delhi",
            created_at=now - timedelta(minutes=45),
        )
        db.add_all([inc_flood, inc_fire, inc_trauma])

        res_boat = Resource(
            name="NDRF Inflatable Motor Boat Alfa-1",
            type=ResourceType.BOAT,
            status=ResourceStatus.AVAILABLE,
            capacity=8,
            location="POINT(77.2500 28.6800)",
        )
        res_amb = Resource(
            name="CATS ALS Trauma Ambulance DL-09",
            type=ResourceType.AMBULANCE,
            status=ResourceStatus.ASSIGNED,
            capacity=2,
            location="POINT(77.2050 28.5700)",
        )
        res_fire = Resource(
            name="Delhi Fire Foam Tender Bravo-4",
            type=ResourceType.OTHER,
            status=ResourceStatus.AVAILABLE,
            capacity=6,
            location="POINT(77.1180 28.6250)",
        )
        res_squad = Resource(
            name="SDRF Heavy Search & Rescue Squad",
            type=ResourceType.RESCUE_TEAM,
            status=ResourceStatus.AVAILABLE,
            capacity=12,
            location="POINT(77.2350 28.6600)",
        )
        db.add_all([res_boat, res_amb, res_fire, res_squad])
        db.flush()

        db.add(
            Assignment(
                incident_id=inc_trauma.id,
                resource_id=res_amb.id,
                status=AssignmentStatus.APPROVED,
                recommended_cost=Decimal("0.580"),
                approved_by=users[0].id,
                assigned_at=now - timedelta(minutes=8),
            )
        )
        db.commit()
    finally:
        db.close()


def main() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{DB_PATH}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    _seed_if_empty(session_factory)

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    print("=" * 70)
    print("  DisasterFlow AI — Local SQLite Dev Server (No Docker Needed)")
    print("=" * 70)
    print(f"  Database : {DB_PATH}")
    print("  API Docs : http://127.0.0.1:8000/docs")
    print("  Metrics  : http://127.0.0.1:8000/metrics")
    print("  WebSocket: ws://127.0.0.1:8000/api/v1/ws")
    print("  Demo Accounts (Password: Disaster@123):")
    print("    - authority@disasterflow.gov  (authority)")
    print("    - citizen@disasterflow.org    (citizen)")
    print("    - rescue@disasterflow.gov     (rescue)")
    print("=" * 70)

    os.environ.setdefault("ENVIRONMENT", "development")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
