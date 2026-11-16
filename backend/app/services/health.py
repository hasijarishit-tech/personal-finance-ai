"""Personal financial health (0-100). Deliberately separate from fraud/transaction risk.

    Fraud risk       = "is this transaction/activity unusual or potentially unsafe?"
    Financial health = "is my overall spending and cash-flow behaviour sustainable?"

Computed from the most recent complete months (up to 3) so a half-finished month doesn't distort it.
Component scores (0-100) and weights are returned so the number is fully explainable.
"""
from __future__ import annotations

import calendar
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from ..utils import clip

WEIGHTS = {"savings": 0.30, "cash_flow": 0.15, "volatility": 0.20, "recurring": 0.15, "unusual": 0.20}


def _label(score: float) -> str:
    return "Excellent" if score >= 80 else "Good" if score >= 65 else "Fair" if score >= 45 else "Needs attention"


def financial_health(df: pd.DataFrame, recurring: List[Dict[str, Any]], ref_month: Optional[str] = None) -> Dict[str, Any]:
    if df.empty:
        return {"ready": False}
    d = df.copy()
    d["month"] = d["ts"].dt.strftime("%Y-%m")
    months = sorted(d["month"].unique())
    ref = ref_month if ref_month in months else months[-1]
    end = d["ts"].max()
    ref_partial = ref == end.strftime("%Y-%m") and end.day < calendar.monthrange(end.year, end.month)[1]
    complete = [m for m in months if m <= ref and not (m == ref and ref_partial) and (d[d["month"] == m]["ts"].dt.day.max() >= 20 or m != months[0])]
    window = complete[-3:] if complete else [ref]

    debits = d[d["direction"] == "debit"]
    credits = d[(d["direction"] == "credit") & (d["category"] != "Refund")]
    w_spend = debits[debits["month"].isin(window)].groupby("month")["amount"].sum()
    w_income = credits[credits["month"].isin(window)].groupby("month")["amount"].sum()
    spend_avg = float(w_spend.mean()) if len(w_spend) else 0.0
    income_avg = float(w_income.mean()) if len(w_income) else 0.0
    net_avg = income_avg - spend_avg
    savings_rate = (net_avg / income_avg) if income_avg > 0 else None

    # --- component scores
    s_sav = 50.0 if savings_rate is None else clip(savings_rate / 0.20) * 100  # >=20% saved -> 100
    pos = [(float(w_income.get(m, 0.0)) - float(w_spend.get(m, 0.0))) >= 0 for m in window]
    s_cash = 100.0 * (sum(pos) / len(pos)) if pos else 50.0
    hist = debits[debits["month"] <= window[-1]].groupby("month")["amount"].sum().tail(6)
    cv = float(hist.std() / hist.mean()) if len(hist) >= 3 and hist.mean() > 0 else 0.0
    s_vol = clip(1 - (cv - 0.10) / 0.40) * 100  # CV<=0.10 -> 100, >=0.50 -> 0
    rec_monthly = sum(r["annual_cost"] / 12 for r in recurring if r["active"])
    rec_ratio = (rec_monthly / income_avg) if income_avg > 0 else None
    s_rec = 50.0 if rec_ratio is None else clip(1 - (rec_ratio - 0.40) / 0.40) * 100  # <=40% of income -> 100, >=80% -> 0
    ref_debits = debits[debits["month"] == ref]
    unusual = ref_debits[(ref_debits["risk_score"] >= 61) & (ref_debits["status"] != "verified")]
    unusual_share = float(unusual["amount"].sum() / ref_debits["amount"].sum()) if len(ref_debits) and ref_debits["amount"].sum() > 0 else 0.0
    s_unu = clip(1 - unusual_share / 0.15) * 100  # no unusual spend -> 100, >=15% of spend -> 0

    comps = {"savings": s_sav, "cash_flow": s_cash, "volatility": s_vol, "recurring": s_rec, "unusual": s_unu}
    score = float(sum(WEIGHTS[k] * v for k, v in comps.items()))
    # Financial risk is the inverse view, emphasising the things that can hurt
    risk = round(100 - score)
    return {
        "ready": True, "score": round(score), "label": _label(score), "basis_months": window, "ref_month": ref,
        "income": round(income_avg, 2), "expenses": round(spend_avg, 2), "net_cash_flow": round(net_avg, 2),
        "savings_rate": None if savings_rate is None else round(savings_rate, 4),
        "spending_volatility": round(cv, 3), "recurring_monthly": round(rec_monthly, 2),
        "recurring_share_of_income": None if rec_ratio is None else round(rec_ratio, 3),
        "unusual_spending": round(float(unusual["amount"].sum()), 2), "unusual_share": round(unusual_share, 4),
        "financial_risk": risk,
        "components": [
            {"key": k, "label": lbl, "score": round(comps[k]), "weight": WEIGHTS[k], "detail": det}
            for k, lbl, det in [
                ("savings", "Savings rate", "n/a" if savings_rate is None else f"{savings_rate * 100:.0f}% of income saved (target 20%+)"),
                ("cash_flow", "Cash-flow consistency", f"{sum(pos)} of {len(pos)} recent months positive"),
                ("volatility", "Spending stability", f"month-to-month variation {cv * 100:.0f}% (lower is steadier)"),
                ("recurring", "Recurring-expense burden", "n/a" if rec_ratio is None else f"{rec_ratio * 100:.0f}% of income goes to recurring payments"),
                ("unusual", "Unusual spending", f"{unusual_share * 100:.1f}% of {ref} spend is flagged and unconfirmed"),
            ]
        ],
        "note": "Separate from fraud risk. Based on the last complete months so a half-finished month does not distort it.",
    }
