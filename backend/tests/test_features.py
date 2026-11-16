import numpy as np
import pandas as pd

from app.features.engineering import FEATURE_COLUMNS, compute_features


def _df(rows):
    return pd.DataFrame(rows, columns=["ts", "amount", "merchant", "category", "has_time"]).assign(ts=lambda d: pd.to_datetime(d.ts))


BASE = [
    ("2026-01-01 10:00", 300, "Swiggy", "Dining", True),
    ("2026-01-01 10:20", 320, "Swiggy", "Dining", True),
    ("2026-01-02 22:30", 1500, "Amazon", "Shopping", True),
    ("2026-01-05 03:00", 400, "Swiggy", "Dining", True),
]


def test_columns_shape_and_no_nans():
    f = compute_features(_df(BASE))
    assert list(f.columns) == FEATURE_COLUMNS and len(f) == 4
    assert not f.isna().any().any() and np.isfinite(f.values).all()


def test_point_in_time_no_leakage():
    f = compute_features(_df(BASE))
    assert f["log_merchant_prior_count"].tolist() == [0.0, np.log1p(1), 0.0, np.log1p(2)]
    # appending future rows must never change earlier rows' features
    longer = compute_features(_df(BASE + [("2026-01-06 12:00", 99999, "Swiggy", "Dining", True)]))
    pd.testing.assert_frame_equal(f.reset_index(drop=True), longer.iloc[:4].reset_index(drop=True))


def test_rolling_24h_count_excludes_current_and_old():
    f = compute_features(_df(BASE))
    assert f["txns_prev_24h"].tolist() == [0, 1, 0, 0]  # the 22:30 txn is >24h after the 01-01 ones


def test_time_encoding_and_weekend():
    f = compute_features(_df(BASE))
    assert f["hour_sin"].iloc[3] > 0.99 * np.sin(2 * np.pi * 3 / 24) - 1e-9
    assert f["is_weekend"].tolist() == [0, 0, 0, 0]  # Thu, Thu, Fri, Mon
    f2 = compute_features(_df([("2026-01-03 10:00", 100, "A", "X", True)]))
    assert f2["is_weekend"].iloc[0] == 1


def test_untimed_rows_get_neutral_time_features():
    f = compute_features(_df([("2026-01-01 00:00", 100, "A", "X", False), ("2026-01-02 00:00", 100, "A", "X", False)]))
    assert (f["hour_sin"] == 0).all() and (f["hour_cos"] == 0).all()


def test_amount_z_score_flags_outlier():
    rows = [(f"2026-01-{d:02d} 12:00", 300 + d, "Swiggy", "Dining", True) for d in range(1, 21)]
    rows.append(("2026-01-25 12:00", 30000, "Swiggy", "Dining", True))
    f = compute_features(_df(rows))
    assert f["amount_z_global"].iloc[-1] > 5 and abs(f["amount_z_global"].iloc[10]) < 3


def test_single_and_empty_frames():
    assert len(compute_features(_df(BASE[:1]))) == 1
    assert compute_features(_df([])).empty
