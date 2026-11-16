"""Alert Engine: turns scored transactions and detected patterns into persisted, reviewable alerts.

* Transaction alert  - one per High/Critical debit (score >= alert threshold)
* Pattern alert      - multi-transaction behaviours (see detection/patterns.py)

Wording is deliberately cautious: "Potentially suspicious", never "fraud".
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..db.models import Alert, Transaction
from ..detection.patterns import PATTERN_TITLES, PatternAlert
from ..domain import RiskAssessment
from ..utils import inr


def alert_to_dict(a: Alert) -> Dict[str, Any]:
    return {
        "id": a.id, "kind": a.kind, "pattern_type": a.pattern_type, "transaction_id": a.transaction_id, "level": a.level,
        "risk_score": int(round(a.risk_score or 0)), "title": a.title, "summary": a.summary, "detail": a.detail or {},
        "status": a.status, "created_at": a.created_at.isoformat() if a.created_at else None,
        "event_time": a.event_time.isoformat() if a.event_time else None,
    }


class AlertEngine:
    def __init__(self, session: Session, threshold: int = 61, user_id: str = config.DEFAULT_USER):
        self.session = session
        self.threshold = threshold
        self.user_id = user_id

    # ------------------------------------------------------------ lookups
    def _by_key(self, key: str) -> Optional[Alert]:
        return self.session.scalars(select(Alert).where(Alert.user_id == self.user_id, Alert.dedupe_key == key)).first()

    # ---------------------------------------------------------- real-time
    def on_transaction(self, txn: Transaction, a: RiskAssessment) -> Optional[Alert]:
        if txn.direction != "debit" or a.score < self.threshold:
            return None
        return self._upsert_txn_alert(txn, a.score, a.level, [r.text for r in a.reasons if r.code != "LEARNING"][:3])

    def _upsert_txn_alert(self, txn: Transaction, score: float, level: str, reasons: List[str]) -> Alert:
        key = f"txn:{txn.id}"
        row = self._by_key(key)
        summary = f"{inr(txn.amount)} at {txn.merchant} — risk {int(round(score))}/100"
        detail = {"merchant": txn.merchant, "amount": txn.amount, "reasons": reasons}
        if row is None:
            row = Alert(user_id=self.user_id, kind="transaction", transaction_id=txn.id, level=level, risk_score=score,
                        title="Potentially suspicious transaction", summary=summary, detail=detail, status="open",
                        dedupe_key=key, event_time=txn.ts)
            self.session.add(row)
        elif row.status == "open":
            row.level, row.risk_score, row.summary, row.detail = level, score, summary, detail
        return row

    def on_patterns(self, patterns: Iterable[PatternAlert]) -> List[Alert]:
        out = []
        for p in patterns:
            row = self._by_key(f"pat:{p.key}")
            detail = {**p.metrics, "txn_ids": p.txn_ids}
            if row is None:
                row = Alert(user_id=self.user_id, kind="pattern", pattern_type=p.pattern, level=p.level, risk_score=p.score,
                            title=f"Pattern alert: {p.title}", summary=p.summary, detail=detail, status="open",
                            dedupe_key=f"pat:{p.key}", event_time=p.event_time)
                self.session.add(row)
                out.append(row)
            elif row.status == "open":
                row.level, row.risk_score, row.summary, row.detail, row.event_time = p.level, p.score, p.summary, detail, p.event_time
                out.append(row)  # an existing cluster grew: surface the update
        return out

    # -------------------------------------------------------------- batch
    def sync_all(self, rows: List[Transaction], patterns: List[PatternAlert]) -> int:
        """Rebuild alerts from a full re-score, preserving the user's resolved/dismissed decisions."""
        existing = {a.dedupe_key: a for a in self.session.scalars(select(Alert).where(Alert.user_id == self.user_id))}
        wanted: set = set()
        created = 0
        for r in rows:
            if r.direction == "debit" and (r.risk_score or 0) >= self.threshold:
                key = f"txn:{r.id}"
                wanted.add(key)
                reasons = [x["text"] for x in (r.analysis or {}).get("reasons", []) if x["code"] != "LEARNING"][:3]
                was_new = key not in existing
                alert = self._upsert_txn_alert(r, r.risk_score, r.risk_level, reasons)
                if r.feedback in ("this_was_me", "not_recognised") and alert.status == "open":
                    alert.status, alert.resolved_at = "resolved", datetime.utcnow()
                created += int(was_new)
                existing[key] = alert
        for p in patterns:
            key = f"pat:{p.key}"
            wanted.add(key)
            was_new = key not in existing
            self.on_patterns([p])
            created += int(was_new)
            existing.setdefault(key, self._by_key(key))  # type: ignore[arg-type]
        # drop open alerts that no longer apply (score fell below threshold / pattern gone)
        for key, a in list(existing.items()):
            if a is not None and key not in wanted and a.status == "open":
                self.session.delete(a)
        self.session.flush()
        return created

    # ------------------------------------------------------------ actions
    def resolve_transaction_alert(self, txn_id: int, action: str) -> None:
        row = self._by_key(f"txn:{txn_id}")
        if row is None:
            return
        if action in ("this_was_me", "not_recognised"):
            row.status, row.resolved_at = "resolved", datetime.utcnow()
            row.detail = {**(row.detail or {}), "resolution": action}
        elif action == "review_later":
            row.status = "open"

    def dismiss(self, alert_id: int) -> bool:
        a = self.session.get(Alert, alert_id)
        if a is None or a.user_id != self.user_id:
            return False
        a.status, a.resolved_at = "dismissed", datetime.utcnow()
        self.session.commit()
        return True


def open_pattern_alerts(session: Session, user_id: str = config.DEFAULT_USER) -> List[Alert]:
    stmt = select(Alert).where(Alert.user_id == user_id, Alert.kind == "pattern", Alert.status == "open").order_by(Alert.event_time.desc())
    return list(session.scalars(stmt))
