"""V2: behavioural profile, individual signals, duplicate/velocity/spike detection, determinism, feedback learning."""
from datetime import datetime, timedelta

import pytest

from app import config
from app.detection import signals as sig
from app.detection.engine import RiskEngine, run_history
from app.detection.patterns import detect_patterns
from app.detection.profile import BehaviouralProfile, Txn
from test_risk_scoring import NOW, engine, trained_profile


# ------------------------------------------------------------- profile creation / update
def test_profile_creation_metrics():
    p = trained_profile()
    s = p.summary()
    assert s["ready"] and s["n_transactions"] == p.n_debits
    # spending
    assert s["median_amount"] > 0 and s["std_amount"] > 0 and s["mean_amount"] > 0 and s["p95_amount"] >= s["median_amount"]
    assert {c["category"] for c in s["categories"]} >= {"Dining", "Groceries", "Transport", "Shopping"}
    # temporal
    assert s["typical_hours"]["from"] <= 13 <= s["typical_hours"]["to"] and len(s["hour_histogram"]) == 24
    wd = s["weekday_pattern"]
    assert len(wd["counts"]) == 7 and sum(wd["counts"]) == p.n_debits and 0 <= wd["weekend_share_of_txns"] <= 1
    assert wd["weekday_avg_txn"] > 0
    # velocity
    assert s["velocity"]["txns_per_hour_max"] >= 1 and s["velocity"]["txns_per_day_mean"] > 0
    # merchant behaviour incl. time since first / last
    rec = {m["merchant"]: m for m in s["merchant_recency"]}
    assert rec["Swiggy"]["days_since_first"] > 80 and rec["Swiggy"]["days_since_last"] <= 1 and rec["Swiggy"]["average"] > 0
    # per-category period behaviour
    assert s["category_periods"]["Dining"]["avg_monthly"] > 0 and s["category_periods"]["Dining"]["avg_daily"] > 0
    assert s["daily_spend"]["p95"] >= s["daily_spend"]["median"]


def test_profile_update_changes_baseline_and_is_incremental():
    p = trained_profile()
    before = (p.n_debits, p.median_amount(), p.cat_count.get("Electronics", 0))
    p.update(Txn(NOW, "Gadget Hub", 9000, "Electronics", "UPI", "Online", description="x"), trusted=True)
    assert p.n_debits == before[0] + 1 and p.cat_count["Electronics"] == 1 and p.merch_trusted["Gadget Hub"] == 1
    assert p.summary()["p99_amount"] >= before[1]


def test_empty_profile_summary_is_safe():
    assert BehaviouralProfile().summary() == {"ready": False, "n_transactions": 0}


# ------------------------------------------------------------------ individual signals
def test_new_merchant_detection_vs_known():
    p = trained_profile()
    assert sig.merchant_signal(p, Txn(NOW, "Brand New Co", 300, "Dining")).score == 1.0
    assert sig.merchant_signal(p, Txn(NOW, "Swiggy", 300, "Dining")).score == 0.0


def test_amount_anomaly_uses_robust_stats_not_mean():
    p = trained_profile()
    # a single huge historical outlier must not blind the robust (median/MAD) detector
    p.update(Txn(NOW - timedelta(days=1), "Swiggy", 500000, "Dining", "UPI"), trusted=True)
    s = sig.amount_signal(p, Txn(NOW, "Swiggy", 8000, "Dining", "UPI"))
    assert s.score > 0.7 and s.detail["reference"] == "merchant"


def test_category_anomaly_rare_and_unseen():
    p = trained_profile()
    assert sig.category_signal(p, Txn(NOW, "X", 100, "Jewellery")).score == 1.0
    assert sig.category_signal(p, Txn(NOW, "Swiggy", 100, "Dining")).score < 0.1


def test_time_anomaly_edge_hours():
    p = trained_profile()
    assert sig.time_signal(p, Txn(NOW.replace(hour=3), "X", 10, "Dining", "UPI")).score > 0.9
    assert sig.time_signal(p, Txn(NOW.replace(hour=13), "X", 10, "Dining", "UPI")).score == 0
    assert sig.time_signal(p, Txn(NOW.replace(hour=3), "X", 10, "Dining", "UPI", has_time=False)).score == 0  # unknown time


def test_velocity_anomaly_many_in_short_window():
    p = trained_profile()
    for i in range(4):
        p.update(Txn(NOW + timedelta(minutes=i), f"Shop{i}", 500, "Shopping", "Card"), trusted=False)
    s = sig.velocity_signal(p, Txn(NOW + timedelta(minutes=5), "Shop9", 500, "Shopping", "Card"))
    assert s.score >= 0.5 and "BURST" in {r.code for r in s.reasons}


def test_duplicate_detection_uses_merchant_amount_time_category_description():
    p = trained_profile()
    p.update(Txn(NOW, "Swiggy", 486, "Dining", "UPI", description="UPI-SWIGGY-FOOD"), trusted=True)
    same = sig.velocity_signal(p, Txn(NOW + timedelta(minutes=3), "Swiggy", 486, "Dining", "UPI", description="UPI-SWIGGY-FOOD"))
    diff_desc = sig.velocity_signal(p, Txn(NOW + timedelta(minutes=3), "Swiggy", 486, "Dining", "UPI", description="REFUND ADJUSTMENT"))
    diff_cat = sig.velocity_signal(p, Txn(NOW + timedelta(minutes=3), "Swiggy", 486, "Groceries", "UPI", description="UPI-SWIGGY-FOOD"))
    far = sig.velocity_signal(p, Txn(NOW + timedelta(hours=30), "Swiggy", 486, "Dining", "UPI", description="UPI-SWIGGY-FOOD"))
    other_amt = sig.velocity_signal(p, Txn(NOW + timedelta(minutes=3), "Swiggy", 900, "Dining", "UPI", description="UPI-SWIGGY-FOOD"))
    assert same.detail["duplicate"] >= 0.9 and "DUPLICATE" in {r.code for r in same.reasons}
    assert 0.5 < diff_desc.detail["duplicate"] < same.detail["duplicate"]
    assert diff_cat.detail["duplicate"] < same.detail["duplicate"]
    assert far.detail["duplicate"] == 0 and other_amt.detail["duplicate"] == 0


def test_spending_spike_signals():
    p = trained_profile(150)
    day = datetime(2026, 5, 10, 14)
    for i in range(3):
        p.update(Txn(day + timedelta(minutes=10 * i), "Amazon", 9000, "Shopping", "Card", "Online"), trusted=False)
    s = sig.deviation_signal(p, Txn(day + timedelta(minutes=45), "Flipkart", 9000, "Shopping", "Card", "Online"))
    codes = {r.code for r in s.reasons}
    assert s.score > 0.5 and codes & {"DAILY_SPEND_SPIKE", "CATEGORY_DAILY_SPIKE", "SPEND_SPIKE", "WEEKLY_SPIKE"}
    assert {"daily_spend_24h", "merchant_month", "similar_to_reported"} <= set(s.detail)


# -------------------------------------------------------------- risk scoring
def test_risk_score_is_deterministic_for_same_state():
    t = Txn(NOW.replace(hour=2), "Ghost Co", 12345, "Electronics", "UPI", "Online")
    a = [engine().assess(trained_profile(), t) for _ in range(3)]
    assert len({x.score for x in a}) == 1 and a[0].to_dict(engine().weights) == a[1].to_dict(engine().weights)


def test_factor_points_sum_to_the_score_within_rounding():
    t = Txn(NOW.replace(hour=2), "Ghost Co", 12345, "Electronics", "UPI", "Online")
    a = engine().assess(trained_profile(), t)
    d = a.to_dict(engine().weights)
    assert abs(sum(f["points"] for f in d["factors"]) - a.score) <= 3
    assert [f["key"] for f in d["factors"]] == ["amount", "merchant", "category", "time", "velocity", "deviation"]


def test_run_history_is_chronological_and_reproducible():
    class R:  # minimal row
        def __init__(self, i, ts, m, amt, cat):
            self.id, self.ts, self.direction, self.merchant, self.amount, self.category = i, ts, "debit", m, amt, cat
            self.txn_type, self.location, self.has_time, self.feedback, self.status, self.description = "UPI", "Bengaluru", True, None, "clear", ""
    rows = [R(i, datetime(2026, 1, 1) + timedelta(hours=7 * i), "Swiggy" if i % 2 else "Uber", 300 + i, "Dining") for i in range(80)]
    rows.append(R(999, datetime(2026, 1, 1) + timedelta(days=40), "Ghost Co", 50000, "Jewellery"))
    e = engine()
    _, a1 = run_history(e, rows)
    _, a2 = run_history(e, rows)
    assert {k: v.score for k, v in a1.items()} == {k: v.score for k, v in a2.items()}
    assert a1[999].score > a1[40].score


# ------------------------------------------------------- feedback loop (engine level)
def _reported_profile():
    p = trained_profile()
    p.update(Txn(NOW - timedelta(days=2), "Luxe Dubai", 60000, "Jewellery", "Card", "Dubai"), trusted=False, reported=True)
    return p


def test_reported_transaction_is_preserved_and_raises_similar_risk():
    p = _reported_profile()
    assert p.reported_examples and p.reported_examples[0]["merchant"] == "Luxe Dubai"
    similar = Txn(NOW, "Other Boutique", 55000, "Jewellery", "Card", "Dubai")
    unrelated = Txn(NOW, "Other Boutique", 55000, "Jewellery", "Card", "Bengaluru")
    s = sig.deviation_signal(p, similar)
    assert s.detail["similar_to_reported"] >= 0.8 and "SIMILAR_TO_REPORTED" in {r.code for r in s.reasons}
    assert sig.deviation_signal(p, unrelated).detail["similar_to_reported"] < s.detail["similar_to_reported"]
    # a modest transaction so no other signal saturates: same category/hour, similar amount, different place
    mild = trained_profile()
    mild.update(Txn(NOW - timedelta(days=2), "Luxe Dubai", 4000, "Jewellery", "Card", "Dubai"), trusted=False, reported=True)
    local = Txn(NOW, "Other Boutique", 3500, "Jewellery", "Card", "Bengaluru")
    assert sig.deviation_signal(mild, local).detail["similar_to_reported"] >= 0.6
    base = engine().assess(trained_profile(), local).score
    assert engine().assess(mild, local).score > base  # learned from "I don't recognise this"


def test_confirmed_transaction_lowers_future_risk():
    p = trained_profile()
    t = Txn(NOW.replace(hour=2), "Gadget Hub", 9000, "Electronics", "UPI", "Online")
    first = engine().assess(p, t).score
    p.update(t, trusted=True, user_verified=True)
    again = engine().assess(p, Txn(NOW.replace(hour=14) + timedelta(days=1), "Gadget Hub", 9100, "Electronics", "UPI", "Online")).score
    assert again < first - 15
    assert p.n_verified == 1


# ----------------------------------------------------------------- pattern detection
def test_rapid_transactions_pattern_from_the_spec_example():
    p = trained_profile()
    day = datetime(2026, 4, 20)
    seq = [(10, 2, 7500), (10, 5, 8200), (10, 7, 6900), (10, 9, 9100)]
    alerts = []
    for i, (h, m, amt) in enumerate(seq):
        t = Txn(day.replace(hour=h, minute=m), f"Shop {i}", amt, "Shopping", "Card", "Online", id=1000 + i)
        alerts = detect_patterns(p, t)
        p.update(t, trusted=False)
    rapid = [a for a in alerts if a.pattern == "RAPID_TRANSACTIONS"]
    assert rapid and rapid[0].level in ("High", "Critical") and rapid[0].metrics["count"] == 4
    assert rapid[0].metrics["total"] == pytest.approx(31700) and len(rapid[0].txn_ids) == 4


def test_new_merchant_burst_and_category_shift_and_duplicates():
    p = trained_profile(150)
    base = datetime(2026, 6, 1, 12)
    out = []
    for i, m in enumerate(["Alpha Mart", "Beta Store", "Gamma Shop", "Delta Hub"]):
        t = Txn(base + timedelta(minutes=30 * i), m, 1500, "Shopping", "Card", "Online", id=2000 + i)
        out = detect_patterns(p, t)
        p.update(t, trusted=False)
    assert "NEW_MERCHANT_BURST" in {a.pattern for a in out}
    p2 = trained_profile(150)
    p2.update(Txn(base, "Swiggy", 486, "Dining", "UPI", id=1), trusted=True)
    d = detect_patterns(p2, Txn(base + timedelta(minutes=3), "Swiggy", 486, "Dining", "UPI", id=2))
    assert "DUPLICATE_CHARGES" in {a.pattern for a in d}
    p3 = trained_profile(150)
    for i in range(3):
        t = Txn(base + timedelta(hours=i * 5), f"Shop{i}", 6000, "Shopping", "Card", "Online", id=3000 + i)
        shift = detect_patterns(p3, t)
        p3.update(t, trusted=False)
    assert {a.pattern for a in shift} & {"CATEGORY_SHIFT", "SPENDING_BURST"}


def test_patterns_do_not_fire_for_normal_behaviour_or_untrained_baseline():
    p = trained_profile()
    assert detect_patterns(p, Txn(NOW, "Swiggy", 340, "Dining", "UPI", id=5)) == []
    assert detect_patterns(BehaviouralProfile(), Txn(NOW, "X", 99999, "Other", "UPI")) == []
