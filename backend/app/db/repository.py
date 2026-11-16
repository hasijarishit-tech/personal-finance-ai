"""Data-access helpers. All SQL lives here so the engines stay pure."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import config
from .models import Alert, BehaviouralProfileRecord, FeedbackEvent, IngestionBatch, Setting, Subscription, Transaction

DF_COLUMNS = [
    "id", "ts", "has_time", "merchant", "description", "amount", "direction", "txn_type",
    "category", "location", "risk_score", "risk_level", "ml_score", "status", "feedback",
]


def all_transactions(session: Session, user_id: str = config.DEFAULT_USER) -> List[Transaction]:
    stmt = select(Transaction).where(Transaction.user_id == user_id).order_by(Transaction.ts, Transaction.id)
    return list(session.scalars(stmt))


def rows_to_df(rows: List[Transaction]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=DF_COLUMNS)
    df = pd.DataFrame(
        [
            {
                "id": r.id, "ts": r.ts, "has_time": r.has_time, "merchant": r.merchant,
                "description": r.description, "amount": r.amount, "direction": r.direction,
                "txn_type": r.txn_type, "category": r.category, "location": r.location,
                "risk_score": r.risk_score, "risk_level": r.risk_level, "ml_score": r.ml_score,
                "status": r.status, "feedback": r.feedback,
            }
            for r in rows
        ]
    )
    df["ts"] = pd.to_datetime(df["ts"])
    return df


def transactions_df(session: Session, user_id: str = config.DEFAULT_USER) -> pd.DataFrame:
    return rows_to_df(all_transactions(session, user_id))


def existing_dedupe_keys(session: Session, user_id: str = config.DEFAULT_USER) -> set:
    return set(session.scalars(select(Transaction.dedupe_key).where(Transaction.user_id == user_id)))


def clear_transactions(session: Session, user_id: str = config.DEFAULT_USER) -> None:
    session.execute(delete(Transaction).where(Transaction.user_id == user_id))
    for model in (FeedbackEvent, Alert, BehaviouralProfileRecord, Subscription):
        session.execute(delete(model).where(model.user_id == user_id))
    session.commit()


def count_transactions(session: Session, user_id: str = config.DEFAULT_USER) -> int:
    return len(all_transactions(session, user_id))


def record_batch(session: Session, **kw: Any) -> IngestionBatch:
    batch = IngestionBatch(**kw)
    session.add(batch)
    session.commit()
    return batch


# ------------------------------------------------------------------ settings
def get_setting(session: Session, key: str) -> Optional[Dict[str, Any]]:
    row = session.get(Setting, key)
    return row.value if row else None


def set_setting(session: Session, key: str, value: Dict[str, Any]) -> None:
    row = session.get(Setting, key)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))
    session.commit()


def load_scoring_config(session: Session) -> Dict[str, Any]:
    cfg = config.default_scoring()
    stored = get_setting(session, "scoring")
    if stored:
        for k, v in stored.items():
            if k == "weights":
                cfg["weights"].update(v)
            else:
                cfg[k] = v
    return cfg
