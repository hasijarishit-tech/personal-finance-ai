"""ORM models. Only transaction facts + our derived assessments are stored.

No credentials, card numbers, PINs or CVVs are modelled anywhere.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..config import DEFAULT_USER
from .database import Base

# Statuses
STATUS_CLEAR = "clear"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_VERIFIED = "verified"  # user: "This was me"
STATUS_REPORTED = "reported"  # user: "I don't recognise this"
STATUS_REVIEW_LATER = "review_later"


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER, index=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="csv")
    dedupe_key: Mapped[str] = mapped_column(String(64), index=True)

    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    has_time: Mapped[bool] = mapped_column(Boolean, default=True)
    merchant: Mapped[str] = mapped_column(String(200), index=True)
    raw_merchant: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[float] = mapped_column(Float)  # positive
    direction: Mapped[str] = mapped_column(String(8))  # debit | credit
    txn_type: Mapped[str] = mapped_column(String(32), default="Other")
    category: Mapped[str] = mapped_column(String(64), default="Other", index=True)
    location: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)

    # Derived by the risk engine
    risk_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    risk_level: Mapped[str] = mapped_column(String(12), default="Low")
    ml_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    analysis: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    status: Mapped[str] = mapped_column(String(16), default=STATUS_CLEAR, index=True)
    feedback: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    feedback_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (Index("ix_txn_user_ts", "user_id", "ts"),)


class FeedbackEvent(Base):
    """Audit trail of user decisions that shape the behavioural profile."""

    __tablename__ = "feedback_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER)
    transaction_id: Mapped[int] = mapped_column(Integer, index=True)
    merchant: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class IngestionBatch(Base):
    __tablename__ = "ingestion_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER)
    source: Mapped[str] = mapped_column(String(32))
    filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    rows_read: Mapped[int] = mapped_column(Integer, default=0)
    accepted: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Dict[str, Any]] = mapped_column(JSON)


# --------------------------------------------------------------------------- V2
class Alert(Base):
    """Persisted alerts: per-transaction (High/Critical) and multi-transaction pattern alerts."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER, index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # transaction | pattern
    pattern_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    transaction_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    level: Mapped[str] = mapped_column(String(12))
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open | resolved | dismissed
    dedupe_key: Mapped[str] = mapped_column(String(80), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    event_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class BehaviouralProfileRecord(Base):
    """Persisted snapshot of a user's learned behavioural baseline (one row per user)."""

    __tablename__ = "behavioural_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    n_transactions: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[Dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER, index=True)
    merchant: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(64))
    cadence: Mapped[str] = mapped_column(String(16))
    amount: Mapped[float] = mapped_column(Float)
    last_amount: Mapped[float] = mapped_column(Float)
    last_date: Mapped[str] = mapped_column(String(10))
    next_expected: Mapped[str] = mapped_column(String(10))
    occurrences: Mapped[int] = mapped_column(Integer, default=0)
    annual_cost: Mapped[float] = mapped_column(Float, default=0.0)
    price_change_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EngineRun(Base):
    """One execution of the risk engine (full re-score or single real-time event) for monitoring."""

    __tablename__ = "engine_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER)
    kind: Mapped[str] = mapped_column(String(16))  # batch | realtime
    n_scored: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    alerts_created: Mapped[int] = mapped_column(Integer, default=0)
    engine_version: Mapped[str] = mapped_column(String(16), default="2.0")
    config: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
