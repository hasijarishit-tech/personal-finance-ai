"""Plain domain objects shared by every layer (no framework dependencies)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

COMPONENTS = ["amount", "merchant", "category", "time", "velocity", "deviation"]

COMPONENT_LABELS = {
    "amount": "Amount anomaly",
    "merchant": "Merchant novelty",
    "category": "Category anomaly",
    "time": "Time anomaly",
    "velocity": "Transaction velocity",
    "deviation": "Behavioural deviation",
}

COMPONENT_DESCRIPTIONS = {
    "amount": "How large the amount is compared with what you normally spend at this merchant / in this category (robust z-score on log amounts).",
    "merchant": "How unfamiliar this merchant is, based on your confirmed history with it.",
    "category": "How rarely you spend in this category (share of your historical transactions).",
    "time": "Whether the transaction happened outside the hours you normally spend.",
    "velocity": "Bursts of activity, near-duplicate charges and unusual numbers of transactions in a day.",
    "deviation": "Deviation from your monthly pace, weekly spending, category budgets, merchant concentration and usual locations.",
}

CATEGORIES = [
    "Groceries", "Dining", "Transport", "Fuel", "Shopping", "Entertainment",
    "Utilities", "Rent", "Subscriptions", "Health", "Travel", "Cash Withdrawal",
    "Transfers", "Education", "Insurance", "Investments", "Electronics",
    "Jewellery", "Income", "Refund", "Other",
]

TXN_TYPES = ["UPI", "Card", "Net Banking", "ATM", "Auto-debit", "Transfer", "Cash", "Cheque", "Other"]

LEVELS = ["Low", "Medium", "High", "Critical"]


def risk_level(score: float) -> str:
    """0-30 Low, 31-60 Medium, 61-80 High, 81-100 Critical."""
    s = int(round(score))
    if s <= 30:
        return "Low"
    if s <= 60:
        return "Medium"
    if s <= 80:
        return "High"
    return "Critical"


def headline_for(level: str) -> str:
    # Deliberately never says "fraud": we detect anomalies, not intent.
    return {
        "Low": "Consistent with your usual behaviour",
        "Medium": "A little unusual for you",
        "High": "Potentially suspicious",
        "Critical": "Potentially suspicious — please review",
    }[level]


@dataclass
class NormalisedTransaction:
    ts: datetime
    has_time: bool
    merchant: str
    raw_merchant: str
    description: str
    amount: float  # always positive
    direction: str  # "debit" | "credit"
    txn_type: str
    category: str
    location: Optional[str] = None
    external_id: Optional[str] = None
    source: str = "csv"
    dedupe_key: str = ""


@dataclass
class Reason:
    code: str
    component: str
    text: str
    severity: float  # 0..1

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "component": self.component, "text": self.text, "severity": round(self.severity, 3)}


@dataclass
class Signal:
    key: str
    score: float  # 0..1
    detail: Dict[str, Any] = field(default_factory=dict)
    reasons: List[Reason] = field(default_factory=list)


@dataclass
class RiskAssessment:
    score: int
    level: str
    raw_weighted: float
    components: Dict[str, Signal]
    contributions: Dict[str, float]
    reasons: List[Reason]
    positives: List[str]
    confidence: float
    learning: bool
    ml_score: Optional[float] = None
    headline: str = ""

    def to_dict(self, weights: Dict[str, float]) -> Dict[str, Any]:
        return {
            "score": self.score,
            "level": self.level,
            "headline": self.headline,
            "confidence": round(self.confidence, 3),
            "learning": self.learning,
            "ml_score": None if self.ml_score is None else round(self.ml_score, 3),
            "factors": [
                {
                    "key": k,
                    "label": COMPONENT_LABELS[k],
                    "weight": round(weights.get(k, 0.0), 4),
                    "signal": round(self.components[k].score, 3),
                    "points": round(self.contributions.get(k, 0.0), 1),
                    "detail": self.components[k].detail,
                }
                for k in COMPONENTS
            ],
            "reasons": [r.to_dict() for r in self.reasons],
            "positives": self.positives,
        }
