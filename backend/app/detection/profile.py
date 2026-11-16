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
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import numpy as np

# Payment channels that legitimately happen at any hour (mandates, standing instructions)
NON_INTERACTIVE_TYPES = {"Auto-debit", "Transfer", "Cheque"}


class Recent(NamedTuple):
    """A debit seen in the last 48h (trusted or not) - used by velocity and pattern logic."""

    ts: datetime
    merchant: str
    amount: float
    category: str
    description: str = ""
    id: Optional[int] = None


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
    description: str = ""
    id: Optional[int] = None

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
        self.recent: List[Recent] = []  # all debits, last 48h
        self.burst_hist: List[int] = []
        self.daily_counts: Counter = Counter()

        # spending pace
        self.month_txns: Dict[str, List[Tuple[int, float, str, str]]] = defaultdict(list)  # (day, amt, cat, merchant)
        self.trusted_ts: List[datetime] = []
        self.trusted_amt: List[float] = []
        self.trusted_cum: List[float] = [0.0]  # prefix sums for 7-day window

        # V2: richer behavioural state
        self.dow_counts = np.zeros(7)
        self.dow_spend = np.zeros(7)
        self.daily_spend: Dict[Any, float] = defaultdict(float)
        self.hour_bucket: Dict[Tuple[Any, int], List[float]] = defaultdict(lambda: [0, 0.0])  # (date, hour) -> [count, amount]
        self.merch_month_spend: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))  # merchant -> month -> amount
        self.reported_examples: List[Dict[str, Any]] = []  # transactions the user said they don't recognise
        self.n_verified = 0

    # ----------------------------------------------------------------- update
    def burst_count(self, ts: datetime, minutes: int = 30) -> int:
        cutoff = ts - timedelta(minutes=minutes)
        return sum(1 for r in self.recent if cutoff <= r[0] <= ts)

    def update(self, t: Txn, trusted: bool = True, user_verified: bool = False, reported: bool = False) -> None:
        """Fold one *debit* into the profile. ``trusted=False`` quarantines it."""
        burst = self.burst_count(t.ts)
        self.recent.append(Recent(t.ts, t.merchant, t.amount, t.category, t.description or "", t.id))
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
            self.reported_examples.append({
                "merchant": t.merchant, "category": t.category, "amount": t.amount, "hour": t.ts.hour if t.has_time else None,
                "location": t.location, "ts": t.ts.isoformat(),
            })
            self.reported_examples = self.reported_examples[-50:]
            return
        if user_verified:
            self.n_verified += 1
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
        self.dow_counts[t.ts.weekday()] += 1
        self.dow_spend[t.ts.weekday()] += t.amount
        self.daily_spend[t.ts.date()] += t.amount
        self.merch_month_spend[t.merchant][t.month_key] += t.amount
        if t.has_time:
            b = self.hour_bucket[(t.ts.date(), t.ts.hour)]
            b[0] += 1
            b[1] += t.amount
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
        out = {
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
        out.update(self._v2_summary(arr, total, monthly_totals))
        return out

    def _v2_summary(self, arr: np.ndarray, total: float, monthly_totals: Dict[str, float]) -> Dict[str, Any]:
        """Temporal, velocity, merchant-recency and category-period metrics."""
        dow_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        n_wd, n_we = float(self.dow_counts[:5].sum()), float(self.dow_counts[5:].sum())
        s_wd, s_we = float(self.dow_spend[:5].sum()), float(self.dow_spend[5:].sum())
        daily = np.array(list(self.daily_spend.values())) if self.daily_spend else np.array([0.0])
        # velocity: busiest hours the user has ever had
        hb = list(self.hour_bucket.values())
        hb_counts = np.array([b[0] for b in hb]) if hb else np.array([0])
        hb_amts = np.array([b[1] for b in hb]) if hb else np.array([0.0])
        # weekly spend
        weekly: Dict[str, float] = defaultdict(float)
        for d, a in self.daily_spend.items():
            iso = d.isocalendar()
            weekly[f"{iso[0]}-W{iso[1]:02d}"] += a
        wk = np.array(list(weekly.values())) if weekly else np.array([0.0])
        # merchant recency (relative to the latest transaction we know about)
        ref = self.last_ts or datetime.utcnow()
        recency = []
        for m, n in self.merch_trusted.most_common(15):
            recency.append({
                "merchant": m, "count": int(n),
                "days_since_first": (ref - self.merch_first_ts[m]).days,
                "days_since_last": (ref - self.merch_last_ts[m]).days,
                "average": round(float(np.mean(self.merch_amounts[m])), 2),
            })
        new_30 = [m for m, ts in self.merch_first_ts.items() if (ref - ts).days <= 30 and self.merch_trusted.get(m, 0) > 0
                  and (ref - (self.first_ts or ref)).days > 30]
        cat_periods = {}
        months = [m for m, rows in self.month_txns.items() if len(rows) >= 10]
        for c in list(self.cat_count)[:20]:
            per_month = [sum(a for _d, a, cc, _m in self.month_txns[m] if cc == c) for m in months]
            cat_periods[c] = {
                "avg_monthly": round(float(np.mean(per_month)), 2) if per_month else 0.0,
                "avg_weekly": round(float(sum(self.cat_amounts[c])) / max(self.span_days() / 7, 1), 2),
                "avg_daily": round(float(sum(self.cat_amounts[c])) / max(len(self.daily_spend), 1), 2),
            }
        return {
            "daily_spend": {"mean": round(float(daily.mean()), 2), "median": round(float(np.median(daily)), 2),
                            "p95": round(float(np.percentile(daily, 95)), 2), "std": round(float(daily.std()), 2)},
            "weekly_spend": {"mean": round(float(wk.mean()), 2), "std": round(float(wk.std()), 2)},
            "monthly_spend": {m: round(v, 2) for m, v in sorted(monthly_totals.items())},
            "weekday_pattern": {
                "labels": dow_names, "counts": [int(x) for x in self.dow_counts], "spend": [round(float(x), 2) for x in self.dow_spend],
                "weekday_avg_txn": round(s_wd / n_wd, 2) if n_wd else 0, "weekend_avg_txn": round(s_we / n_we, 2) if n_we else 0,
                "weekend_share_of_txns": round(n_we / (n_wd + n_we), 3) if (n_wd + n_we) else 0,
                "weekend_share_of_spend": round(s_we / (s_wd + s_we), 3) if (s_wd + s_we) else 0,
                "normal_days": [dow_names[i] for i in range(7) if self.dow_counts[i] >= 0.08 * max(self.dow_counts.sum(), 1)],
            },
            "velocity": {
                "txns_per_hour_p95": float(np.percentile(hb_counts, 95)), "txns_per_hour_max": int(hb_counts.max()),
                "spend_per_hour_p95": round(float(np.percentile(hb_amts, 95)), 2),
                "typical_burst_30m": float(np.percentile(self.burst_hist, 95)) if len(self.burst_hist) >= 20 else 1.0,
                "txns_per_day_mean": round(self.n_debits / max(len(self.daily_spend), 1), 2),
            },
            "merchant_recency": recency,
            "new_merchants_last_30d": len(new_30),
            "category_periods": cat_periods,
            "feedback": {"confirmed_by_user": self.n_verified, "reported_examples": len(self.reported_examples),
                         "watched_merchants": len(self.merch_reported)},
        }

