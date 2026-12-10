"""Analytics API routes (T-055)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.rbac import require_responder
from app.modules.analytics.service import compute_analytics_overview
from app.modules.users.models import User

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get(
    "/overview",
    summary="Operational KPIs: response/resolution times, hotspots, and resource utilization",
)
def get_analytics_overview(
    current_user: User = Depends(require_responder),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return aggregated analytics metrics for authority, rescue, and admin personnel."""
    return compute_analytics_overview(db)
