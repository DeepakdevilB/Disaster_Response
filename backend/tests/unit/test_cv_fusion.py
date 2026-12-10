"""Unit tests for Computer Vision disaster damage classification and fusion (T-051 & T-052)."""

from __future__ import annotations

import io
from decimal import Decimal

import torch
from PIL import Image

from app.ai.cv_classifier import (
    CV_CLASSES,
    build_mobilenetv3_model,
    cv_classifier,
    fuse_cv_into_triage,
)
from app.core.security import create_access_token
from app.modules.incidents.models import (
    Incident,
    IncidentCategory,
    IncidentReport,
    IncidentSeverity,
    IncidentStatus,
)
from app.modules.media.models import Media
from app.modules.users.models import User, UserRole


def _make_png_bytes(rgb: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (128, 128), color=rgb)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _create_user_token(db_session, *, name: str, email: str, role: UserRole) -> tuple[User, str]:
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
    token = create_access_token(subject=str(user.id), role=role.value, email=user.email)
    return user, token


def test_mobilenetv3_backbone_forward_pass():
    """Verify MobileNetV3-Small PyTorch architecture produces 5-class logits."""
    model = build_mobilenetv3_model(num_classes=len(CV_CLASSES))
    model.eval()
    dummy = torch.randn(1, 3, 224, 224)
    with torch.no_grad():
        logits = model(dummy)
    assert tuple(logits.shape) == (1, len(CV_CLASSES))


def test_cv_classifier_detects_flood_fire_and_normal():
    flood_res = cv_classifier.classify_bytes(_make_png_bytes((20, 120, 210)))
    assert flood_res.label == "flood_severe"
    assert flood_res.damage_score >= 0.70

    fire_res = cv_classifier.classify_bytes(_make_png_bytes((235, 80, 20)))
    assert fire_res.label == "fire_smoke"
    assert fire_res.damage_score >= 0.70

    normal_res = cv_classifier.classify_bytes(_make_png_bytes((140, 150, 140)))
    assert normal_res.label == "normal_low_damage"
    assert normal_res.damage_score < 0.60


def test_cv_signal_fusion_escalates_and_never_downgrades():
    # Severe fire visual escalates MEDIUM -> HIGH and boosts priority
    escalated = fuse_cv_into_triage(
        current_severity="MEDIUM",
        current_priority_score=52.0,
        cv_label="fire_smoke",
        cv_score=0.86,
    )
    assert escalated["escalated"] is True
    assert escalated["fused_severity"] == "HIGH"
    assert escalated["fused_priority_score"] > 52.0

    # Normal image must NEVER downgrade a CRITICAL incident
    preserved = fuse_cv_into_triage(
        current_severity="CRITICAL",
        current_priority_score=88.0,
        cv_label="normal_low_damage",
        cv_score=0.15,
    )
    assert preserved["escalated"] is False
    assert preserved["fused_severity"] == "CRITICAL"
    assert preserved["fused_priority_score"] == 88.0


def test_media_analyze_preview_endpoint(make_client, db_session):
    client = make_client(db=db_session)
    _, citizen_token = _create_user_token(
        db_session, name="Citizen", email="cit_cv@example.com", role=UserRole.CITIZEN
    )

    fire_png = _make_png_bytes((240, 75, 15))
    resp = client.post(
        "/api/v1/media/analyze-preview",
        headers={"Authorization": f"Bearer {citizen_token}"},
        files={"file": ("blaze.png", fire_png, "image/png")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["label"] == "fire_smoke"
    assert data["damage_score"] >= 0.70
    assert "fire_smoke" in data["class_probabilities"]


def test_media_analyze_persists_cv_fields_and_fuses_incident(make_client, db_session):
    client = make_client(db=db_session)
    citizen, citizen_token = _create_user_token(
        db_session, name="Citizen2", email="cit2_cv@example.com", role=UserRole.CITIZEN
    )
    _, auth_token = _create_user_token(
        db_session, name="Authority", email="auth_cv@example.com", role=UserRole.AUTHORITY
    )

    inc = Incident(
        title="Smoke seen near industrial block",
        description="Initial text sounded minor",
        category=IncidentCategory.FIRE,
        severity=IncidentSeverity.MEDIUM,
        status=IncidentStatus.NEW,
        priority_score=Decimal("50.00"),
    )
    db_session.add(inc)
    db_session.flush()

    rep = IncidentReport(
        incident_id=inc.id,
        user_id=citizen.id,
        raw_text="Smoke seen near warehouse",
        idempotency_key="cv-test-key-1",
    )
    db_session.add(rep)
    db_session.flush()

    media = Media(
        report_id=rep.id,
        object_key="uploads/test-fire.png",
        mime_type="image/png",
        file_size=1024,
    )
    db_session.add(media)
    db_session.commit()

    fire_png = _make_png_bytes((240, 70, 20))

    # Citizen cannot run incident fusion mutation
    forbidden = client.post(
        f"/api/v1/media/{media.id}/analyze",
        headers={"Authorization": f"Bearer {citizen_token}"},
        files={"file": ("fire.png", fire_png, "image/png")},
    )
    assert forbidden.status_code == 403

    # Authority triggers CV analysis + incident fusion
    resp = client.post(
        f"/api/v1/media/{media.id}/analyze",
        headers={"Authorization": f"Bearer {auth_token}"},
        files={"file": ("fire.png", fire_png, "image/png")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["label"] == "fire_smoke"
    assert body["fusion"]["escalated"] is True
    assert body["fusion"]["fused_severity"] == "HIGH"

    db_session.refresh(media)
    db_session.refresh(inc)
    assert media.cv_label == "fire_smoke"
    assert media.cv_score is not None and media.cv_score >= 0.70
    assert inc.severity == IncidentSeverity.HIGH
    assert float(inc.priority_score) > 50.0
