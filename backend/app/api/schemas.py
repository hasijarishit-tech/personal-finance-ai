from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class SimulateRequest(BaseModel):
    merchant: str = Field(..., min_length=1, max_length=120)
    amount: float = Field(..., gt=0, lt=1e9)
    datetime: Optional[str] = Field(None, description="ISO date-time, e.g. 2026-11-14T02:30. Defaults to now.")
    category: Optional[str] = None
    type: Optional[str] = None
    location: Optional[str] = None
    direction: str = Field("debit", pattern="^(debit|credit)$")


class EventsRequest(BaseModel):
    """Generic transaction events (API / webhook ingestion)."""

    events: List[Dict[str, object]] = Field(..., min_length=1, max_length=5000)


class FeedbackRequest(BaseModel):
    action: str = Field(..., description="this_was_me | not_recognised | review_later")


class AssistantRequest(BaseModel):
    question: str = Field(..., max_length=500)


class ScoringUpdate(BaseModel):
    weights: Optional[Dict[str, float]] = None
    curve_exponent: Optional[float] = Field(None, ge=0.5, le=4.0)
    alert_threshold: Optional[int] = Field(None, ge=31, le=100)
    ml_blend: Optional[float] = Field(None, ge=0.0, le=0.5)
    ml_enabled: Optional[bool] = None
