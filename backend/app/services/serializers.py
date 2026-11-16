from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..db.models import Transaction

STATUS_LABELS = {
    "clear": "Clear",
    "needs_review": "Needs review",
    "verified": "Confirmed by you",
    "reported": "Not recognised",
    "review_later": "Review later",
}


def txn_to_dict(t: Transaction, detail: bool = False) -> Dict[str, Any]:
    d: Dict[str, Any] = {
        "id": t.id,
        "date": t.ts.isoformat(),
        "has_time": bool(t.has_time),
        "merchant": t.merchant,
        "amount": t.amount,
        "direction": t.direction,
        "type": t.txn_type,
        "category": t.category,
        "location": t.location,
        "risk_score": int(round(t.risk_score or 0)),
        "risk_level": t.risk_level,
        "status": t.status,
        "status_label": STATUS_LABELS.get(t.status, t.status),
        "source": t.source,
        "headline": (t.analysis or {}).get("headline"),
        "top_reasons": [r["text"] for r in (t.analysis or {}).get("reasons", []) if r.get("code") != "LEARNING"][:3],
    }
    if detail:
        d.update(
            description=t.description,
            raw_merchant=t.raw_merchant,
            analysis=t.analysis,
            ml_score=t.ml_score,
            feedback=t.feedback,
            confidence=t.confidence,
        )
    return d
