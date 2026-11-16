"""Point-in-time feature engineering for the ML layer.

Every feature for a transaction is computed using *only earlier transactions*
(expanding / shifted statistics), so there is no leakage from the future and the
same function works for a single freshly-arrived transaction appended to history.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "log_amount",
    "amount_z_global",
    "amount_z_category",
    "hour_sin",
    "hour_cos",
    "is_weekend",
    "log_merchant_prior_count",
    "category_prior_share",
    "log_gap_minutes",
    "txns_prev_24h",
    "dow",
]


def compute_features(df: pd.DataFrame) -> pd.DataFrame:
    """Return one feature row per debit in ``df``.

    ``df`` needs columns: ts, amount, merchant, category, has_time. It must be
    sorted chronologically; the returned frame shares ``df``'s index.
    """
    if df.empty:
        return pd.DataFrame(columns=FEATURE_COLUMNS)
    d = df.copy()
    d["ts"] = pd.to_datetime(d["ts"])
    n = len(d)

    la = np.log(d["amount"].clip(lower=1.0))
    feats = pd.DataFrame(index=d.index)
    feats["log_amount"] = la

    g_mean = la.expanding().mean().shift(1)
    g_std = la.expanding().std().shift(1).clip(lower=0.3)
    z_global = ((la - g_mean) / g_std).replace([np.inf, -np.inf], np.nan)
    feats["amount_z_global"] = z_global.fillna(0.0)

    grp = la.groupby(d["category"])
    c_mean = grp.transform(lambda s: s.expanding().mean().shift(1))
    c_std = grp.transform(lambda s: s.expanding().std().shift(1)).clip(lower=0.3)
    z_cat = ((la - c_mean) / c_std).replace([np.inf, -np.inf], np.nan)
    feats["amount_z_category"] = z_cat.fillna(feats["amount_z_global"])

    hour = d["ts"].dt.hour + d["ts"].dt.minute / 60.0
    timed = d["has_time"].astype(bool)
    feats["hour_sin"] = np.where(timed, np.sin(2 * np.pi * hour / 24), 0.0)
    feats["hour_cos"] = np.where(timed, np.cos(2 * np.pi * hour / 24), 0.0)
    feats["dow"] = d["ts"].dt.dayofweek
    feats["is_weekend"] = (feats["dow"] >= 5).astype(int)

    feats["log_merchant_prior_count"] = np.log1p(d.groupby("merchant").cumcount())
    feats["category_prior_share"] = d.groupby("category").cumcount() / np.maximum(np.arange(n), 1)

    gap = d["ts"].diff().dt.total_seconds().div(60.0)
    feats["log_gap_minutes"] = np.log1p(gap.fillna(1440.0).clip(lower=0))

    counts = pd.Series(1.0, index=d["ts"].values).rolling("24h", closed="left").sum().fillna(0.0)
    feats["txns_prev_24h"] = counts.values
    return feats[FEATURE_COLUMNS]
