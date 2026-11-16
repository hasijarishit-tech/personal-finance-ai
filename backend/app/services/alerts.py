"""Alert Service: turns scored transactions into reviewable, carefully-worded alerts."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..db.models import STATUS_NEEDS_REVIEW, STATUS_REVIEW_LATER, Transaction
from ..utils import inr
from .serializers import txn_to_dict


def alert_payload(t: Transaction) -> Dict[str, Any]:
    """The 'potentially suspicious transaction' card shown to the user."""
    d = txn_to_dict(t, detail=True)
    reasons = [r for r in (t.analysis or {}).get("reasons", []) if r.get("code") not in ("LEARNING",)]
    return {
        "transaction": d,
        "title": "Potentially suspicious transaction" if t.risk_score >= 61 else "Unusual transaction",
        "amount_label": inr(t.amount),
        "merchant": t.merchant,
        "risk_score": d["risk_score"],
        "risk_level": t.risk_level,
        "reasons": reasons,
        "factors": (t.analysis or {}).get("factors", []),
        "actions": [
            {"key": "this_was_me", "label": "This was me"},
            {"key": "not_recognised", "label": "I don't recognise this"},
            {"key": "review_later", "label": "Review later"},
        ],
        "disclaimer": "This is an anomaly signal based on your own history, not a confirmation of fraud.",
    }


def open_alerts(session: Session, user_id: str = config.DEFAULT_USER, limit: int = 100) -> List[Transaction]:
    stmt = (
        select(Transaction)
        .where(Transaction.user_id == user_id, Transaction.status.in_([STATUS_NEEDS_REVIEW, STATUS_REVIEW_LATER]))
        .order_by(Transaction.risk_score.desc(), Transaction.ts.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))
