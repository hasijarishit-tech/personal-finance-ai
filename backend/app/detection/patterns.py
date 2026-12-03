"""Multi-transaction pattern detection ("Pattern Alerts").

Individual transaction scores can miss attacks whose individual steps each look
plausible (card testing, spending sprees). This module inspects the *recent
sequence* against the user's baseline and emits ``PatternAlert`` objects.

Patterns:
    RAPID_TRANSACTIONS   several debits within minutes, beyond the user's normal burst
    SPENDING_BURST       24h spend far above the user's heaviest typical days (multi-txn)
    NEW_MERCHANT_BURST   several never-seen merchants appearing close together
    CATEGORY_SHIFT       a category suddenly much more active than its weekly norm
    DUPLICATE_CHARGES    two or more near-identical charges

Each alert has a stable ``key`` so re-evaluating the same cluster updates one alert instead of
creating many. The detector is pure (no DB) and is called from the pipeline after each
transaction is scored, *before* it is folded into the profile.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Dict, List, Optional

import numpy as np

from ..utils import inr
from .profile import BehaviouralProfile, Recent, Txn

PATTERN_TITLES = {
    "RAPID_TRANSACTIONS": "Rapid transactions",
    "SPENDING_BURST": "Sudden spending burst",
    "NEW_MERCHANT_BURST": "Several new merchants at once",
    "CATEGORY_SHIFT": "Category shift",
    "DUPLICATE_CHARGES": "Possible duplicate charges",
}


@dataclass
class PatternAlert:
    key: str
    pattern: str
    level: str  # Medium | High | Critical
    summary: str
    txn_ids: List[int]
    event_time: Any
    metrics: Dict[str, Any] = field(default_factory=dict)

    @property
    def title(self) -> str:
        return PATTERN_TITLES[self.pattern]

    @property
    def score(self) -> int:
        return {"Medium": 50, "High": 70, "Critical": 88}[self.level]


def _window(recent: List[Recent], t: Txn, minutes: int) -> List[Recent]:
    lo = t.ts - timedelta(minutes=minutes)
    return [r for r in recent if lo <= r.ts <= t.ts]


def _as_recent(t: Txn) -> Recent:
    return Recent(t.ts, t.merchant, t.amount, t.category, t.description or "", t.id)


def detect_patterns(p: BehaviouralProfile, t: Txn, min_history: int = 25) -> List[PatternAlert]:
    """Evaluate all patterns for the sequence ending at ``t`` (``t`` not yet in the profile)."""
    if p.n_debits < min_history:  # baseline not trained: sequences cannot be judged
        return []
    out: List[PatternAlert] = []
    cur = _as_recent(t)
    med = max(p.median_amount(), 1.0)
    typical_burst = float(np.percentile(p.burst_hist, 95)) if len(p.burst_hist) >= 20 else 1.0

    # -- 1. rapid transactions: a cluster where each gap <= 15 min, ending at t
    cluster = [cur]
    for r in sorted([r for r in p.recent if r.ts <= t.ts], key=lambda r: r.ts, reverse=True):
        if (cluster[-1].ts - r.ts) <= timedelta(minutes=15):
            cluster.append(r)
        else:
            break
    cluster.sort(key=lambda r: r.ts)
    if len(cluster) >= 3 and len(cluster) - 1 > max(typical_burst, 1.0):
        total = sum(r.amount for r in cluster)
        span = max((cluster[-1].ts - cluster[0].ts).total_seconds() / 60, 1)
        level = "High" if (len(cluster) >= 4 or total >= 8 * med) else "Medium"
        if total < 3 * med:
            level = ""
        if len(cluster) >= 5 and total >= 10 * med:
            level = "Critical"
        anchor = cluster[0].id if cluster[0].id is not None else cluster[0].ts.isoformat()
        if level:
          out.append(PatternAlert(
            key=f"rapid:{anchor}", pattern="RAPID_TRANSACTIONS", level=level,
            summary=f"{len(cluster)} transactions totalling {inr(total)} within {int(round(span))} minutes "
                    f"(you rarely make more than {int(max(typical_burst, 1)) + 1} in 30 minutes).",
            txn_ids=[r.id for r in cluster if r.id is not None], event_time=t.ts,
            metrics={"count": len(cluster), "total": round(total, 2), "minutes": round(span, 1),
                     "merchants": sorted({r.merchant for r in cluster})},
        ))

    # -- 2. spending burst: >=3 non-routine debits in 24h and total >> the user's heaviest typical days
    def routine(r: Recent) -> bool:  # rent, subscriptions, SIPs: same merchant, same amount as before
        hist = p.merch_amounts.get(r.merchant, [])
        return len(hist) >= 3 and any(abs(a - r.amount) <= 0.1 * r.amount for a in hist)

    day = [r for r in p.recent if t.ts - timedelta(hours=24) < r.ts <= t.ts] + [cur]
    day_nr = [r for r in day if not routine(r)]
    if len(p.daily_spend) >= 20 and len(day_nr) >= 3:
        p95 = float(np.percentile(list(p.daily_spend.values()), 95))
        total = sum(r.amount for r in day_nr)
        ratio = total / max(p95, 1.0)
        if ratio >= 3.0 and total >= 8 * med:
            level = "Critical" if ratio >= 8 else "High" if ratio >= 4.5 else "Medium"
            first = min(day_nr, key=lambda r: r.ts)
            out.append(PatternAlert(
                key=f"burst:{t.ts.date().isoformat()}", pattern="SPENDING_BURST", level=level,
                summary=f"{inr(total)} spent across {len(day_nr)} transactions in 24 hours \u2014 {ratio:.1f}x your heaviest typical days ({inr(p95)}).",
                txn_ids=[r.id for r in day_nr if r.id is not None], event_time=t.ts,
                metrics={"total_24h": round(total, 2), "p95_daily": round(p95, 2), "ratio": round(ratio, 2), "count": len(day_nr),
                         "since": first.ts.isoformat()},
            ))

    # -- 3. new-merchant burst: >=3 never-seen merchants first appearing within 6 hours
    lo = t.ts - timedelta(hours=6)
    fresh = {m: ts for m, ts in p.merch_first_ts.items() if lo <= ts <= t.ts and p.merch_trusted.get(m, 0) <= 1}
    if t.merchant not in p.merch_first_ts:
        fresh[t.merchant] = t.ts
    unfamiliar_place = bool(t.location) and p.n_located >= 20 and p.loc_counts.get(t.location, 0) == 0
    if len(fresh) >= 4 or (len(fresh) >= 3 and unfamiliar_place):
        names = sorted(fresh, key=fresh.get)
        level = "High" if len(fresh) >= 5 or (len(fresh) >= 3 and unfamiliar_place) else "Medium"
        ids = [r.id for r in p.recent if r.merchant in fresh and r.id is not None] + ([t.id] if t.id is not None else [])
        out.append(PatternAlert(
            key=f"newmerch:{t.ts.date().isoformat()}:{names[0]}", pattern="NEW_MERCHANT_BURST", level=level,
            summary=f"{len(fresh)} merchants you've never used before appeared within 6 hours: {', '.join(names[:5])}.",
            txn_ids=ids, event_time=t.ts, metrics={"merchants": names, "count": len(fresh)},
        ))

    # -- 4. category shift: last-7-days spend vs this category's normal week AND its heaviest week ever
    cat_hist = p.cat_daily.get(t.category, {})
    if len(cat_hist) >= 6 and p.span_days() >= 28:
        weekly_avg = sum(cat_hist.values()) / (p.span_days() / 7.0)
        by_week: Dict[Any, float] = {}
        for d, v in cat_hist.items():
            iso = d.isocalendar()
            by_week[(iso[0], iso[1])] = by_week.get((iso[0], iso[1]), 0.0) + v
        cur_iso = t.ts.isocalendar()
        hist_max_week = max([v for k, v in by_week.items() if k != (cur_iso[0], cur_iso[1])] or [0.0])
        lo7 = (t.ts - timedelta(days=7)).date()
        spend7 = sum(v for d, v in cat_hist.items() if lo7 < d <= t.ts.date()) + t.amount \
            + sum(r.amount for r in p.recent if r.category == t.category and (t.ts - r.ts) <= timedelta(hours=48)
                  and r.ts.date() not in cat_hist)
        n7 = 1 + sum(1 for r in p.recent if r.category == t.category and (t.ts - r.ts) <= timedelta(days=7))
        if (weekly_avg > 0 and spend7 >= 5 * weekly_avg and spend7 >= 5 * med and t.amount / spend7 >= 0.15
                and spend7 > 1.5 * hist_max_week and (n7 >= 2 or spend7 > 3 * hist_max_week)):
            level = "High" if spend7 >= 6 * weekly_avg else "Medium"
            out.append(PatternAlert(
                key=f"catshift:{t.category}:{cur_iso[0]}-{cur_iso[1]:02d}", pattern="CATEGORY_SHIFT", level=level,
                summary=f"{t.category} spending over the last 7 days is {inr(spend7)} \u2014 {spend7 / weekly_avg:.1f}x your normal week ({inr(weekly_avg)}) "
                        f"and more than any week you've had before.",
                txn_ids=[t.id] if t.id is not None else [], event_time=t.ts,
                metrics={"category": t.category, "spend_7d": round(spend7, 2), "weekly_avg": round(weekly_avg, 2),
                         "heaviest_prior_week": round(hist_max_week, 2)},
            ))

    # -- 5. duplicate charges: same merchant & ~same amount within 2 hours
    dups = [r for r in p.recent if r.merchant == t.merchant and abs(r.amount - t.amount) <= 0.02 * max(t.amount, 1)
            and timedelta(0) <= t.ts - r.ts <= timedelta(hours=2)]
    if dups:
        first = min(dups, key=lambda r: r.ts)
        gap = int(round((t.ts - first.ts).total_seconds() / 60))
        level = "High" if (gap <= 15 and (len(dups) >= 2 or t.amount >= 3 * med)) else "Medium"
        anchor = first.id if first.id is not None else first.ts.isoformat()
        out.append(PatternAlert(
            key=f"dup:{anchor}", pattern="DUPLICATE_CHARGES", level=level,
            summary=f"{len(dups) + 1} near-identical charges of {inr(t.amount)} at {t.merchant} within {max(gap, 1)} minute{'s' if gap != 1 else ''}.",
            txn_ids=[r.id for r in dups if r.id is not None] + ([t.id] if t.id is not None else []),
            event_time=t.ts, metrics={"count": len(dups) + 1, "amount": t.amount, "merchant": t.merchant, "gap_minutes": gap},
        ))
    return out
