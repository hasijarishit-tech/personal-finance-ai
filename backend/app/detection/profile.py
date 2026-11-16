"""The personal behavioural baseline.

``BehaviouralProfile`` is an *incremental* model of one user's normal behaviour.
It is updated one transaction at a time, in chronological order, so exactly the
same code path serves batch (CSV) scoring and real-time (streamed) scoring, and
a transaction is always judged against what was known *before* it happened
(no look-ahead).

Anomalous transactions are *quarantined*: they are remembered (so we know the
merchant has been seen, and so velocity checks see them) but do not pollute the
"normal" statistics unless the user confirms them with "This was me".
"""
from __future__ import annotations

import bisect
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Payment channels that legitimately happen at any hour (mandates, standing instructions)
NON_INTERACTIVE_TYPES = {"Auto-debit", "Transfer", "Cheque"}


@dataclass
class Txn:
    """Minimal view of a debit used by the behavioural engine."""

    ts: datetime
    merchant: str
    amount: float
    category: str
    txn_type: str = "Other"
    location: Optional[str] = None
    has_time: bool = True

    @property
    def month_key(self) -> str:
        return f"{self.ts.year:04d}-{self.ts.month:02d}"


class BehaviouralProfile:
    def __init__(self) -> None:
        self.n_debits = 0
        self.first_ts: Optional[datetime] = None
        self.last_ts: Optional[datetime] = None

        # amounts
        self.amounts: List[float] = []
        self.ln_amounts: List[float] = []
        self.cat_amounts: Dict[str, List[float]] = defaultdict(list)
        self.merch_amounts: Dict[str, List[float]] = defaultdict(list)

        # categories / merchants
        self.cat_count: Counter = Counter()
        self.cat_months: Dict[str, set] = defaultdict(set)
        self.cat_daily: Dict[str, Dict[Any, float]] = defaultdict(lambda: defaultdict(float))
        self.merch_trusted: Counter = Counter()
        self.merch_seen_all: Counter = Counter()
        self.merch_first_ts: Dict[str, datetime] = {}
        self.merch_last_ts: Dict[str, datetime] = {}
        self.merch_user_trusted: set = set()
        self.merch_reported: set = set()

        # time of day (interactive payments only)
        self.hour_counts = np.zeros(24)
        self.n_timed = 0

        # location
        self.loc_counts: Counter = Counter()
        self.n_located = 0

        # velocity
        self.recent: List[Tuple[datetime, str, float, str]] = []  # (ts, merchant, amount, category) all debits, last 48h
        self.burst_hist: List[int] = []
        self.daily_counts: Counter = Counter()

        # spending pace
        self.month_txns: Dict[str, List[Tuple[int, float, str, str]]] = defaultdict(list)  # (day, amt, cat, merchant)
        self.trusted_ts: List[datetime] = []
        self.trusted_amt: List[float] = []
        self.trusted_cum: List[float] = [0.0]  # prefix sums for 7-day window

    # ----------------------------------------------------------------- update
    def burst_count(self, ts: datetime, minutes: int = 30) -> int:
        cutoff = ts - timedelta(minutes=minutes)
        return sum(1 for r in self.recent if cutoff <= r[0] <= ts)

    def update(self, t: Txn, trusted: bool = True, user_verified: bool = False, reported: bool = False) -> None:
        """Fold one *debit* into the profile. ``trusted=False`` quarantines it."""
        burst = self.burst_count(t.ts)
        self.recent.append((t.ts, t.merchant, t.amount, t.category))
        cutoff = t.ts - timedelta(hours=48)
        if self.recent and self.recent[0][0] < cutoff:
            self.recent = [r for r in self.recent if r[0] >= cutoff]

        self.merch_seen_all[t.merchant] += 1
        self.merch_first_ts.setdefault(t.merchant, t.ts)
        self.merch_last_ts[t.merchant] = t.ts
        self.first_ts = self.first_ts or t.ts
        self.last_ts = t.ts

        if reported:
            self.merch_reported.add(t.merchant)
            return
        if user_verified:
            self.merch_user_trusted.add(t.merchant)
            self.merch_reported.discard(t.merchant)
            trusted = True
        if not trusted:
            return

        self.n_debits += 1
        la = float(np.log(max(t.amount, 1.0)))
        self.amounts.append(t.amount)
        self.ln_amounts.append(la)
        self.cat_amounts[t.category].append(t.amount)
        self.merch_amounts[t.merchant].append(t.amount)
        self.cat_count[t.category] += 1
        self.cat_months[t.category].add(t.month_key)
        self.cat_daily[t.category][t.ts.date()] += t.amount
        self.merch_trusted[t.merchant] += 1
        self.burst_hist.append(burst)
        self.daily_counts[t.ts.date()] += 1
        if t.has_time and t.txn_type not in NON_INTERACTIVE_TYPES:
            self.hour_counts[t.ts.hour] += 1
            self.n_timed += 1
        if t.location:
            self.loc_counts[t.location] += 1
            self.n_located += 1
        self.month_txns[t.month_key].append((t.ts.day, t.amount, t.category, t.merchant))
        self.trusted_ts.append(t.ts)
        self.trusted_amt.append(t.amount)
        self.trusted_cum.append(self.trusted_cum[-1] + t.amount)

    # ---------------------------------------------------------------- helpers
    def median_amount(self) -> float:
        return float(np.median(self.amounts)) if self.amounts else 0.0

    def span_days(self) -> float:
        if not self.first_ts or not self.last_ts:
            return 0.0
        return max((self.last_ts - self.first_ts).total_seconds() / 86400.0, 0.0)

    def spend_in_window(self, end: datetime, days: int = 7) -> float:
        """Trusted spend in (end - days, end]."""
        lo = bisect.bisect_right(self.trusted_ts, end - timedelta(days=days))
        hi = bisect.bisect_right(self.trusted_ts, end)
        return self.trusted_cum[hi] - self.trusted_cum[lo]

    def month_total_to_day(self, month_key: str, day: int) -> float:
        return float(sum(a for d, a, _c, _m in self.month_txns.get(month_key, []) if d <= day))

    def prior_months(self, month_key: str, min_txns: int = 10) -> List[str]:
        return [m for m, rows in self.month_txns.items() if m < month_key and len(rows) >= min_txns]

    def typical_hours(self) -> Optional[Tuple[int, int]]:
        if self.n_timed < 20:
            return None
        cum = np.cumsum(self.hour_counts) / self.hour_counts.sum()
        lo = int(np.searchsorted(cum, 0.03))
        hi = int(np.searchsorted(cum, 0.97))
        return lo, min(hi, 23)

    # ---------------------------------------------------------------- summary
    def summary(self) -> Dict[str, Any]:
        """JSON-friendly description of the baseline (for the Profile page)."""
        if not self.amounts:
            return {"ready": False, "n_transactions": 0}
        arr = np.array(self.amounts)
        total = float(arr.sum())
        med = float(np.median(arr))
        mad = float(np.median(np.abs(arr - med)))
        months = sorted(self.month_txns)
        monthly_totals = {m: float(sum(a for _d, a, _c, _x in rows)) for m, rows in self.month_txns.items()}
        full_months = [m for m in months if len(self.month_txns[m]) >= 10]
        monthly_vals = [monthly_totals[m] for m in full_months] or list(monthly_totals.values())
        days_active = max(len(self.daily_counts), 1)
        cats = []
        for cat, n in self.cat_count.most_common(12):
            a = np.array(self.cat_amounts[cat])
            cats.append({
                "category": cat, "count": int(n), "share_of_transactions": round(n / self.n_debits, 4),
                "total": round(float(a.sum()), 2), "share_of_spend": round(float(a.sum()) / total, 4) if total else 0,
                "median": round(float(np.median(a)), 2), "p95": round(float(np.percentile(a, 95)), 2),
            })
        merchants = []
        for m, n in self.merch_trusted.most_common(12):
            a = np.array(self.merch_amounts[m])
            merchants.append({
                "merchant": m, "count": int(n), "average": round(float(a.mean()), 2), "total": round(float(a.sum()), 2),
                "first_seen": self.merch_first_ts[m].date().isoformat(),
            })
        th = self.typical_hours()
        return {
            "ready": True,
            "n_transactions": self.n_debits,
            "n_merchants": len(self.merch_trusted),
            "history_days": round(self.span_days()),
            "mean_amount": round(float(arr.mean()), 2),
            "median_amount": round(med, 2),
            "std_amount": round(float(arr.std()), 2),
            "mad_amount": round(mad, 2),
            "p90_amount": round(float(np.percentile(arr, 90)), 2),
            "p95_amount": round(float(np.percentile(arr, 95)), 2),
            "p99_amount": round(float(np.percentile(arr, 99)), 2),
            "volatility_cv": round(float(arr.std() / arr.mean()), 3) if arr.mean() else 0,
            "avg_monthly_spend": round(float(np.mean(monthly_vals)), 2) if monthly_vals else 0,
            "monthly_spend_std": round(float(np.std(monthly_vals)), 2) if len(monthly_vals) > 1 else 0,
            "avg_transactions_per_active_day": round(self.n_debits / days_active, 2),
            "avg_transactions_per_week": round(self.n_debits / max(self.span_days() / 7, 1), 1),
            "avg_transactions_per_month": round(self.n_debits / max(len(months), 1), 1),
            "typical_hours": {"from": th[0], "to": th[1]} if th else None,
            "hour_histogram": [int(x) for x in self.hour_counts],
            "categories": cats,
            "merchants": merchants,
            "user_trusted_merchants": sorted(self.merch_user_trusted),
            "watched_merchants": sorted(self.merch_reported),
            "locations": [{"location": l, "count": int(c)} for l, c in self.loc_counts.most_common(8)],
        }
