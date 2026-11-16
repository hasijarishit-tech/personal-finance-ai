"""Persistence for the behavioural profile snapshot and detected subscriptions."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Optional

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import config
from ..db.models import BehaviouralProfileRecord, Subscription
from ..detection.profile import BehaviouralProfile

PROFILE_VERSION = 2


def _jsonable(d: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(json.dumps(d, default=lambda o: float(o) if hasattr(o, "__float__") else str(o)))


def save_profile(session: Session, profile: BehaviouralProfile, user_id: str = config.DEFAULT_USER) -> None:
    data = _jsonable(profile.summary())
    rec = session.scalars(select(BehaviouralProfileRecord).where(BehaviouralProfileRecord.user_id == user_id)).first()
    if rec is None:
        rec = BehaviouralProfileRecord(user_id=user_id)
        session.add(rec)
    rec.data, rec.version = data, PROFILE_VERSION
    rec.n_transactions = int(data.get("n_transactions", 0))
    rec.updated_at = datetime.utcnow()


def load_profile(session: Session, user_id: str = config.DEFAULT_USER) -> Optional[Dict[str, Any]]:
    rec = session.scalars(select(BehaviouralProfileRecord).where(BehaviouralProfileRecord.user_id == user_id)).first()
    if rec is None:
        return None
    return {**rec.data, "updated_at": rec.updated_at.isoformat(), "profile_version": rec.version}


def sync_subscriptions(session: Session, df: pd.DataFrame, user_id: str = config.DEFAULT_USER) -> int:
    from .dashboard import recurring_payments

    session.execute(delete(Subscription).where(Subscription.user_id == user_id))
    n = 0
    if not df.empty:
        debits = df[df["direction"] == "debit"]
        if not debits.empty:
            for r in recurring_payments(debits, pd.Timestamp(df["ts"].max())):
                session.add(Subscription(
                    user_id=user_id, merchant=r["merchant"], category=r["category"], cadence=r["cadence"], amount=r["amount"],
                    last_amount=r["last_amount"], last_date=r["last_date"], next_expected=r["next_expected"],
                    occurrences=r["occurrences"], annual_cost=r["annual_cost"], price_change_pct=r["price_change_pct"],
                    active=r["active"],
                ))
                n += 1
    return n
