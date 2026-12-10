"""API endpoints for AI predictions, human overrides, and cluster summarization (T-034, T-035)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ai.nl_query import NaturalLanguageFilter, parse_nl_query
from app.ai.summarizer import SituationSummary, summarize_cluster
from app.api.deps import get_db
from app.core.rbac import require_responder, require_roles
from app.modules.ai.models import AIPrediction
from app.modules.ai.schemas import (
    AIPredictionResponse,
    PredictionOverrideRequest,
    SituationSummaryResponse,
)
from app.modules.analytics.service import compute_analytics_overview
from app.modules.audit.service import record_audit_log
from app.modules.incidents.models import (
    ACTIVE_INCIDENT_STATUSES,
    Incident,
    IncidentCategory,
    IncidentReport,
    IncidentSeverity,
)
from app.modules.incidents.schemas import IncidentSummaryResponse
from app.modules.incidents.service import extract_coordinates
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/predictions", tags=["ai-predictions"])


@router.get(
    "/reports/{report_id}",
    response_model=AIPredictionResponse,
    summary="Get AI triage prediction for an incident report",
)
def get_prediction_for_report(
    report_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[
        User, Depends(require_roles(UserRole.AUTHORITY, UserRole.ADMIN, UserRole.RESCUE))
    ],
) -> AIPredictionResponse:
    pred = db.scalar(select(AIPrediction).where(AIPrediction.report_id == report_id))
    if not pred:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="AI prediction not found for this report"
        )
    return AIPredictionResponse.model_validate(pred)


@router.post(
    "/{prediction_id}/override",
    response_model=AIPredictionResponse,
    summary="Authority human-in-the-loop override of AI classification or severity",
)
def override_prediction(
    prediction_id: uuid.UUID,
    payload: PredictionOverrideRequest,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(UserRole.AUTHORITY, UserRole.ADMIN))],
) -> AIPredictionResponse:
    pred = db.scalar(select(AIPrediction).where(AIPrediction.id == prediction_id))
    if not pred:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI prediction not found")

    if payload.override_category is None and payload.override_severity is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Must specify at least one of override_category or override_severity",
        )

    now = datetime.now(UTC)
    changes = {}

    if payload.override_category is not None:
        try:
            valid_cat = IncidentCategory(payload.override_category.lower())
            pred.override_category = valid_cat.value
            changes["category"] = valid_cat.value
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid category: {payload.override_category}",
            ) from exc

    if payload.override_severity is not None:
        try:
            valid_sev = IncidentSeverity(payload.override_severity.upper())
            pred.override_severity = valid_sev.value
            changes["severity"] = valid_sev.value
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid severity: {payload.override_severity}",
            ) from exc

    pred.override_by_id = current_user.id
    pred.override_reason = payload.reason
    pred.override_at = now

    # Also sync updated values onto parent report and canonical incident if present
    report = db.scalar(select(IncidentReport).where(IncidentReport.id == pred.report_id))
    if report:
        if pred.override_category:
            report.predicted_category = IncidentCategory(pred.override_category)
        if pred.override_severity:
            report.predicted_severity = IncidentSeverity(pred.override_severity)

        if report.incident_id:
            incident = db.scalar(select(Incident).where(Incident.id == report.incident_id))
            if incident:
                if pred.override_category:
                    incident.category = IncidentCategory(pred.override_category)
                if pred.override_severity:
                    incident.severity = IncidentSeverity(pred.override_severity)

    db.commit()
    db.refresh(pred)

    record_audit_log(
        db=db,
        actor_id=current_user.id,
        action="prediction.override",
        entity="ai_prediction",
        entity_id=pred.id,
        payload={
            "report_id": str(pred.report_id),
            "reason": payload.reason,
            "changes": changes,
        },
    )

    return AIPredictionResponse.model_validate(pred)


@router.post(
    "/incidents/{incident_id}/summarize",
    response_model=SituationSummaryResponse,
    summary="Generate on-demand situation summary for an incident cluster",
)
def summarize_incident_cluster(
    incident_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[
        User, Depends(require_roles(UserRole.AUTHORITY, UserRole.ADMIN, UserRole.RESCUE))
    ],
) -> SituationSummaryResponse:
    incident = db.scalar(select(Incident).where(Incident.id == incident_id))
    if not incident:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")

    reports = db.scalars(
        select(IncidentReport).where(IncidentReport.incident_id == incident_id)
    ).all()

    report_dicts = [
        {
            "category": r.predicted_category.value
            if r.predicted_category
            else incident.category.value,
            "severity": r.predicted_severity.value
            if r.predicted_severity
            else incident.severity.value,
            "raw_text": r.raw_text,
            "location_text": r.location_text or incident.location_text,
            "people_count": 0,
        }
        for r in reports
    ]

    # If no attached reports, summarize incident itself
    if not report_dicts:
        report_dicts = [
            {
                "category": incident.category.value,
                "severity": incident.severity.value,
                "raw_text": incident.description or incident.title,
                "location_text": incident.location_text,
                "people_count": incident.people_affected or 0,
            }
        ]

    summary: SituationSummary = summarize_cluster(report_dicts)
    return SituationSummaryResponse(**summary.model_dump())


class NLQueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=300)


class NLQueryResponse(BaseModel):
    query: str
    parsed_filter: NaturalLanguageFilter
    total: int
    items: list[IncidentSummaryResponse]


@router.post(
    "/incidents/nl-query",
    response_model=NLQueryResponse,
    summary="Natural-language incident filter via validated schema (T-053)",
)
def natural_language_query(
    payload: NLQueryRequest,
    db: Annotated[Session, Depends(get_db)],
    current_user: User = Depends(require_responder),
) -> NLQueryResponse:
    """Parse natural-language search query into validated ORM filters (no raw SQL)."""
    parsed = parse_nl_query(payload.query)
    stmt = select(Incident)

    if parsed.category is not None:
        stmt = stmt.where(Incident.category == parsed.category)
    if parsed.severity is not None:
        stmt = stmt.where(Incident.severity == parsed.severity)
    if parsed.status is not None:
        stmt = stmt.where(Incident.status == parsed.status)
    if parsed.min_priority is not None:
        stmt = stmt.where(Incident.priority_score >= parsed.min_priority)
    if parsed.hours_ago is not None:
        cutoff = datetime.now(UTC) - timedelta(hours=parsed.hours_ago)
        stmt = stmt.where(Incident.created_at >= cutoff)
    if parsed.location_keyword:
        pattern = f"%{parsed.location_keyword}%"
        stmt = stmt.where(
            or_(
                Incident.location_text.ilike(pattern),
                Incident.title.ilike(pattern),
                Incident.description.ilike(pattern),
            )
        )

    stmt = stmt.order_by(Incident.priority_score.desc(), Incident.created_at.desc()).limit(50)
    matched = list(db.scalars(stmt).all())

    items: list[IncidentSummaryResponse] = []
    for inc in matched:
        lat, lon = extract_coordinates(inc.location)
        items.append(
            IncidentSummaryResponse(
                id=inc.id,
                title=inc.title,
                description=inc.description,
                category=inc.category,
                severity=inc.severity,
                status=inc.status,
                priority_score=inc.priority_score,
                people_affected=inc.people_affected,
                location_text=inc.location_text,
                location_lat=lat,
                location_lon=lon,
                report_count=inc.report_count,
                created_at=inc.created_at,
                updated_at=inc.updated_at,
            )
        )

    return NLQueryResponse(
        query=payload.query,
        parsed_filter=parsed,
        total=len(items),
        items=items,
    )


@router.get(
    "/situation-now",
    summary="On-demand global 'what is happening now' summary grounded in DB stats (T-054)",
)
def get_global_situation_now(
    db: Annotated[Session, Depends(get_db)],
    current_user: User = Depends(require_responder),
) -> dict[str, Any]:
    """Generate a live operational briefing grounded directly in current database metrics."""
    overview = compute_analytics_overview(db)
    active = list(
        db.scalars(
            select(Incident)
            .where(Incident.status.in_(ACTIVE_INCIDENT_STATUSES))
            .order_by(Incident.priority_score.desc(), Incident.created_at.desc())
            .limit(10)
        ).all()
    )

    if active:
        cluster_inputs = [
            {
                "category": inc.category.value if inc.category else "other",
                "severity": inc.severity.value if inc.severity else "MEDIUM",
                "raw_text": f"{inc.title} ({inc.location_text or 'area'})",
                "location_text": inc.location_text,
                "people_count": inc.people_affected or 0,
            }
            for inc in active
        ]
        summary = summarize_cluster(cluster_inputs).model_dump()
    else:
        summary = SituationSummary(
            summary="No active emergencies in the queue. All monitored zones are currently stable.",
            key_risks=[],
            recommended_actions=["Maintain routine fleet readiness and telemetry monitoring."],
            total_reports=0,
            estimated_people_affected=0,
            primary_category="other",
            severity="LOW",
            is_fallback=True,
        ).model_dump()

    return {
        "generated_at": overview["generated_at"],
        "stats": overview["incidents"],
        "resources": overview["resources"],
        "hotspots": overview["hotspots"],
        "briefing": summary,
    }
