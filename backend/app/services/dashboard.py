"""Dashboard aggregates (pandas). Reads stored transactions + risk assessments."""
from __future__ import annotations

import calendar
from collections import Counter
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..db.models import Transaction
from ..utils import clip
from .alert_engine import open_pattern_alerts
from .health import financial_health
from .serializers import txn_to_dict

REASON_LABELS = {
    "NEW_MERCHANT": "New or unfamiliar merchant",
    "LARGE_AMOUNT": "Unusually large amount",
    "UNUSUAL_CATEGORY": "Unusual spending category",
    "UNUSUAL_TIME": "Outside normal spending hours",
    "BURST": "Burst of transactions",
    "DUPLICATE": "Possible duplicate charge",
    "DAILY_SPIKE": "Too many transactions in a day",
    "SPEND_SPIKE": "Monthly spending above usual pace",
    "WEEKLY_SPIKE": "Weekly spending spike",
    "CATEGORY_SPIKE": "Category spending above normal",
    "CATEGORY_DAILY_SPIKE": "Heavy category spending in 24h",
    "MERCHANT_CONCENTRATION": "Unusual merchant concentration",
    "NEW_LOCATION": "Unfamiliar location",
    "WATCHED_MERCHANT": "Merchant you previously didn't recognise",
    "ML_OUTLIER": "Statistical outlier (ML)",
}


def delta_pct(cur: float, prev: Optional[float]) -> Optional[float]:
    return ((cur - prev) / prev * 100) if prev else None


def _month_key(ts: pd.Timestamp) -> str:
    return f"{ts.year:04d}-{ts.month:02d}"


def recurring_payments(debits: pd.DataFrame, data_end: pd.Timestamp) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if debits.empty:
        return out
    # Fixed-schedule payments (merchant-level); P2P transfers are excluded.
    discretionary = {"Transfers", "Dining", "Groceries", "Shopping", "Transport", "Entertainment", "Cash Withdrawal", "Travel", "Electronics", "Jewellery"}
    for merchant, g in debits[~debits["category"].isin(discretionary)].groupby("merchant"):
        if len(g) < 3:
            continue
        g = g.sort_values("ts")
        days = g["ts"].dt.normalize().diff().dt.days.dropna().values.astype(float)
        if len(days) < 2:
            continue
        med = float(np.median(days))
        spread = float(np.median(np.abs(days - med)))
        if 26 <= med <= 35 and spread <= 4 and len(g) >= 4:
            cadence, per_year = "Monthly", 12
        elif 6 <= med <= 8 and spread <= 1 and len(g) >= 4:
            cadence, per_year = "Weekly", 52
        elif 84 <= med <= 100 and spread <= 6:
            cadence, per_year = "Quarterly", 4
        else:
            continue
        amounts = g["amount"].values
        base_amts = amounts[:-1] if len(amounts) >= 4 else amounts  # judge regularity before the latest charge
        cv = float(np.std(base_amts) / np.mean(base_amts)) if np.mean(base_amts) else 0
        if cv > 0.4:
            continue
        last = g.iloc[-1]
        prev_typ = float(np.median(amounts[:-1]))
        prev_cv = float(np.std(amounts[:-1]) / np.mean(amounts[:-1])) if len(amounts) > 2 and np.mean(amounts[:-1]) else 1.0
        change = (float(last["amount"]) - prev_typ) / prev_typ if prev_typ and prev_cv < 0.08 else 0.0
        next_due = last["ts"].normalize() + pd.Timedelta(days=med)
        active = (data_end - last["ts"]).days <= med * 1.6
        out.append({
            "merchant": merchant, "category": last["category"], "cadence": cadence,
            "amount": round(float(np.median(amounts[-3:])), 2), "last_amount": round(float(last["amount"]), 2),
            "last_date": last["ts"].date().isoformat(), "next_expected": next_due.date().isoformat(),
            "occurrences": int(len(g)), "annual_cost": round(float(np.median(amounts[-3:])) * per_year, 2),
            "price_change_pct": round(change * 100, 1) if abs(change) >= 0.15 else None, "active": bool(active),
        })
    out.sort(key=lambda r: -r["annual_cost"])
    return out


def behaviour_changes(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Compare the last 30 days with the preceding 90 days across a few behavioural dimensions."""
    d = df[df["direction"] == "debit"]
    if d.empty:
        return []
    end = d["ts"].max()
    recent = d[d["ts"] > end - pd.Timedelta(days=30)]
    base = d[(d["ts"] <= end - pd.Timedelta(days=30)) & (d["ts"] > end - pd.Timedelta(days=120))]
    if len(base) < 30 or len(recent) < 5:
        return []
    out: List[Dict[str, Any]] = []

    def add(key: str, label: str, cur: float, ref: float, unit: str, hi_is_bad: bool = True, note: str = "") -> None:
        chg = ((cur - ref) / ref * 100) if ref else None
        out.append({"key": key, "label": label, "current": round(float(cur), 2), "baseline": round(float(ref), 2), "unit": unit,
                    "change_pct": None if chg is None else round(chg, 1), "note": note,
                    "notable": chg is not None and abs(chg) >= 25})

    add("txn_per_week", "Transactions per week", len(recent) / (30 / 7), len(base) / (90 / 7), "count")
    add("median_amount", "Typical transaction", float(recent["amount"].median()), float(base["amount"].median()), "inr")
    add("spend_per_day", "Spending per day", float(recent["amount"].sum()) / 30, float(base["amount"].sum()) / 90, "inr")
    we = lambda x: float((x["ts"].dt.weekday >= 5).mean()) * 100
    add("weekend_share", "Weekend share of transactions", we(recent), we(base), "pct")
    timed_r, timed_b = recent[recent["has_time"]], base[base["has_time"]]
    if len(timed_r) >= 5 and len(timed_b) >= 20:
        late = lambda x: float(((x["ts"].dt.hour >= 22) | (x["ts"].dt.hour < 5)).mean()) * 100
        add("late_night", "Late-night transactions (10pm-5am)", late(timed_r), late(timed_b), "pct")
    first_seen = d.groupby("merchant")["ts"].min()
    new_recent = int((first_seen > end - pd.Timedelta(days=30)).sum())
    new_base = int(((first_seen <= end - pd.Timedelta(days=30)) & (first_seen > end - pd.Timedelta(days=120))).sum()) / 3
    add("new_merchants", "New merchants per 30 days", new_recent, new_base, "count")
    return out


def build_dashboard(session: Session, month: Optional[str] = None, user_id: str = config.DEFAULT_USER) -> Dict[str, Any]:
    df = repo.transactions_df(session, user_id)
    if df.empty:
        return {"empty": True}
    df["month"] = df["ts"].apply(_month_key)
    months = sorted(df["month"].unique())
    ref = month if month in months else months[-1]
    data_end = df["ts"].max()
    ref_df = df[df["month"] == ref]
    ref_debits = ref_df[ref_df["direction"] == "debit"]
    ref_credits = ref_df[(ref_df["direction"] == "credit") & (ref_df["category"] != "Refund")]
    year, mon = int(ref[:4]), int(ref[5:])
    days_in_month = calendar.monthrange(year, mon)[1]
    last_day = int(ref_df["ts"].max().day)
    partial = ref == _month_key(data_end) and last_day < days_in_month

    prev_idx = months.index(ref) - 1
    prev = months[prev_idx] if prev_idx >= 0 else None
    prev_df = df[(df["month"] == prev) & (df["direction"] == "debit")] if prev else df.iloc[0:0]
    prev_same_period = prev_df[prev_df["ts"].dt.day <= last_day] if partial else prev_df
    prev_income = df[(df["month"] == prev) & (df["direction"] == "credit") & (df["category"] != "Refund")]["amount"].sum() if prev else 0.0

    spend = float(ref_debits["amount"].sum())
    income = float(ref_credits["amount"].sum())
    flagged = ref_debits[ref_debits["risk_score"] >= 31]
    suspicious = ref_debits[ref_debits["risk_score"] >= 61]
    unresolved = suspicious[suspicious["status"].isin(["needs_review", "review_later"])]

    # ---- overall financial risk score (documented in docs/METHODOLOGY.md)
    exposure_pts = 0.0
    for _, r in ref_debits.iterrows():
        if r["status"] in ("needs_review", "review_later"):
            exposure_pts += 15 if r["risk_score"] >= 81 else 8 if r["risk_score"] >= 61 else 2 if r["risk_score"] >= 31 else 0
        elif r["status"] == "reported":
            exposure_pts += 10
    exposure = min(100.0, exposure_pts)
    ratio = spend / income if income > 0 else None
    cash_stress = 50.0 if ratio is None else clip((ratio - 0.6) / 0.5, 0, 1) * 100
    past = df[(df["direction"] == "debit") & (df["month"] < ref)]
    pm = past.groupby("month")["amount"].sum()
    if len(pm) >= 2:
        base = float(pm.tail(6).mean())
        pace = (spend / (last_day / days_in_month)) if partial else spend
        volatility = clip((pace / base - 1.1) / 0.9, 0, 1) * 100 if base else 0.0
    else:
        volatility = 0.0
    overall = round(0.5 * exposure + 0.3 * cash_stress + 0.2 * volatility)
    risk_label = "Low" if overall <= 30 else "Moderate" if overall <= 60 else "Elevated" if overall <= 80 else "High"

    overview = {
        "month": ref, "month_label": pd.Timestamp(year=year, month=mon, day=1).strftime("%B %Y"), "partial": partial,
        "data_through": data_end.date().isoformat(),
        "spending": round(spend, 2),
        "spending_prev": round(float(prev_same_period["amount"].sum()), 2) if prev else None,
        "income": round(income, 2), "income_prev": round(float(prev_income), 2) if prev else None,
        "net_cash_flow": round(income - spend, 2),
        "avg_transaction": round(float(ref_debits["amount"].mean()), 2) if len(ref_debits) else 0.0,
        "transaction_count": int(len(ref_df)),
        "debit_count": int(len(ref_debits)),
        "suspicious_count": int(len(suspicious)),
        "unresolved_count": int(len(unresolved)),
        "risk_score": overall, "risk_label": risk_label,
        "risk_breakdown": {"alert_exposure": round(exposure), "cash_flow_pressure": round(cash_stress), "spending_volatility": round(volatility)},
    }

    # ---- spending
    cat = ref_debits.groupby("category")["amount"].sum().sort_values(ascending=False)
    prev_cat = prev_same_period.groupby("category")["amount"].sum() if prev else pd.Series(dtype=float)
    by_category = [
        {"category": c, "amount": round(float(a), 2), "share": round(float(a) / spend, 4) if spend else 0,
         "prev_amount": round(float(prev_cat.get(c, 0.0)), 2)} for c, a in cat.items()
    ]
    daily = ref_debits.groupby(ref_debits["ts"].dt.day)["amount"].sum()
    over_time = [{"day": d, "amount": round(float(daily.get(d, 0.0)), 2)} for d in range(1, (last_day if partial else days_in_month) + 1)]
    all_debits = df[df["direction"] == "debit"]
    monthly = []
    for m in months:
        md = all_debits[all_debits["month"] == m]
        mc = df[(df["month"] == m) & (df["direction"] == "credit") & (df["category"] != "Refund")]
        monthly.append({"month": m, "spending": round(float(md["amount"].sum()), 2), "income": round(float(mc["amount"].sum()), 2),
                        "flagged": int((md["risk_score"] >= 31).sum())})
    top = ref_debits.groupby("merchant").agg(amount=("amount", "sum"), count=("amount", "size")).sort_values("amount", ascending=False).head(8)
    top_merchants = [{"merchant": m, "amount": round(float(r.amount), 2), "count": int(r["count"])} for m, r in top.iterrows()]
    largest_ids = ref_debits.sort_values("amount", ascending=False).head(6)["id"].tolist()
    by_id = {t.id: t for t in repo.all_transactions(session, user_id)}
    largest = [txn_to_dict(by_id[i]) for i in largest_ids]
    recurring = recurring_payments(all_debits, data_end)

    # ---- fraud / anomaly
    lvl = ref_debits["risk_level"].value_counts()
    fraud_trend = []
    weekly = all_debits.copy()
    weekly["week"] = weekly["ts"].dt.to_period("W-SUN").apply(lambda p: p.start_time.date().isoformat())
    for wk, g in weekly.groupby("week"):
        fraud_trend.append({"period": wk, "avg_risk": round(float(g["risk_score"].mean()), 1),
                            "max_risk": int(g["risk_score"].max()), "flagged": int((g["risk_score"] >= 31).sum())})
    reason_counter: Counter = Counter()
    for t in by_id.values():
        if t.direction != "debit" or t.ts.strftime("%Y-%m") != ref or (t.risk_score or 0) < 31:
            continue
        for r in (t.analysis or {}).get("reasons", []):
            if r["code"] in REASON_LABELS:
                reason_counter[r["code"]] += 1
    top_reasons = [{"code": c, "label": REASON_LABELS[c], "count": n} for c, n in reason_counter.most_common(8)]
    fraud = {
        "flagged": int(len(flagged)),
        "critical": int(lvl.get("Critical", 0)), "high": int(lvl.get("High", 0)),
        "medium": int(lvl.get("Medium", 0)), "low": int(lvl.get("Low", 0)),
        "open_alerts": int(len(unresolved)),
        "open_pattern_alerts": len(open_pattern_alerts(session, user_id)),
        "trend_weekly": fraud_trend[-26:], "top_reasons": top_reasons,
        "monthly": [{"month": m["month"], "flagged": m["flagged"]} for m in monthly],
    }
    # ---- financial health + "what changed"
    health = financial_health(df.drop(columns=["month"]) if "month" in df.columns else df, recurring, ref)
    cat_changes = sorted(
        [{"category": c["category"], "amount": c["amount"], "prev_amount": c["prev_amount"], "delta": round(c["amount"] - c["prev_amount"], 2)}
         for c in by_category], key=lambda x: -abs(x["delta"]))[:6]
    for c in cat_changes:
        pa = c["prev_amount"]
        c["change_pct"] = round((c["amount"] - pa) / pa * 100, 1) if pa else None
    changes = {
        "spending": {"current": overview["spending"], "previous": overview["spending_prev"],
                     "change_pct": round(spendchg, 1) if (spendchg := delta_pct(overview["spending"], overview["spending_prev"])) is not None else None,
                     "comparison": "same days last month" if partial else "last month"},
        "categories": cat_changes,
        "behaviour": behaviour_changes(df),
    }
    return {
        "empty": False, "months": months, "overview": overview, "health": health, "changes": changes,
        "spending": {"by_category": by_category, "over_time": over_time, "monthly": monthly, "top_merchants": top_merchants,
                     "largest": largest, "recurring": recurring},
        "fraud": fraud,
    }
