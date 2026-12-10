"""Operational analytics service for response latency, utilization, and hotspots (T-055)."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.assignments.models import Assignment
from app.modules.incidents.models import ACTIVE_INCIDENT_STATUSES, Incident, IncidentStatus
from app.modules.incidents.service import extract_coordinates
from app.modules.resources.models import Resource, ResourceStatus

SEVERITY_RANK = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_analytics_overview(db: Session) -> dict[str, Any]:
    """Compute live operational metrics across incidents, assignments, and fleet resources."""
    incidents = list(db.scalars(select(Incident)).all())
    assignments = list(db.scalars(select(Assignment)).all())
    resources = list(db.scalars(select(Resource)).all())

    total_incidents = len(incidents)
    active_incidents = sum(1 for inc in incidents if inc.status in ACTIVE_INCIDENT_STATUSES)
    resolved_incidents = sum(1 for inc in incidents if inc.status == IncidentStatus.RESOLVED)
    total_reports = sum(inc.report_count or 1 for inc in incidents)
    total_people_affected = sum(inc.people_affected or 0 for inc in incidents)

    dedup_savings_pct = (
        round(((total_reports - total_incidents) / total_reports) * 100.0, 1)
        if total_reports > 0
        else 0.0
    )

    by_category: dict[str, int] = defaultdict(int)
    by_severity: dict[str, int] = defaultdict(int)
    incident_map: dict[Any, Incident] = {}

    for inc in incidents:
        incident_map[inc.id] = inc
        cat = inc.category.value if inc.category else "other"
        sev = inc.severity.value if inc.severity else "MEDIUM"
        by_category[cat] += 1
        by_severity[sev] += 1

    # Response & Resolution Latency (minutes)
    dispatch_minutes: list[float] = []
    resolution_minutes: list[float] = []

    for assign in assignments:
        inc = incident_map.get(assign.incident_id)
        if assign.assigned_at and inc and inc.created_at:
            diff_min = (
                _to_utc(assign.assigned_at) - _to_utc(inc.created_at)
            ).total_seconds() / 60.0
            if diff_min >= 0:
                dispatch_minutes.append(diff_min)

        if assign.completed_at and assign.assigned_at:
            res_min = (
                _to_utc(assign.completed_at) - _to_utc(assign.assigned_at)
            ).total_seconds() / 60.0
            if res_min >= 0:
                resolution_minutes.append(res_min)

    # Fallback resolution latency from resolved incidents if no completed assignments exist yet
    if not resolution_minutes:
        for inc in incidents:
            if inc.status == IncidentStatus.RESOLVED and inc.created_at and inc.updated_at:
                res_min = (_to_utc(inc.updated_at) - _to_utc(inc.created_at)).total_seconds() / 60.0
                if res_min >= 0:
                    resolution_minutes.append(res_min)

    avg_dispatch_min = (
        round(sum(dispatch_minutes) / len(dispatch_minutes), 1) if dispatch_minutes else None
    )
    avg_resolution_min = (
        round(sum(resolution_minutes) / len(resolution_minutes), 1) if resolution_minutes else None
    )

    # Resource Fleet Utilization
    total_resources = len(resources)
    available_resources = sum(1 for r in resources if r.status == ResourceStatus.AVAILABLE)
    assigned_resources = sum(1 for r in resources if r.status == ResourceStatus.ASSIGNED)
    offline_resources = sum(1 for r in resources if r.status == ResourceStatus.OFFLINE)

    operational_fleet = available_resources + assigned_resources
    utilization_pct = (
        round((assigned_resources / operational_fleet) * 100.0, 1) if operational_fleet > 0 else 0.0
    )

    utilization_by_type: dict[str, dict[str, int]] = {}
    for res in resources:
        rtype = res.type.value if res.type else "other"
        if rtype not in utilization_by_type:
            utilization_by_type[rtype] = {"total": 0, "assigned": 0, "available": 0, "offline": 0}
        utilization_by_type[rtype]["total"] += 1
        utilization_by_type[rtype][res.status.value] += 1

    # Spatial Hotspot Aggregation (grouped by rounded ~1.1km grid or location text)
    hotspot_buckets: dict[str, dict[str, Any]] = {}
    for inc in incidents:
        lat, lon = extract_coordinates(inc.location)
        key = (
            f"{round(lat, 2)},{round(lon, 2)}"
            if lat is not None and lon is not None
            else (inc.location_text or "Unmapped").strip().lower()
        )
        if key not in hotspot_buckets:
            hotspot_buckets[key] = {
                "zone": inc.location_text or "Geo Cluster",
                "latitude": lat,
                "longitude": lon,
                "incident_count": 0,
                "people_affected": 0,
                "max_severity": inc.severity.value if inc.severity else "LOW",
            }
        bucket = hotspot_buckets[key]
        bucket["incident_count"] += 1
        bucket["people_affected"] += inc.people_affected or 0
        sev = inc.severity.value if inc.severity else "LOW"
        if SEVERITY_RANK.get(sev, 0) > SEVERITY_RANK.get(bucket["max_severity"], 0):
            bucket["max_severity"] = sev

    hotspots = sorted(
        hotspot_buckets.values(),
        key=lambda h: (h["incident_count"], SEVERITY_RANK.get(h["max_severity"], 0)),
        reverse=True,
    )[:5]

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "incidents": {
            "total": total_incidents,
            "active": active_incidents,
            "resolved": resolved_incidents,
            "total_citizen_reports": total_reports,
            "people_affected": total_people_affected,
            "dedup_savings_pct": dedup_savings_pct,
            "by_category": dict(by_category),
            "by_severity": dict(by_severity),
        },
        "latency": {
            "avg_dispatch_minutes": avg_dispatch_min,
            "avg_resolution_minutes": avg_resolution_min,
            "dispatch_samples": len(dispatch_minutes),
            "resolution_samples": len(resolution_minutes),
        },
        "resources": {
            "total": total_resources,
            "available": available_resources,
            "assigned": assigned_resources,
            "offline": offline_resources,
            "utilization_pct": utilization_pct,
            "by_type": utilization_by_type,
        },
        "hotspots": hotspots,
    }
