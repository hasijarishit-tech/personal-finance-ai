"""Model / risk-engine monitoring: volume, alert rates, score distribution and feedback quality."""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..db.models import Alert, EngineRun, FeedbackEvent


def monitoring_report(session: Session, user_id: str = config.DEFAULT_USER) -> Dict[str, Any]:
    rows = repo.all_transactions(session, user_id)
    debits = [r for r in rows if r.direction == "debit"]
    scores = np.array([r.risk_score or 0 for r in debits]) if debits else np.array([0.0])
    lv = Counter(r.risk_level for r in debits)
    n = max(len(debits), 1)
    alerts = list(session.scalars(select(Alert).where(Alert.user_id == user_id)))
    txn_alerts = [a for a in alerts if a.kind == "transaction"]
    pat_alerts = [a for a in alerts if a.kind == "pattern"]
    fb = list(session.scalars(select(FeedbackEvent).where(FeedbackEvent.user_id == user_id)))
    by_txn = {}
    for e in fb:  # latest decision per transaction
        by_txn[e.transaction_id] = e.action
    score_of = {r.id: (r.risk_score or 0) for r in rows}
    thr = repo.load_scoring_config(session)["alert_threshold"]
    confirmed_safe = sum(1 for t, a in by_txn.items() if a == "this_was_me")
    confirmed_susp = sum(1 for t, a in by_txn.items() if a == "not_recognised")
    pending = sum(1 for t, a in by_txn.items() if a == "review_later")
    false_pos = sum(1 for t, a in by_txn.items() if a == "this_was_me" and score_of.get(t, 0) >= thr)
    reviewed_alerts = false_pos + sum(1 for t, a in by_txn.items() if a == "not_recognised" and score_of.get(t, 0) >= thr)
    runs = list(session.scalars(select(EngineRun).where(EngineRun.user_id == user_id).order_by(EngineRun.id.desc()).limit(200)))
    rt = [r.duration_ms for r in runs if r.kind == "realtime"]
    batch = [r for r in runs if r.kind == "batch"]
    src = Counter(r.source for r in rows)
    weekly: Dict[str, List[float]] = {}
    for r in debits:
        iso = r.ts.isocalendar()
        weekly.setdefault(f"{iso[0]}-W{iso[1]:02d}", []).append(r.risk_score or 0)
    return {
        "transactions_processed": len(rows), "debits_scored": len(debits), "by_source": dict(src),
        "alerts": {"total": len(alerts), "transaction": len(txn_alerts), "pattern": len(pat_alerts),
                   "open": sum(1 for a in alerts if a.status == "open"),
                   "resolved": sum(1 for a in alerts if a.status == "resolved"), "dismissed": sum(1 for a in alerts if a.status == "dismissed")},
        "high_risk_pct": round(100 * (lv.get("High", 0) + lv.get("Critical", 0)) / n, 2),
        "avg_risk_score": round(float(scores.mean()), 2), "median_risk_score": round(float(np.median(scores)), 1),
        "p95_risk_score": round(float(np.percentile(scores, 95)), 1),
        "distribution": [{"level": k, "count": lv.get(k, 0), "pct": round(100 * lv.get(k, 0) / n, 2)} for k in ("Low", "Medium", "High", "Critical")],
        "histogram": [{"bucket": f"{lo}-{lo + 9}", "count": int(((scores >= lo) & (scores < lo + 10 if lo < 90 else scores <= 100)).sum())} for lo in range(0, 100, 10)],
        "feedback": {
            "reviewed": len(by_txn), "confirmed_legitimate": confirmed_safe, "confirmed_suspicious": confirmed_susp, "review_later": pending,
            "false_positive_feedback": false_pos,
            "alert_precision": round(confirmed_susp / reviewed_alerts, 3) if reviewed_alerts else None,
            "note": "Precision = alerts the user marked 'I don't recognise this' / alerts the user has reviewed. Needs real feedback to be meaningful.",
        },
        "engine": {
            "version": "2.0", "realtime_events": len(rt),
            "realtime_latency_ms_avg": round(float(np.mean(rt)), 1) if rt else None,
            "realtime_latency_ms_p95": round(float(np.percentile(rt, 95)), 1) if rt else None,
            "last_batch": {"n_scored": batch[0].n_scored, "duration_ms": batch[0].duration_ms, "at": batch[0].created_at.isoformat()} if batch else None,
        },
        "weekly_avg_risk": [{"week": k, "avg": round(float(np.mean(v)), 1), "n": len(v)} for k, v in sorted(weekly.items())[-20:]],
    }
