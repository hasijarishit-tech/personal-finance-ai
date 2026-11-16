"""Unsupervised anomaly model (Isolation Forest).

Personal transaction history has no fraud labels, so unsupervised anomaly
detection is the right tool. The output is rank-normalised against the user's
own history: ``0`` = typical, ``1`` = among the most isolated ~1-5% of their
transactions. It is a *supplementary* signal; the rule engine stays the primary,
explainable scorer.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest


class IsolationForestScorer:
    def __init__(self, n_estimators: int = 150, random_state: int = 42, min_samples: int = 60):
        self.n_estimators = n_estimators
        self.random_state = random_state
        self.min_samples = min_samples
        self.model: Optional[IsolationForest] = None
        self._train_sorted: Optional[np.ndarray] = None

    @property
    def fitted(self) -> bool:
        return self.model is not None

    def fit(self, X: pd.DataFrame) -> "IsolationForestScorer":
        if len(X) < self.min_samples:
            self.model = None
            return self
        self.model = IsolationForest(
            n_estimators=self.n_estimators, contamination="auto", random_state=self.random_state, n_jobs=1
        )
        self.model.fit(X.values)
        self._train_sorted = np.sort(-self.model.score_samples(X.values))
        return self

    def score(self, X: pd.DataFrame) -> np.ndarray:
        """Return anomaly score in [0, 1] for each row (zeros if not fitted)."""
        if not self.fitted or len(X) == 0:
            return np.zeros(len(X))
        raw = -self.model.score_samples(X.values)  # higher = more anomalous
        pct = np.searchsorted(self._train_sorted, raw, side="right") / len(self._train_sorted)
        return np.clip((pct - 0.95) / 0.05, 0.0, 1.0)
