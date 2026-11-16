from datetime import datetime, timedelta

import pytest

from app import config
from app.detection.engine import RiskEngine, normalise_weights
from app.detection.profile import BehaviouralProfile, Txn
from app.domain import COMPONENTS, headline_for, risk_level


def trained_profile(n_days: int = 90) -> BehaviouralProfile:
    p = BehaviouralProfile()
    start = datetime(2026, 1, 1)
    for i in range(n_days):
        d = start + timedelta(days=i)
        p.update(Txn(d.replace(hour=13, minute=10 + i % 40), "Swiggy", 300 + (i % 5) * 40, "Dining", "UPI", "Bengaluru"))
        if i % 3 == 0:
            p.update(Txn(d.replace(hour=19, minute=5), "BigBasket", 900 + (i % 4) * 100, "Groceries", "UPI", "Bengaluru"))
        if i % 2 == 0:
            p.update(Txn(d.replace(hour=9, minute=20), "Uber", 150 + (i % 6) * 20, "Transport", "UPI", "Bengaluru"))
        if i % 7 == 0:
            p.update(Txn(d.replace(hour=16, minute=30), "Amazon", 1200 + (i % 3) * 300, "Shopping", "Card", "Online"))
    return p


NOW = datetime(2026, 4, 15, 13, 30)


def engine(**over):
    cfg = config.default_scoring()
    cfg.update(over)
    return RiskEngine(cfg)


@pytest.mark.parametrize("score,level", [(0, "Low"), (30, "Low"), (31, "Medium"), (60, "Medium"), (61, "High"), (80, "High"), (81, "Critical"), (100, "Critical")])
def test_level_boundaries(score, level):
    assert risk_level(score) == level


def test_headlines_never_claim_fraud():
    for lvl in ("Low", "Medium", "High", "Critical"):
        assert "fraud" not in headline_for(lvl).lower()
    assert "potentially suspicious" in headline_for("High").lower()


def test_default_weights_documented_values_and_normalise():
    w = normalise_weights(config.DEFAULT_SCORING["weights"])
    assert w == pytest.approx({"amount": .20, "merchant": .20, "category": .15, "time": .10, "velocity": .15, "deviation": .20})
    assert sum(normalise_weights({k: 3 for k in COMPONENTS}).values()) == pytest.approx(1)
    with pytest.raises(ValueError):
        normalise_weights({k: 0 for k in COMPONENTS})


def test_normal_transaction_scores_low():
    a = engine().assess(trained_profile(), Txn(NOW, "Swiggy", 340, "Dining", "UPI", "Bengaluru"))
    assert a.level == "Low" and a.score <= 15
    assert a.positives  # explains why it looks normal


def test_suspicious_transaction_scores_high_with_reasons():
    t = Txn(NOW.replace(hour=2, minute=47), "XYZ Store", 8999 * 3, "Electronics", "UPI", "Online")
    a = engine().assess(trained_profile(), t)
    assert a.score >= 61
    codes = {r.code for r in a.reasons}
    assert {"NEW_MERCHANT", "UNUSUAL_CATEGORY", "UNUSUAL_TIME", "LARGE_AMOUNT"} <= codes
    text = " ".join(r.text for r in a.reasons).lower()
    assert "first transaction with this merchant" in text and "outside your normal spending hours" in text
    assert "fraud" not in text


def test_score_is_bounded_and_contributions_sum_to_score():
    a = engine().assess(trained_profile(), Txn(NOW.replace(hour=3), "Ghost Co", 5_000_000, "Jewellery", "Card", "Dubai"))
    assert 0 <= a.score <= 100
    assert sum(a.contributions.values()) == pytest.approx(a.score - 0, abs=1.0) or a.score >= 100


def test_each_signal_is_between_0_and_1():
    a = engine().assess(trained_profile(), Txn(NOW, "Whatever", 77, "Dining", "UPI", "Goa"))
    for s in a.components.values():
        assert 0.0 <= s.score <= 1.0


def test_weights_are_configurable():
    t = Txn(NOW.replace(hour=2), "Brand New Shop", 330, "Dining", "UPI", "Bengaluru")  # only novelty + time fire
    base = engine().assess(trained_profile(), t)
    no_merchant = engine(weights={**config.DEFAULT_SCORING["weights"], "merchant": 0.0, "time": 0.0}).assess(trained_profile(), t)
    only_merchant = engine(weights={k: (1.0 if k == "merchant" else 0.0) for k in COMPONENTS}).assess(trained_profile(), t)
    assert base.score > no_merchant.score
    assert only_merchant.score > base.score
    assert no_merchant.contributions["merchant"] == 0


def test_curve_exponent_changes_score_monotonically():
    t = Txn(NOW.replace(hour=2), "Brand New Shop", 5000, "Electronics", "UPI", "Online")
    low = engine(curve_exponent=1.0, floors={}).assess(trained_profile(), t).score
    high = engine(curve_exponent=2.5, floors={}).assess(trained_profile(), t).score
    assert high > low


def test_cold_start_is_dampened_and_labelled_learning():
    p = BehaviouralProfile()
    for i in range(3):
        p.update(Txn(datetime(2026, 1, 1 + i, 12), "Swiggy", 300, "Dining", "UPI"))
    a = engine().assess(p, Txn(datetime(2026, 1, 5, 3), "Ghost Co", 90000, "Jewellery", "Card"))
    assert a.learning and a.score <= 40
    assert any(r.code == "LEARNING" for r in a.reasons)


def test_empty_profile_does_not_crash():
    a = engine().assess(BehaviouralProfile(), Txn(NOW, "First Ever", 100, "Other", "UPI"))
    assert 0 <= a.score <= 100


def test_credits_are_not_scored():
    a = engine().assess_credit()
    assert a.score == 0 and a.level == "Low"


def test_user_trust_and_watch_lists_change_merchant_signal():
    p = trained_profile()
    t = Txn(NOW, "Brand New Shop", 400, "Dining", "UPI", "Bengaluru")
    novel = engine().assess(p, t).components["merchant"].score
    p.merch_user_trusted.add("Brand New Shop")
    trusted = engine().assess(p, t).components["merchant"].score
    p2 = trained_profile()
    p2.merch_reported.add("Brand New Shop")
    watched = engine().assess(p2, t)
    assert novel == 1.0 and trusted == 0.0 and watched.components["merchant"].score == 1.0
    assert any(r.code == "WATCHED_MERCHANT" for r in watched.reasons)


def test_quarantined_transactions_do_not_pollute_baseline():
    p = trained_profile()
    n = p.n_debits
    p.update(Txn(NOW, "Ghost Co", 90000, "Jewellery", "Card"), trusted=False)
    assert p.n_debits == n and "Jewellery" not in p.cat_count
    assert p.merch_seen_all["Ghost Co"] == 1  # but remembered as seen
