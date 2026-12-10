"""Natural-language query parser returning strictly validated filter schemas (T-053).

Never generates or executes raw SQL. Translates plain-English / Hinglish responder queries
into a Pydantic-validated NaturalLanguageFilter applied via parameterized SQLAlchemy ORM clauses.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.ai.category_classifier import KEYWORD_HEURISTICS
from app.modules.incidents.models import IncidentCategory, IncidentSeverity, IncidentStatus

logger = logging.getLogger(__name__)

OLLAMA_DEFAULT_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3:latest"

KNOWN_LOCATIONS = [
    "yamuna",
    "usmanpur",
    "mayapuri",
    "aiims",
    "dhaula kuan",
    "chandni chowk",
    "rohini",
    "civil lines",
    "connaught place",
    "anand vihar",
    "kashmere gate",
    "noida",
    "gurugram",
    "saket",
    "okhla",
    "ring road",
]


class NaturalLanguageFilter(BaseModel):
    """Strictly validated filter specification; never raw SQL."""

    category: IncidentCategory | None = None
    severity: IncidentSeverity | None = None
    status: IncidentStatus | None = None
    location_keyword: str | None = Field(default=None, max_length=60)
    hours_ago: int | None = Field(default=None, ge=1, le=720)
    min_priority: float | None = Field(default=None, ge=0.0, le=100.0)
    parser_mode: Literal["ollama_llm", "deterministic_rules"] = "deterministic_rules"


def parse_nl_query_rules(query_text: str) -> NaturalLanguageFilter:
    """Deterministic bilingual rule parser mapping plain text into structured filter fields."""
    text = query_text.lower().strip()

    # 1. Category detection
    matched_cat: IncidentCategory | None = None
    for cat_str, keywords in KEYWORD_HEURISTICS.items():
        if cat_str in text or any(kw in text for kw in keywords):
            matched_cat = IncidentCategory(cat_str)
            break

    # 2. Severity detection
    matched_sev: IncidentSeverity | None = None
    if any(w in text for w in ("critical", "urgent", "severe", "life threat", "bishaan")):
        matched_sev = IncidentSeverity.CRITICAL
    elif any(w in text for w in ("high", "major", "serious")):
        matched_sev = IncidentSeverity.HIGH
    elif any(w in text for w in ("medium", "moderate")):
        matched_sev = IncidentSeverity.MEDIUM
    elif any(w in text for w in ("low", "minor")):
        matched_sev = IncidentSeverity.LOW

    # 3. Status detection
    matched_status: IncidentStatus | None = None
    if any(w in text for w in ("unassigned", "new", "pending", "open")):
        matched_status = IncidentStatus.NEW
    elif "verified" in text:
        matched_status = IncidentStatus.VERIFIED
    elif "assigned" in text:
        matched_status = IncidentStatus.ASSIGNED
    elif "in progress" in text or "ongoing" in text:
        matched_status = IncidentStatus.IN_PROGRESS
    elif "resolved" in text or "closed" in text:
        matched_status = IncidentStatus.RESOLVED

    # 4. Time window detection ("last 2 hours", "past 24h", "today")
    hours_ago: int | None = None
    hr_match = re.search(r"(?:last|past|within)\s+(\d{1,3})\s*(?:hour|hours|hr|hrs|h)\b", text)
    if hr_match:
        hours_ago = max(1, min(720, int(hr_match.group(1))))
    elif "today" in text:
        hours_ago = 24

    # 5. Priority threshold ("priority > 80", "score above 70")
    min_priority: float | None = None
    prio_match = re.search(r"(?:priority|score)\s*(?:>|above|over|>=|at least)\s*(\d{1,3})", text)
    if prio_match:
        min_priority = min(100.0, float(prio_match.group(1)))

    # 6. Location / landmark keyword ("near <place>", "in <place>", or known Delhi NCR zones)
    location_keyword: str | None = None
    for loc in KNOWN_LOCATIONS:
        if loc in text:
            location_keyword = loc
            break

    if not location_keyword:
        loc_match = re.search(
            r"\b(?:near|in|at|around)\s+([a-z][a-z0-9\s]{2,25}?)(?=\s+(?:last|past|within|with|score|priority|$))",
            text,
        )
        if loc_match:
            candidate = loc_match.group(1).strip()
            # Reject SQL-like punctuation or reserved clutter
            if re.fullmatch(r"[a-z0-9\s]+", candidate):
                location_keyword = candidate

    return NaturalLanguageFilter(
        category=matched_cat,
        severity=matched_sev,
        status=matched_status,
        location_keyword=location_keyword,
        hours_ago=hours_ago,
        min_priority=min_priority,
        parser_mode="deterministic_rules",
    )


def parse_nl_query(query_text: str, use_ollama: bool | None = None) -> NaturalLanguageFilter:
    """Parse responder query into a validated NaturalLanguageFilter.

    Uses local Ollama JSON mode when enabled (`ENABLE_OLLAMA_NL=1` or `use_ollama=True`),
    falling back safely to deterministic keyword rules.
    """
    should_use_ollama = (
        use_ollama if use_ollama is not None else (os.getenv("ENABLE_OLLAMA_NL") == "1")
    )
    if should_use_ollama:
        prompt = (
            "Convert this emergency search query into JSON matching ONLY these optional keys: "
            "category (medical|rescue|infrastructure|fire|flood|other), "
            "severity (LOW|MEDIUM|HIGH|CRITICAL), "
            "status (new|verified|assigned|in_progress|resolved|rejected), "
            "location_keyword (plain alphanumeric place string or null), "
            "hours_ago (int 1-720 or null), min_priority (float 0-100 or null).\n"
            f"Query: {query_text}\nRespond ONLY with JSON."
        )
        try:
            with httpx.Client(timeout=2.5) as client:
                payload = {
                    "model": OLLAMA_MODEL,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                }
                resp = client.post(OLLAMA_DEFAULT_URL, json=payload)
                if resp.status_code == 200:
                    raw = json.loads(resp.json().get("response", "{}"))
                    raw["parser_mode"] = "ollama_llm"
                    return NaturalLanguageFilter.model_validate(raw)
        except Exception as exc:
            logger.info("Ollama NL parser unavailable (%s), using deterministic rule parser", exc)

    return parse_nl_query_rules(query_text)
