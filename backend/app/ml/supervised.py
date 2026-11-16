"""Optional supervised model, used ONLY when labels exist.

A personal CSV has no fraud labels, so this is intentionally not part of the
default scoring path. Labels can come from (a) a labelled dataset the developer
supplies, or (b) the user's own "This was me" / "I don't recognise this"
feedback once enough has accumulated. XGBoost is used when installed, otherwise a
Random Forest.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import cross_val_predict
from sklearn.metrics import average_precision_score

MIN_LABELS = 20
MIN_PER_CLASS = 5


def _make_estimator() -> Any:
    try:  # pragma: no cover - xgboost is optional
        from xgboost import XGBClassifier

        return XGBClassifier(n_estimators=150, max_depth=3, learning_rate=0.1, eval_metric="logloss", n_jobs=1), "xgboost"
    except Exception:
        return RandomForestClassifier(n_estimators=200, class_weight="balanced", random_state=42, n_jobs=1), "random_forest"


class SupervisedFraudModel:
    def __init__(self) -> None:
        self.model: Optional[Any] = None
        self.kind: Optional[str] = None
        self.metrics: Dict[str, Any] = {}

    @staticmethod
    def status(labels: pd.Series) -> Dict[str, Any]:
        pos, neg = int((labels == 1).sum()), int((labels == 0).sum())
        ok = (pos + neg) >= MIN_LABELS and pos >= MIN_PER_CLASS and neg >= MIN_PER_CLASS
        return {"labelled": pos + neg, "positives": pos, "negatives": neg, "can_train": ok,
                "reason": None if ok else f"Needs at least {MIN_LABELS} labels with {MIN_PER_CLASS}+ of each class"}

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "SupervisedFraudModel":
        st = self.status(y)
        if not st["can_train"]:
            raise ValueError(st["reason"])
        est, self.kind = _make_estimator()
        folds = min(5, int(min((y == 1).sum(), (y == 0).sum())))
        proba = cross_val_predict(est, X.values, y.values, cv=folds, method="predict_proba")[:, 1]
        self.metrics = {"average_precision": float(average_precision_score(y, proba)), "cv_folds": folds}
        est.fit(X.values, y.values)
        self.model = est
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        if self.model is None:
            raise RuntimeError("Model not trained")
        return self.model.predict_proba(X.values)[:, 1]
