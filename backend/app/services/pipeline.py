"""Orchestrates the real-time pipeline stages after normalisation:

    Feature Engineering -> Behavioural Analysis -> Risk Engine -> Alert Engine -> persist

    rescore_all()    full chronological pass (after bulk ingest, feedback or config change)
    score_incoming() real-time path: score one new transaction against the stored baseline

Both record an ``EngineRun`` (latency, volume, alerts) for model monitoring. ``last_trace`` holds
per-stage timings for the most recent real-time event so the UI can show the pipeline working.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..db.models import (
    STATUS_CLEAR, STATUS_NEEDS_REVIEW, STATUS_REPORTED, STATUS_REVIEW_LATER, STATUS_VERIFIED, EngineRun, Transaction,
)
from ..detection.engine import RiskEngine, build_profile, is_trusted, row_to_txn, run_history
from ..detection.patterns import PatternAlert, detect_patterns
from ..domain import RiskAssessment
from ..features.engineering import compute_features
from ..ml.isolation_forest import IsolationForestScorer
from .alert_engine import AlertEngine
from .profile_store import save_profile, sync_subscriptions

ENGINE_VERSION = "2.0"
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
        self.alerts = AlertEngine(session, self.engine.alert_threshold, user_id)
        self.trace: List[Dict[str, Any]] = []
        self.new_alerts: List[Any] = []
        self.new_pattern_alerts: List[Any] = []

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

    def _stage(self, name: str, t0: float, detail: str) -> None:
        self.trace.append({"stage": name, "ms": round((time.perf_counter() - t0) * 1000, 1), "detail": detail, "status": "ok"})

    def _log_run(self, kind: str, n: int, ms: float, alerts: int) -> None:
        self.session.add(EngineRun(user_id=self.user_id, kind=kind, n_scored=n, duration_ms=round(ms, 1), alerts_created=alerts,
                                   engine_version=ENGINE_VERSION,
                                   config={"weights": self.engine.weights, "curve": self.engine.exponent,
                                           "alert_threshold": self.engine.alert_threshold}))

    # ----------------------------------------------------------- full pass
    def rescore_all(self) -> int:
        t_start = time.perf_counter()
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
        patterns: List[PatternAlert] = []
        profile, assessments = run_history(self.engine, rows, ml_scores, pattern_sink=patterns)
        for r in rows:
            self._apply(r, assessments[r.id])
        created = self.alerts.sync_all(rows, patterns)
        save_profile(self.session, profile, self.user_id)
        sync_subscriptions(self.session, repo.rows_to_df(rows), self.user_id)
        self._log_run("batch", len(rows), (time.perf_counter() - t_start) * 1000, created)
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
        t_start = time.perf_counter()
        self.trace = []
        rows = repo.all_transactions(self.session, self.user_id)
        key = (row.ts, row.id)
        history = [r for r in rows if r.id != row.id and (r.ts, r.id) < key]

        t0 = time.perf_counter()
        hist_debits = [r for r in history if r.direction == "debit"]
        ml = None if row.direction != "debit" else self._ml_for_new(hist_debits, row)
        self._stage("Feature engineering", t0, f"{len(hist_debits)} historical debits → point-in-time features"
                    + (f"; Isolation Forest outlier score {ml:.2f}" if ml is not None else "; ML skipped (not enough history)"))

        t0 = time.perf_counter()
        profile = build_profile(self.engine, history)
        self._stage("Behavioural analysis", t0, f"baseline from {profile.n_debits} trusted transactions, {len(profile.merch_trusted)} known merchants")

        t0 = time.perf_counter()
        patterns: List[PatternAlert] = []
        if row.direction != "debit":
            a = self.engine.assess_credit()
        else:
            txn = row_to_txn(row)
            a = self.engine.assess(profile, txn, ml)
            patterns = detect_patterns(profile, txn, self.engine.min_history)
        self._apply(row, a)
        self._stage("Risk engine", t0, f"risk {a.score}/100 ({a.level}); {len([r for r in a.reasons if r.code != 'LEARNING'])} reasons")

        t0 = time.perf_counter()
        created = []
        ta = self.alerts.on_transaction(row, a)
        if ta is not None:
            created.append(ta)
        pat = self.alerts.on_patterns(patterns)
        created.extend(pat)
        self.new_alerts = [x for x in created]
        self.new_pattern_alerts = pat
        # fold the new transaction into the stored baseline
        if row.direction == "debit":
            trusted, verified, reported = is_trusted(a.score, row.status, row.feedback, self.engine.alert_threshold)
            profile.update(row_to_txn(row), trusted=trusted, user_verified=verified, reported=reported)
        save_profile(self.session, profile, self.user_id)
        self.session.flush()
        self._stage("Alert engine", t0, f"{len(created)} alert(s) created" if created else "no alert needed")

        self.session.flush()
        self._log_run("realtime", 1, (time.perf_counter() - t_start) * 1000, len(created))
        self.session.commit()
        return a
