import json
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.db import repository as repo
from app.detection.profile import BehaviouralProfile, Txn
from app.detection import signals as sig
from app.ingestion.service import IngestionService
from app.ingestion.sources import CsvSource
from app.ml.isolation_forest import IsolationForestScorer
from app.ml.supervised import SupervisedFraudModel
from conftest import ROOT
from test_risk_scoring import NOW, trained_profile


@pytest.fixture()
def sample_rows(db_session, sample_bytes):
    IngestionService(db_session).ingest(CsvSource(sample_bytes), replace=True)
    return repo.all_transactions(db_session)


def _find(rows, merchant, amount):
    return [r for r in rows if r.merchant == merchant and abs(r.amount - amount) < 0.01]


def test_injected_anomalies_are_flagged(sample_rows):
    xyz = _find(sample_rows, "XYZ Store", 8999)[0]
    assert xyz.risk_score >= 61 and xyz.status == "needs_review"
    codes = {r["code"] for r in xyz.analysis["reasons"]}
    assert {"NEW_MERCHANT", "UNUSUAL_TIME", "UNUSUAL_CATEGORY"} <= codes
    assert _find(sample_rows, "Luxe Jewellers Dubai", 64500)[0].risk_level == "Critical"
    assert _find(sample_rows, "Amazon", 54999)[0].risk_score >= 61
    assert _find(sample_rows, "ATM Cash Withdrawal", 40000)[0].risk_score >= 61
    assert _find(sample_rows, "CryptoSwift Exchange", 25000)[0].risk_score >= 61
    burst = _find(sample_rows, "QuickPay Global", 4999)[0]
    assert burst.risk_score >= 81 and "BURST" in {r["code"] for r in burst.analysis["reasons"]}


def test_duplicate_charge_detected(sample_rows):
    swiggy = [r for r in _find(sample_rows, "Swiggy", 486) if r.ts.date().isoformat() == "2026-10-22"]
    assert len(swiggy) == 2
    first, second = sorted(swiggy, key=lambda r: r.ts)
    assert first.risk_score < 31
    assert "DUPLICATE" in {r["code"] for r in second.analysis["reasons"]} and second.risk_score >= 31


def test_subscription_price_jump_detected(sample_rows):
    jump = _find(sample_rows, "Netflix", 1799)[0]
    assert jump.risk_score >= 31 and "LARGE_AMOUNT" in {r["code"] for r in jump.analysis["reasons"]}


def test_normal_behaviour_is_mostly_quiet(sample_rows):
    manifest = json.loads((ROOT / "data" / "sample_anomaly_manifest.json").read_text())
    keys = {(m["date"], m["time"], round(m["amount"], 2)) for m in manifest}
    normal = [r for r in sample_rows if r.direction == "debit" and (r.ts.strftime("%Y-%m-%d"), r.ts.strftime("%H:%M"), round(r.amount, 2)) not in keys
              and r.ts >= datetime(2026, 1, 1) and not (datetime(2026, 2, 12) <= r.ts <= datetime(2026, 2, 16))]
    high = [r for r in normal if r.risk_score >= 61]
    assert len(high) / len(normal) < 0.03, [(r.merchant, r.amount, r.risk_score) for r in high]


def test_routine_recurring_bills_do_not_alert(sample_rows):
    late_rent = [r for r in sample_rows if r.merchant == "Sharma Properties" and r.ts >= datetime(2026, 4, 1)]
    assert late_rent and all(r.risk_score < 61 for r in late_rent)
    assert all(r.risk_score < 31 for r in sample_rows if r.merchant == "Netflix" and r.amount == 649 and r.ts >= datetime(2026, 5, 1))


def test_every_flagged_transaction_has_an_explanation(sample_rows):
    for r in sample_rows:
        if r.direction == "debit" and r.risk_score >= 61 and r.confidence >= 1:
            assert [x for x in r.analysis["reasons"] if x["code"] != "LEARNING"], r.merchant


def test_statuses(sample_rows):
    assert {r.status for r in sample_rows} <= {"clear", "needs_review"}
    assert all(r.status == "needs_review" for r in sample_rows if r.direction == "debit" and r.risk_score >= 61)
    assert all(r.status == "clear" for r in sample_rows if r.direction == "credit")


# --- individual statistical signals
def test_amount_signal_robust_z_and_repeat_amounts():
    p = trained_profile()
    assert sig.amount_signal(p, Txn(NOW, "Swiggy", 340, "Dining")).score == 0
    big = sig.amount_signal(p, Txn(NOW, "Swiggy", 6000, "Dining"))
    assert big.score > 0.8 and big.detail["ratio_to_typical"] > 10


def test_time_signal_percentile_window():
    p = trained_profile()
    assert sig.time_signal(p, Txn(NOW.replace(hour=13), "X", 100, "Dining", "UPI")).score == 0
    assert sig.time_signal(p, Txn(NOW.replace(hour=3), "X", 100, "Dining", "UPI")).score > 0.9
    # mandates legitimately run at night
    assert sig.time_signal(p, Txn(NOW.replace(hour=3), "X", 100, "Dining", "Auto-debit")).score == 0


def test_velocity_burst_and_duplicate():
    p = trained_profile()
    t0 = NOW
    for i in range(3):
        p.update(Txn(t0 + timedelta(minutes=i), "Odd Shop", 49 + i, "Other", "Card"), trusted=False)
    burst = sig.velocity_signal(p, Txn(t0 + timedelta(minutes=4), "Odd Shop", 4999, "Other", "Card"))
    assert burst.score > 0.4 and "BURST" in {r.code for r in burst.reasons}
    p2 = trained_profile()
    p2.update(Txn(NOW, "Swiggy", 486, "Dining", "UPI"))
    dup = sig.velocity_signal(p2, Txn(NOW + timedelta(minutes=3), "Swiggy", 486, "Dining", "UPI"))
    assert dup.score >= 0.9 and "DUPLICATE" in {r.code for r in dup.reasons}


def test_spending_spike_signal():
    p = trained_profile(150)
    t = Txn(datetime(2026, 5, 10, 14), "Amazon", 60000, "Shopping", "Card")
    s = sig.deviation_signal(p, t)
    assert s.score > 0.5 and {"SPEND_SPIKE", "WEEKLY_SPIKE"} & {r.code for r in s.reasons}


def test_new_location_signal():
    s = sig.deviation_signal(trained_profile(), Txn(NOW, "Swiggy", 300, "Dining", "UPI", "Lagos"))
    assert "NEW_LOCATION" in {r.code for r in s.reasons}


# --- ML layer
def test_isolation_forest_scores_outliers_higher():
    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(0, 1, size=(300, 4)), columns=list("abcd"))
    m = IsolationForestScorer(min_samples=50).fit(X)
    inliers = m.score(X.iloc[:20])
    outlier = m.score(pd.DataFrame([[9, 9, 9, 9]], columns=list("abcd")))
    assert outlier[0] > 0.9 and inliers.mean() < 0.3
    assert ((m.score(X) >= 0) & (m.score(X) <= 1)).all()


def test_isolation_forest_needs_enough_data():
    m = IsolationForestScorer(min_samples=60).fit(pd.DataFrame(np.zeros((10, 2)), columns=["a", "b"]))
    assert not m.fitted and (m.score(pd.DataFrame(np.zeros((3, 2)), columns=["a", "b"])) == 0).all()


def test_supervised_model_refuses_without_labels_and_trains_with_them():
    assert not SupervisedFraudModel.status(pd.Series([0, 0, 1]))["can_train"]
    rng = np.random.default_rng(1)
    X = pd.DataFrame(rng.normal(size=(80, 3)), columns=list("abc"))
    y = pd.Series((X["a"] > 0.5).astype(int))
    with pytest.raises(ValueError):
        SupervisedFraudModel().fit(X.iloc[:5], y.iloc[:5])
    model = SupervisedFraudModel().fit(X, y)
    assert model.predict_proba(X).shape == (80,) and model.metrics["average_precision"] > 0.6
