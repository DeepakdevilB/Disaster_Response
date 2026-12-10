"""Media API endpoints for uploading and querying attachments."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.cv_classifier import cv_classifier, fuse_cv_into_triage
from app.api.deps import get_current_user, get_db
from app.core.rbac import require_responder
from app.modules.audit.service import record_audit_log
from app.modules.incidents.models import Incident, IncidentReport, IncidentSeverity
from app.modules.media.models import Media
from app.modules.media.schemas import (
    CVAnalysisResponse,
    MediaResponse,
    UploadUrlRequest,
    UploadUrlResponse,
)
from app.modules.realtime import broadcast_event
from app.modules.users.models import User
from app.services.storage import (
    StorageValidationError,
    generate_object_key,
    generate_presigned_download_url,
    generate_presigned_upload_url,
    validate_media_upload,
)

router = APIRouter(prefix="/media", tags=["media"])


@router.post(
    "/upload-url",
    response_model=UploadUrlResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Get presigned upload URL for direct attachment upload",
)
def create_upload_url(
    payload: UploadUrlRequest,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> UploadUrlResponse:
    try:
        validate_media_upload(payload.mime_type, payload.file_size)
    except StorageValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    object_key = generate_object_key(payload.filename)
    presigned = generate_presigned_upload_url(
        object_key=object_key,
        mime_type=payload.mime_type,
    )

    # Persist media record
    media = Media(
        report_id=payload.report_id,
        object_key=object_key,
        mime_type=payload.mime_type,
        file_size=payload.file_size,
    )
    db.add(media)
    db.commit()

    return UploadUrlResponse(**presigned)


@router.get(
    "/{media_id}",
    response_model=MediaResponse,
    summary="Retrieve media attachment metadata and download URL",
)
def get_media(
    media_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> MediaResponse:
    media = db.scalar(select(Media).where(Media.id == media_id))
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found")

    download_url = generate_presigned_download_url(media.object_key)
    return MediaResponse(
        id=media.id,
        report_id=media.report_id,
        object_key=media.object_key,
        mime_type=media.mime_type,
        file_size=media.file_size,
        download_url=download_url,
        cv_label=media.cv_label,
        cv_score=media.cv_score,
        created_at=media.created_at,
    )


@router.post(
    "/analyze-preview",
    response_model=CVAnalysisResponse,
    summary="Classify a disaster photo directly using the CV model (T-051)",
)
async def analyze_image_preview(
    file: Annotated[UploadFile, File(description="Disaster scene image (JPEG/PNG/WEBP)")],
    current_user: Annotated[User, Depends(get_current_user)],
) -> CVAnalysisResponse:
    """Run local CV damage classification on an uploaded image without requiring MinIO."""
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty image upload")

    try:
        result = cv_classifier.classify_bytes(content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid or unreadable image file: {exc}",
        ) from exc

    return CVAnalysisResponse(
        label=result.label,
        damage_score=result.damage_score,
        confidence=result.confidence,
        model_name=result.model_name,
        model_version=result.model_version,
        class_probabilities=result.class_probabilities,
    )


@router.post(
    "/{media_id}/analyze",
    response_model=CVAnalysisResponse,
    summary="Analyze media image and fuse CV damage score into linked incident (T-052)",
)
async def analyze_media_and_fuse(
    media_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="Image bytes for CV inference")],
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_responder)],
) -> CVAnalysisResponse:
    """Classify uploaded media, save cv_label/cv_score, and escalate linked incident."""
    media = db.scalar(select(Media).where(Media.id == media_id))
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty image upload")

    try:
        result = cv_classifier.classify_bytes(content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid image file: {exc}",
        ) from exc

    media.cv_label = result.label
    media.cv_score = result.damage_score
    fusion_result: dict[str, object] | None = None

    if media.report_id:
        report = db.scalar(select(IncidentReport).where(IncidentReport.id == media.report_id))
        if report and report.incident_id:
            incident = db.scalar(select(Incident).where(Incident.id == report.incident_id))
            if incident:
                fusion_result = fuse_cv_into_triage(
                    current_severity=incident.severity.value if incident.severity else "MEDIUM",
                    current_priority_score=(
                        float(incident.priority_score)
                        if incident.priority_score is not None
                        else 50.0
                    ),
                    cv_label=result.label,
                    cv_score=result.damage_score,
                )
                incident.severity = IncidentSeverity(str(fusion_result["fused_severity"]))
                incident.priority_score = Decimal(str(fusion_result["fused_priority_score"]))

                await broadcast_event(
                    "incident:updated",
                    {
                        "id": str(incident.id),
                        "title": incident.title,
                        "status": incident.status.value if incident.status else None,
                        "severity": incident.severity.value,
                        "priority_score": float(incident.priority_score),
                    },
                )

    db.commit()
    record_audit_log(
        db,
        actor_id=current_user.id,
        action="media.cv_analyzed",
        entity="media",
        entity_id=str(media.id),
        payload={
            "cv_label": result.label,
            "cv_score": result.damage_score,
            "fusion": fusion_result,
        },
    )

    return CVAnalysisResponse(
        media_id=media.id,
        label=result.label,
        damage_score=result.damage_score,
        confidence=result.confidence,
        model_name=result.model_name,
        model_version=result.model_version,
        class_probabilities=result.class_probabilities,
        fusion=fusion_result,
    )
