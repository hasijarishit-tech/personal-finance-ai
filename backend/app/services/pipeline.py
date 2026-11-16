"""Orchestrates Feature Engineering -> Behavioural Engine -> Risk Engine -> Alert Service.

    rescore_all()   full chronological pass (after bulk ingest, feedback or config change)
    score_incoming() real-time path: score one new transaction against the stored profile
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..db.models import (
    STATUS_CLEAR, STATUS_NEEDS_REVIEW, STATUS_REPORTED, STATUS_REVIEW_LATER, STATUS_VERIFIED, Transaction,
)
from ..detection.engine import RiskEngine, build_profile, row_to_txn, run_history
from ..domain import RiskAssessment
from ..features.engineering import compute_features
from ..ml.isolation_forest import IsolationForestScorer

_MODEL_CACHE: Dict[Tuple[Any, ...], IsolationForestScorer] = {}


def derive_status(row: Transaction, score: int, threshold: int) -> str:
    if row.feedback == "this_was_me":
        return STATUS_VERIFIED
    if row.feedback == "not_recognised":
        return STATUS_REPORTED
    if row.feedback == "review_later":
        return STATUS_REVIEW_LATER
    if row.direction == "debit" and score >= threshold:
        return STATUS_NEEDS_REVIEW
    return STATUS_CLEAR


def _rows_to_df(rows: List[Transaction]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"id": r.id, "ts": r.ts, "amount": r.amount, "merchant": r.merchant, "category": r.category, "has_time": r.has_time} for r in rows]
    )


class RiskPipeline:
    def __init__(self, session: Session, user_id: str = config.DEFAULT_USER):
        self.session = session
        self.user_id = user_id
        self.config = repo.load_scoring_config(session)
        self.engine = RiskEngine(self.config)

    # -------------------------------------------------------------- helpers
    def _apply(self, row: Transaction, a: RiskAssessment) -> None:
        row.risk_score = float(a.score)
        row.risk_level = a.level
        row.ml_score = a.ml_score
        row.confidence = a.confidence
        row.analysis = a.to_dict(self.engine.weights)
        row.status = derive_status(row, a.score, self.engine.alert_threshold)

    def _ml_enabled(self) -> bool:
        return bool(self.config.get("ml_enabled", True)) and self.engine.ml_blend > 0

    # ----------------------------------------------------------- full pass
    def rescore_all(self) -> int:
        rows = repo.all_transactions(self.session, self.user_id)
        if not rows:
            return 0
        ml_scores: Dict[int, float] = {}
        debits = [r for r in rows if r.direction == "debit"]
        if self._ml_enabled() and len(debits) >= 60:
            df = _rows_to_df(debits)
            feats = compute_features(df)
            scorer = IsolationForestScorer().fit(feats)
            scores = scorer.score(feats)
            # ML is only meaningful once there is history to learn from
            ml_scores = {int(i): float(s) for k, (i, s) in enumerate(zip(df["id"], scores)) if k >= 60}
            _MODEL_CACHE[(self.user_id,)] = scorer
            _MODEL_CACHE[(self.user_id, "sig")] = (len(debits), max(r.id for r in debits))  # type: ignore[assignment]
        _profile, assessments = run_history(self.engine, rows, ml_scores)
        for r in rows:
            self._apply(r, assessments[r.id])
        self.session.commit()
        return len(rows)

    # ------------------------------------------------------- real-time path
    def _ml_for_new(self, history_debits: List[Transaction], new: Transaction) -> Optional[float]:
        if not self._ml_enabled() or len(history_debits) < 60:
            return None
        sig = (len(history_debits), max(r.id for r in history_debits))
        scorer = _MODEL_CACHE.get((self.user_id,))
        if scorer is None or _MODEL_CACHE.get((self.user_id, "sig")) != sig:
            hdf = _rows_to_df(history_debits)
            scorer = IsolationForestScorer().fit(compute_features(hdf))
            _MODEL_CACHE[(self.user_id,)] = scorer
            _MODEL_CACHE[(self.user_id, "sig")] = sig  # type: ignore[assignment]
        full = _rows_to_df(history_debits + [new])
        feats = compute_features(full)
        return float(scorer.score(feats.iloc[[-1]])[0])

    def score_incoming(self, row: Transaction) -> RiskAssessment:
        """Score ``row`` (already inserted) against everything that came before it."""
        rows = repo.all_transactions(self.session, self.user_id)
        key = (row.ts, row.id)
        history = [r for r in rows if r.id != row.id and (r.ts, r.id) < key]
        if row.direction != "debit":
            a = self.engine.assess_credit()
        else:
            profile = build_profile(self.engine, history)
            ml = self._ml_for_new([r for r in history if r.direction == "debit"], row)
            a = self.engine.assess(profile, row_to_txn(row), ml)
        self._apply(row, a)
        self.session.commit()
        return a
