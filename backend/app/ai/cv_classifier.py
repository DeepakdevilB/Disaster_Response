"""Computer Vision disaster damage classifier and signal fusion (T-051 & T-052).

Uses a PyTorch MobileNetV3-Small backbone when local fine-tuned weights exist at
`ml/models/disaster_mobilenetv3.pt`, with an offline RGB/edge heuristic analyzer fallback
so tests and air-gapped environments never stall on remote weight downloads.
"""

from __future__ import annotations

import io
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torchvision import models, transforms

logger = logging.getLogger(__name__)

CV_CLASSES = [
    "flood_severe",
    "fire_smoke",
    "structural_damage",
    "medical_accident",
    "normal_low_damage",
]

SEVERE_CV_CLASSES = {"flood_severe", "fire_smoke", "structural_damage", "medical_accident"}
DEFAULT_WEIGHTS_PATH = (
    Path(__file__).resolve().parents[3] / "ml" / "models" / "disaster_mobilenetv3.pt"
)

SEVERITY_ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


@dataclass
class CVPredictionResult:
    """Output from disaster image classification."""

    label: str
    damage_score: float  # 0.0 to 1.0
    confidence: float
    model_name: str
    model_version: str
    class_probabilities: dict[str, float]


def build_mobilenetv3_model(num_classes: int = len(CV_CLASSES)) -> nn.Module:
    """Build a MobileNetV3-Small classifier head for disaster imagery."""
    allow_download = os.getenv("DOWNLOAD_CV_WEIGHTS") == "1"
    weights = models.MobileNet_V3_Small_Weights.DEFAULT if allow_download else None
    model = models.mobilenet_v3_small(weights=weights)
    in_features = model.classifier[-1].in_features
    model.classifier[-1] = nn.Linear(in_features, num_classes)
    return model


class DisasterCVClassifier:
    """Disaster image classifier with MobileNetV3 support and offline fallback."""

    def __init__(self, weights_path: Path | None = None) -> None:
        self.weights_path = weights_path or DEFAULT_WEIGHTS_PATH
        self._model: nn.Module | None = None
        self._load_attempted = False
        self._transform = transforms.Compose(
            [
                transforms.Resize((224, 224)),
                transforms.ToTensor(),
                transforms.Normalize(
                    mean=[0.485, 0.456, 0.406],
                    std=[0.229, 0.224, 0.225],
                ),
            ]
        )

    def _ensure_model(self) -> nn.Module | None:
        if self._load_attempted:
            return self._model
        self._load_attempted = True

        if self.weights_path.exists():
            try:
                model = build_mobilenetv3_model(len(CV_CLASSES))
                state = torch.load(self.weights_path, map_location="cpu", weights_only=True)
                model.load_state_dict(state)
                model.eval()
                self._model = model
                logger.info("Loaded fine-tuned MobileNetV3 weights from %s", self.weights_path)
            except Exception as exc:
                logger.warning("Failed to load CV weights (%s); using heuristic fallback", exc)
                self._model = None
        return self._model

    def classify_image(self, image: Image.Image) -> CVPredictionResult:
        """Classify a PIL Image into a disaster visual damage category."""
        rgb = image.convert("RGB")
        model = self._ensure_model()

        if model is not None:
            tensor = self._transform(rgb).unsqueeze(0)
            with torch.no_grad():
                logits = model(tensor)
                probs = torch.softmax(logits, dim=1).squeeze(0).tolist()
            prob_map = {cls: round(float(p), 4) for cls, p in zip(CV_CLASSES, probs, strict=True)}
            best_idx = int(np.argmax(probs))
            best_label = CV_CLASSES[best_idx]
            conf = float(probs[best_idx])
            damage = (
                conf
                if best_label in SEVERE_CV_CLASSES
                else round(max(0.05, 1.0 - prob_map["normal_low_damage"]), 4)
            )
            return CVPredictionResult(
                label=best_label,
                damage_score=round(damage, 4),
                confidence=round(conf, 4),
                model_name="mobilenet_v3_small",
                model_version="v1.0.0",
                class_probabilities=prob_map,
            )

        return self._classify_visual_heuristics(rgb)

    def classify_bytes(self, image_bytes: bytes) -> CVPredictionResult:
        """Decode image bytes and classify."""
        with Image.open(io.BytesIO(image_bytes)) as img:
            return self.classify_image(img)

    def _classify_visual_heuristics(self, rgb_image: Image.Image) -> CVPredictionResult:
        """Deterministic RGB/luminance/gradient analyzer when weights are not cached."""
        small = rgb_image.resize((128, 128))
        arr = np.asarray(small, dtype=np.float32) / 255.0
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

        # Color/texture signatures for disaster scenes
        fire_mask = (r > 0.62) & (r - b > 0.28) & (g < 0.70)
        flood_mask = (b > 0.45) & (b >= r * 1.15) & (g >= r * 0.95)
        smoke_dark_mask = (np.abs(r - g) < 0.08) & (np.abs(g - b) < 0.08) & (r < 0.35)

        # Edge intensity via finite differences (rubble / structural collapse proxy)
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        gx = np.abs(np.diff(gray, axis=1)).mean()
        gy = np.abs(np.diff(gray, axis=0)).mean()
        edge_density = float(gx + gy)

        fire_ratio = float(fire_mask.mean())
        flood_ratio = float(flood_mask.mean())
        dark_ratio = float(smoke_dark_mask.mean())

        raw_scores = {
            "fire_smoke": min(0.96, 0.12 + fire_ratio * 1.6 + dark_ratio * 0.25),
            "flood_severe": min(0.96, 0.12 + flood_ratio * 1.5),
            "structural_damage": min(0.92, 0.10 + edge_density * 2.4 + dark_ratio * 0.3),
            "medical_accident": min(0.85, 0.10 + fire_ratio * 0.4 + edge_density * 0.8),
            "normal_low_damage": 0.25,
        }

        if fire_ratio < 0.08 and flood_ratio < 0.10 and edge_density < 0.08:
            raw_scores["normal_low_damage"] = 0.82

        total = sum(raw_scores.values())
        probs = {k: round(v / total, 4) for k, v in raw_scores.items()}
        best_label = max(probs, key=lambda k: probs[k])
        conf = probs[best_label]

        if best_label == "normal_low_damage":
            damage_score = round(max(0.05, 1.0 - conf), 4)
        else:
            damage_score = round(min(0.98, max(0.50, conf + 0.35)), 4)

        return CVPredictionResult(
            label=best_label,
            damage_score=damage_score,
            confidence=round(conf, 4),
            model_name="cv_visual_fallback_mobilenetv3_ready",
            model_version="v1.0.0",
            class_probabilities=probs,
        )


def fuse_cv_into_triage(
    *,
    current_severity: str,
    current_priority_score: float | None,
    cv_label: str,
    cv_score: float,
) -> dict[str, Any]:
    """Fuse visual damage evidence into incident severity and priority (T-052).

    Safety guarantee: strong disaster imagery escalates severity upward, while weak
    or normal imagery never downgrades an already urgent text report.
    """
    sev = (current_severity or "MEDIUM").upper()
    if sev not in SEVERITY_ORDER:
        sev = "MEDIUM"
    idx = SEVERITY_ORDER.index(sev)
    escalated = False

    can_escalate_crit = cv_score >= 0.88 and idx < SEVERITY_ORDER.index("CRITICAL")
    can_escalate_high = cv_score >= 0.72 and idx < SEVERITY_ORDER.index("HIGH")
    if cv_label in SEVERE_CV_CLASSES and (can_escalate_crit or can_escalate_high):
        idx = min(len(SEVERITY_ORDER) - 1, idx + 1)
        escalated = True

    new_severity = SEVERITY_ORDER[idx]
    base_priority = float(current_priority_score) if current_priority_score is not None else 50.0
    cv_boost = round(cv_score * 8.0, 2) if cv_label in SEVERE_CV_CLASSES else 0.0
    fused_priority = round(min(100.0, base_priority + cv_boost), 2)

    return {
        "previous_severity": sev,
        "fused_severity": new_severity,
        "escalated": escalated,
        "cv_label": cv_label,
        "cv_score": round(cv_score, 4),
        "priority_boost": cv_boost,
        "fused_priority_score": fused_priority,
    }


cv_classifier = DisasterCVClassifier()
