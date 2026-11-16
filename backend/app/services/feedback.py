"""User feedback loop: decisions on flagged transactions reshape the behavioural profile."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from sqlalchemy.orm import Session

from .. import config
from ..db.models import FeedbackEvent, Transaction
from .pipeline import RiskPipeline

ACTIONS = {"this_was_me", "not_recognised", "review_later"}

MESSAGES = {
    "this_was_me": "Thanks — we've added {m} to your trusted merchants and included this transaction in your normal behaviour. Similar activity will score lower from now on.",
    "not_recognised": "Noted. We've excluded this transaction from your normal behaviour and will treat future activity at {m} with extra caution. If you don't recognise it, consider contacting your bank or card issuer directly — we can't confirm whether it is fraudulent.",
    "review_later": "No problem — we've kept this in your review queue. It is not counted as normal behaviour until you decide.",
}


class FeedbackError(ValueError):
    pass


def apply_feedback(session: Session, txn_id: int, action: str, user_id: str = config.DEFAULT_USER) -> Dict[str, Any]:
    if action not in ACTIONS:
        raise FeedbackError(f"Unknown action '{action}'. Expected one of {sorted(ACTIONS)}.")
    t = session.get(Transaction, txn_id)
    if t is None or t.user_id != user_id:
        raise LookupError("Transaction not found")
    t.feedback = action
    t.feedback_at = datetime.utcnow()
    session.add(FeedbackEvent(user_id=user_id, transaction_id=t.id, merchant=t.merchant, action=action))
    session.commit()
    # Re-run the chronological pass so the profile reflects the decision.
    RiskPipeline(session, user_id).rescore_all()
    session.refresh(t)
    return {"message": MESSAGES[action].format(m=t.merchant), "transaction_id": t.id, "action": action}
