"""Transparent personalised risk scoring.

    weighted = sum_i (w_i * s_i)              s_i in [0,1] are the six signals
    risk     = 100 * (1 - (1 - weighted)^k)   monotonic calibration (k = curve_exponent)
    risk    *= 0.4 + 0.6 * confidence         dampened while the baseline is still learning
    risk     = max(risk, (1-b)*risk + b*ML)   optional Isolation Forest can lift (never lower) the score

Every step is returned so the UI can show exactly where the number came from.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..domain import (
    COMPONENT_LABELS, COMPONENTS, Reason, RiskAssessment, Signal, headline_for, risk_level,
)
from ..utils import clip, inr
from . import signals as sig
from .patterns import detect_patterns
from .profile import BehaviouralProfile, Txn

SIGNAL_FUNCS = {
    "amount": sig.amount_signal,
    "merchant": sig.merchant_signal,
    "category": sig.category_signal,
    "time": sig.time_signal,
    "velocity": sig.velocity_signal,
    "deviation": sig.deviation_signal,
}


def normalise_weights(weights: Dict[str, float]) -> Dict[str, float]:
    w = {k: max(float(weights.get(k, 0.0)), 0.0) for k in COMPONENTS}
    total = sum(w.values())
    if total <= 0:
        raise ValueError("At least one scoring weight must be greater than zero.")
    return {k: v / total for k, v in w.items()}


class RiskEngine:
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.weights = normalise_weights(config["weights"])
        self.exponent = float(config.get("curve_exponent", 1.6))
        self.min_history = max(int(config.get("min_history", 25)), 1)
        self.ml_blend = float(config.get("ml_blend", 0.2)) if config.get("ml_enabled", True) else 0.0
        self.alert_threshold = int(config.get("alert_threshold", 61))

    # ---------------------------------------------------------------- assess
    def assess(self, profile: BehaviouralProfile, t: Txn, ml_score: Optional[float] = None) -> RiskAssessment:
        components: Dict[str, Signal] = {k: fn(profile, t) for k, fn in SIGNAL_FUNCS.items()}

        weighted = sum(self.weights[k] * components[k].score for k in COMPONENTS)
        calibrated = 100.0 * (1.0 - (1.0 - clip(weighted)) ** self.exponent)

        confidence = clip(min(profile.n_debits / self.min_history, profile.span_days() / 21.0))
        learning = confidence < 1.0
        score = calibrated * (0.4 + 0.6 * confidence)
        for key, rule in (self.config.get("floors") or {}).items():
            if key in components and components[key].score >= float(rule.get("signal", 1.0)):
                score = max(score, float(rule.get("floor", 0)) * (0.4 + 0.6 * confidence))
        if learning:  # a half-trained baseline cannot justify a high-risk call
            score = min(score, 20.0 + 20.0 * confidence)

        if ml_score is not None and self.ml_blend > 0:
            score = max(score, (1 - self.ml_blend) * score + self.ml_blend * 100.0 * ml_score)
        score = clip(score, 0.0, 100.0)
        final = int(round(score))
        level = risk_level(final)

        # Points per component (sum ~= final score) for the explanation bars.
        contributions = {k: 0.0 for k in COMPONENTS}
        if weighted > 0:
            for k in COMPONENTS:
                contributions[k] = score * (self.weights[k] * components[k].score) / weighted

        reasons: List[Reason] = []
        for k in COMPONENTS:
            reasons.extend(components[k].reasons)
        if ml_score is not None and ml_score >= 0.7:
            reasons.append(Reason("ML_OUTLIER", "ml",
                                  "A statistical outlier model (Isolation Forest) also rates this as unusual among your transactions", ml_score))
        reasons.sort(key=lambda r: -(r.severity * (self.weights.get(r.component, 0.15) + 0.05)))

        positives = self._positives(profile, t, components) if final <= 60 else []
        if learning:
            reasons.append(Reason("LEARNING", "confidence",
                                  f"Your baseline is still being learned ({profile.n_debits} transactions over {int(profile.span_days())} days) — scores are dampened", 0.0))

        return RiskAssessment(
            score=final, level=level, raw_weighted=weighted, components=components,
            contributions=contributions, reasons=reasons, positives=positives,
            confidence=confidence, learning=learning, ml_score=ml_score, headline=headline_for(level),
        )

    def assess_credit(self) -> RiskAssessment:
        comps = {k: Signal(k, 0.0) for k in COMPONENTS}
        return RiskAssessment(0, "Low", 0.0, comps, {k: 0.0 for k in COMPONENTS}, [],
                              ["Incoming payment — not scored for spending risk"], 1.0, False, None,
                              "Incoming payment")

    @staticmethod
    def _positives(p: BehaviouralProfile, t: Txn, comps: Dict[str, Signal]) -> List[str]:
        out: List[str] = []
        n = p.merch_trusted.get(t.merchant, 0)
        if n >= 3:
            out.append(f"Familiar merchant ({n} previous transactions)")
        if comps["amount"].score == 0 and comps["amount"].detail.get("typical_amount"):
            out.append(f"Amount is in line with your typical {inr(comps['amount'].detail['typical_amount'])}")
        if comps["category"].score < 0.2 and p.cat_count.get(t.category, 0) > 0:
            out.append(f"{t.category} is a regular category for you")
        if comps["time"].score < 0.2 and p.n_timed >= 20 and t.has_time and t.txn_type not in ("Auto-debit", "Transfer", "Cheque"):
            out.append("Happened within your usual spending hours")
        return out[:4]


# ------------------------------------------------------------ history runner
def is_trusted(score: int, status: Optional[str], feedback: Optional[str], threshold: int) -> Tuple[bool, bool, bool]:
    """Return (trusted_for_baseline, user_verified, reported)."""
    if feedback == "this_was_me" or status == "verified":
        return True, True, False
    if feedback == "not_recognised" or status == "reported":
        return False, False, True
    return score < threshold, False, False


def row_to_txn(r: Any) -> Txn:
    return Txn(ts=r.ts, merchant=r.merchant, amount=float(r.amount), category=r.category,
               txn_type=r.txn_type, location=r.location, has_time=bool(r.has_time),
               description=getattr(r, "description", "") or "", id=getattr(r, "id", None))


def run_history(
    engine: RiskEngine, rows: Iterable[Any], ml_scores: Optional[Dict[int, float]] = None,
    pattern_sink: Optional[List[Any]] = None,
) -> Tuple[BehaviouralProfile, Dict[int, RiskAssessment]]:
    """Score ``rows`` chronologically (each against the profile built from earlier rows).

    ``rows`` need ``id, ts, direction, merchant, amount, category, txn_type, location,
    has_time, feedback, status``.
    """
    profile = BehaviouralProfile()
    out: Dict[int, RiskAssessment] = {}
    for r in rows:
        if r.direction != "debit":
            out[r.id] = engine.assess_credit()
            continue
        t = row_to_txn(r)
        a = engine.assess(profile, t, (ml_scores or {}).get(r.id))
        out[r.id] = a
        if pattern_sink is not None:
            pattern_sink.extend(detect_patterns(profile, t, engine.min_history))
        trusted, verified, reported = is_trusted(a.score, r.status, r.feedback, engine.alert_threshold)
        profile.update(t, trusted=trusted, user_verified=verified, reported=reported)
    return profile, out


def build_profile(engine: RiskEngine, rows: Iterable[Any]) -> BehaviouralProfile:
    """Rebuild a profile from rows that already carry stored scores (no re-scoring)."""
    profile = BehaviouralProfile()
    for r in rows:
        if r.direction != "debit":
            continue
        trusted, verified, reported = is_trusted(int(round(r.risk_score or 0)), r.status, r.feedback, engine.alert_threshold)
        profile.update(row_to_txn(r), trusted=trusted, user_verified=verified, reported=reported)
    return profile
