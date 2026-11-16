"""Behavioural signals. Each function returns a ``Signal`` with a 0..1 score and
human-readable ``Reason`` objects. Statistical techniques used:

* robust z-scores (median / MAD) on log amounts
* percentile thresholds (typical hours, burst history)
* rolling windows (30-minute burst, 24h, 7-day spend)
* historical baselines (same-day-of-month pace, per-category monthly spend)

All functions are pure: they read the profile and never mutate it.
"""
from __future__ import annotations

import math
from datetime import timedelta
from typing import Dict, List, Optional

import numpy as np

from ..domain import Reason, Signal
from ..utils import clip, hour_label, inr, ratio_label
from .profile import NON_INTERACTIVE_TYPES, BehaviouralProfile, Txn

MIN_LN_SCALE = 0.35  # floor on log-space spread for category/global baselines
MIN_LN_SCALE_MERCHANT = 0.15  # fixed-price merchants (subscriptions, rent) have very tight spread


# ----------------------------------------------------------------- 1. amount
def amount_signal(p: BehaviouralProfile, t: Txn) -> Signal:
    merch = p.merch_amounts.get(t.merchant, [])
    cat = p.cat_amounts.get(t.category, [])
    if merch and min(abs(m - t.amount) for m in merch) <= 0.10 * t.amount:
        return Signal("amount", 0.0, {"reference": "merchant", "repeat_amount": True,
                                      "typical_amount": round(float(np.median(merch)), 2)})
    if len(merch) >= 3:
        ref, label, level = merch, f"your usual spend at {t.merchant}", "merchant"
    elif len(cat) >= 6:
        ref, label, level = cat, f"your usual {t.category} transaction", "category"
    elif p.n_debits >= 8:
        ref, label, level = p.amounts, "your normal transaction size", "global"
    else:
        return Signal("amount", 0.0, {"reference": None, "note": "not enough history"})

    arr = np.array(ref)
    ln = np.log(np.maximum(arr, 1.0))
    med_ln = float(np.median(ln))
    mad = float(np.median(np.abs(ln - med_ln))) * 1.4826
    scale = max(mad, MIN_LN_SCALE_MERCHANT if level == "merchant" else MIN_LN_SCALE)
    z = (math.log(max(t.amount, 1.0)) - med_ln) / scale
    score = clip((z - 2.0) / 4.0)
    med_amt = float(np.median(arr))
    ratio = t.amount / med_amt if med_amt else 0.0
    glob = np.array(p.amounts) if p.amounts else arr
    percentile = float((glob < t.amount).mean()) if len(glob) else 0.0
    detail = {
        "reference": level, "z_score": round(z, 2), "typical_amount": round(med_amt, 2),
        "ratio_to_typical": round(ratio, 2), "percentile": round(percentile, 3),
    }
    reasons: List[Reason] = []
    if score >= 0.2 and ratio > 1.3:
        txt = f"Amount is {ratio_label(ratio)} {label} ({inr(t.amount)} vs typical {inr(med_amt)})"
        if level != "global" and len(glob) and t.amount > float(np.max(glob)):
            txt += " — larger than any previous transaction you've made"
        elif percentile >= 0.99 and level != "global":
            txt += f" — larger than {percentile * 100:.1f}% of your transactions"
        reasons.append(Reason("LARGE_AMOUNT", "amount", txt, score))
    return Signal("amount", score, detail, reasons)


# --------------------------------------------------------------- 2. merchant
_NOVELTY = {0: 1.0, 1: 0.45, 2: 0.25, 3: 0.10, 4: 0.10}


def merchant_signal(p: BehaviouralProfile, t: Txn) -> Signal:
    n = p.merch_trusted.get(t.merchant, 0)
    seen_all = p.merch_seen_all.get(t.merchant, 0)
    reasons: List[Reason] = []
    detail = {"previous_transactions": n}
    if t.merchant in p.merch_reported:
        reasons.append(Reason("WATCHED_MERCHANT", "merchant",
                              f"You previously told us you didn't recognise a transaction at {t.merchant}", 1.0))
        return Signal("merchant", 1.0, {**detail, "watched": True}, reasons)
    if t.merchant in p.merch_user_trusted:
        return Signal("merchant", 0.0, {**detail, "user_trusted": True})
    if n == 0:
        score = 1.0 if seen_all == 0 else 0.85
        if seen_all == 0:
            reasons.append(Reason("NEW_MERCHANT", "merchant", "First transaction with this merchant", 1.0))
        else:
            reasons.append(Reason("NEW_MERCHANT", "merchant",
                                  "You haven't confirmed this merchant yet (earlier transactions here looked unusual)", 0.85))
    else:
        score = _NOVELTY.get(n, 0.0)
        if score >= 0.25:
            reasons.append(Reason("NEW_MERCHANT", "merchant",
                                  f"Only {n} previous transaction{'s' if n != 1 else ''} with this merchant", score))
        first = p.merch_first_ts.get(t.merchant)
        if first:
            detail["days_since_first"] = (t.ts - first).days
    if n:
        detail["average_amount"] = round(float(np.mean(p.merch_amounts[t.merchant])), 2)
    return Signal("merchant", score, detail, reasons)


# --------------------------------------------------------------- 3. category
def category_signal(p: BehaviouralProfile, t: Txn) -> Signal:
    if p.n_debits < 15:
        return Signal("category", 0.0, {"note": "not enough history"})
    n = p.cat_count.get(t.category, 0)
    share = n / p.n_debits
    if n == 0:
        score = 1.0
    else:
        score = clip(1.0 - share / 0.08)
    months = len(p.cat_months.get(t.category, ()))
    if months >= 3:  # an established habit (rent, insurance, fuel...) even if infrequent
        score *= 0.1
    elif n >= 3:
        score *= 0.5
    detail = {"category_share": round(share, 4), "category_transactions": n, "months_active": months}
    reasons: List[Reason] = []
    if score >= 0.4:
        if n == 0:
            txt = f"You have never spent in the “{t.category}” category before"
        else:
            txt = f"“{t.category}” represents only {share * 100:.1f}% of your historical transactions"
        reasons.append(Reason("UNUSUAL_CATEGORY", "category", txt, score))
    return Signal("category", score, detail, reasons)


# ------------------------------------------------------------------- 4. time
def time_signal(p: BehaviouralProfile, t: Txn) -> Signal:
    if not t.has_time or p.n_timed < 20 or t.txn_type in NON_INTERACTIVE_TYPES:
        return Signal("time", 0.0, {"note": "not applicable"})
    h = t.ts.hour
    c = p.hour_counts
    smoothed = 0.25 * c[(h - 1) % 24] + 0.5 * c[h] + 0.25 * c[(h + 1) % 24]
    prob = (smoothed + 0.25) / (p.n_timed + 0.25 * 24)
    score = clip(1.0 - prob / 0.03)
    th = p.typical_hours()
    detail = {"hour": h, "hour_share": round(float(c[h] / p.n_timed), 4)}
    reasons: List[Reason] = []
    if score >= 0.5:
        window = f" (you usually spend between {hour_label(th[0])} and {hour_label(th[1] + 1)})" if th else ""
        reasons.append(Reason("UNUSUAL_TIME", "time",
                              f"Transaction occurred at {t.ts.strftime('%I:%M %p').lstrip('0')}, outside your normal spending hours{window}", score))
    return Signal("time", score, detail, reasons)


# ---------------------------------------------------------------- 5. velocity
def velocity_signal(p: BehaviouralProfile, t: Txn) -> Signal:
    reasons: List[Reason] = []
    # (a) burst: how many debits in the last 30 minutes vs the user's own history
    n30 = p.burst_count(t.ts, 30)
    typical = float(np.percentile(p.burst_hist, 95)) if len(p.burst_hist) >= 20 else 1.0
    burst = clip((n30 - max(typical, 1.0)) / 2.0)
    if n30 >= 2 and burst > 0.2:
        reasons.append(Reason("BURST", "velocity",
                              f"{n30 + 1} transactions within 30 minutes (you rarely make more than {int(max(typical, 1)) + 1})", burst))

    # (b) near-duplicate: same merchant, ~same amount, shortly before; category/description agreement raises confidence
    dup = 0.0
    dup_gap = None
    dup_id = None
    for r in p.recent:
        if r.merchant == t.merchant and abs(r.amount - t.amount) <= 0.02 * max(t.amount, 1) and r.ts <= t.ts:
            gap = (t.ts - r.ts).total_seconds() / 60.0
            if gap <= 15:
                s_ = 0.95
            elif gap <= 120:
                s_ = 0.7
            elif gap <= 24 * 60 and t.amount >= 0.5 * max(p.median_amount(), 1):
                s_ = 0.3
            else:
                continue
            if r.category != t.category:
                s_ *= 0.85
            if r.description and t.description and r.description.strip().lower() != t.description.strip().lower():
                s_ *= 0.85  # same merchant+amount but a different narrative: less likely a repeat
            if s_ > dup:
                dup, dup_gap, dup_id = s_, gap, r.id
    if dup > 0:
        mins = int(round(dup_gap or 0))
        when = f"{mins} minute{'s' if mins != 1 else ''}" if mins < 120 else f"{mins // 60} hours"
        reasons.append(Reason("DUPLICATE", "velocity",
                              f"A near-identical transaction ({inr(t.amount)} at {t.merchant}) occurred {when} earlier", dup))

    # (c) too many transactions today compared with the user's active days
    daily = 0.0
    if len(p.daily_counts) >= 15:
        counts = np.array(list(p.daily_counts.values()), dtype=float)
        mean, std = counts.mean(), counts.std()
        today = sum(1 for r in p.recent if r.ts.date() == t.ts.date()) + 1
        z = (today - mean) / max(std, 0.75)
        daily = clip((z - 1.5) / 2.5)
        if daily > 0.3:
            reasons.append(Reason("DAILY_SPIKE", "velocity",
                                  f"{today} transactions today vs about {mean:.1f} on a typical active day", daily))

    score = 1.0 - (1.0 - burst) * (1.0 - dup) * (1.0 - daily)
    return Signal("velocity", clip(score), {"burst_30m": n30, "burst": round(burst, 3), "duplicate": round(dup, 3),
                                             "duplicate_of": dup_id, "daily_spike": round(daily, 3)}, reasons)


# ------------------------------------------------------------- 6. deviation
def _gate(share: float, full_at: float = 0.15) -> float:
    return clip(share / full_at)


def deviation_signal(p: BehaviouralProfile, t: Txn) -> Signal:
    reasons: List[Reason] = []
    subs: Dict[str, float] = {}
    mk = t.month_key
    prior = p.prior_months(mk)
    this_month = p.month_txns.get(mk, [])
    mtd = sum(a for _d, a, _c, _m in this_month) + t.amount

    # (a) monthly pace vs historical spend by the same day of month
    pace = 0.0
    if len(prior) >= 3:
        hist = np.array([p.month_total_to_day(m, t.ts.day) for m in prior])
        mean = hist.mean()
        if mean > 0:
            z = (mtd - mean) / max(hist.std(), 0.15 * mean)
            pace = clip((z - 1.0) / 2.5) * _gate(t.amount / mtd)
            if pace > 0.25:
                reasons.append(Reason("SPEND_SPIKE", "deviation",
                                      f"Spending this month would reach {inr(mtd)} by day {t.ts.day} — {ratio_label(mtd / mean)} your usual pace", pace))
    subs["monthly_pace"] = pace

    # (b) rolling 7-day spend vs weekly average
    weekly = 0.0
    if p.span_days() >= 28 and p.trusted_cum[-1] > 0:
        base = p.trusted_cum[-1] / (p.span_days() / 7.0)
        w = p.spend_in_window(t.ts, 7) + t.amount
        r = w / base if base else 0
        weekly = clip((r - 2.0) / 3.0) * _gate(t.amount / w)
        if weekly > 0.25:
            reasons.append(Reason("WEEKLY_SPIKE", "deviation",
                                  f"Last 7 days' spending ({inr(w)}) is {ratio_label(r)} your weekly average", weekly))
    subs["weekly_spike"] = weekly

    # (c) category spend this month vs that category's normal month
    catdev = 0.0
    cat_hist = [sum(a for _d, a, c, _m in p.month_txns[m] if c == t.category) for m in prior]
    cat_hist = [x for x in cat_hist if x > 0]
    if len(cat_hist) >= 3:
        cm = sum(a for _d, a, c, _m in this_month if c == t.category) + t.amount
        mean, std = float(np.mean(cat_hist)), float(np.std(cat_hist))
        z = (cm - mean) / max(std, 0.25 * mean)
        catdev = clip((z - 1.5) / 3.0) * _gate(t.amount / cm, 0.25)
        if catdev > 0.25:
            reasons.append(Reason("CATEGORY_SPIKE", "deviation",
                                  f"{t.category} spending this month ({inr(cm)}) is {ratio_label(cm / mean)} your normal monthly amount", catdev))
    subs["category_month"] = catdev

    # (d) merchant concentration within the month
    conc = 0.0
    n_month = len(this_month) + 1
    if n_month >= 6:
        m_mtd = sum(a for _d, a, _c, m in this_month if m == t.merchant) + t.amount
        share = m_mtd / mtd
        shares = []
        for m in prior:
            tot = sum(a for _d, a, _c, _m in p.month_txns[m])
            ms = sum(a for _d, a, _c, mm in p.month_txns[m] if mm == t.merchant)
            if ms > 0 and tot > 0:
                shares.append(ms / tot)
        established = len(shares) >= 3  # recurring merchants (rent, ...) are expected to dominate
        threshold = 0.45
        if share > threshold and not established:
            conc = clip((share - threshold) / 0.35) * 0.8 * _gate(t.amount / m_mtd, 0.3)
            if conc > 0.25:
                reasons.append(Reason("MERCHANT_CONCENTRATION", "deviation",
                                      f"{share * 100:.0f}% of this month's spending is with {t.merchant}", conc))
    subs["merchant_concentration"] = conc

    # (e) heavy spending in one category within 24h vs that category's heaviest typical days
    catday = 0.0
    hist_days = list(p.cat_daily.get(t.category, {}).values())
    if len(hist_days) >= 8:
        p95 = float(np.percentile(hist_days, 95))
        window = t.ts - timedelta(hours=24)
        total24 = sum(r.amount for r in p.recent if r.category == t.category and window < r.ts <= t.ts) + t.amount
        r = total24 / max(p95, 1.0)
        catday = clip((r - 2.0) / 3.0) * _gate(t.amount / total24, 0.15)
        if catday > 0.25:
            reasons.append(Reason("CATEGORY_DAILY_SPIKE", "deviation",
                                  f"{inr(total24)} spent on {t.category} in the last 24 hours \u2014 {ratio_label(r)} your heaviest typical days", catday))
    subs["category_24h"] = catday

    # (e2) overall 24h spend vs the user's heaviest typical days (skips fixed recurring charges)
    dayspend = 0.0
    repeat_known = any(abs(a - t.amount) <= 0.10 * t.amount for a in p.merch_amounts.get(t.merchant, [])) and len(p.merch_amounts.get(t.merchant, [])) >= 3
    if len(p.daily_spend) >= 20 and not repeat_known:
        p95d = float(np.percentile(list(p.daily_spend.values()), 95))
        tot_day = sum(r.amount for r in p.recent if t.ts - timedelta(hours=24) < r.ts <= t.ts) + t.amount
        r_ = tot_day / max(p95d, 1.0)
        dayspend = clip((r_ - 1.5) / 3.0) * _gate(t.amount / tot_day, 0.2)
        if dayspend > 0.25:
            reasons.append(Reason("DAILY_SPEND_SPIKE", "deviation",
                                  f"{inr(tot_day)} spent in the last 24 hours \u2014 {ratio_label(r_)} your heaviest typical days", dayspend))
    subs["daily_spend_24h"] = dayspend

    # (e3) this merchant's spend this month vs its normal month
    merchspike = 0.0
    mm = p.merch_month_spend.get(t.merchant, {})
    hist_m = [v for k, v in mm.items() if k < mk and v > 0]
    if len(hist_m) >= 3 and not repeat_known:
        cur = mm.get(mk, 0.0) + t.amount
        mean_m, std_m = float(np.mean(hist_m)), float(np.std(hist_m))
        z = (cur - mean_m) / max(std_m, 0.25 * mean_m)
        merchspike = clip((z - 1.5) / 3.0) * _gate(t.amount / cur, 0.25)
        if merchspike > 0.25:
            reasons.append(Reason("MERCHANT_SPEND_SPIKE", "deviation",
                                  f"Spending at {t.merchant} this month ({inr(cur)}) is {ratio_label(cur / mean_m)} your normal monthly amount there", merchspike))
    subs["merchant_month"] = merchspike

    # (e4) learned from feedback: similar to something the user said they don't recognise
    similar = 0.0
    best = None
    for ex in p.reported_examples:
        sc = 0.0
        same_cat = ex["category"] == t.category
        same_loc = bool(ex.get("location")) and ex.get("location") == t.location
        near_hour = ex.get("hour") is not None and t.has_time and min(abs(ex["hour"] - t.ts.hour), 24 - abs(ex["hour"] - t.ts.hour)) <= 2
        ratio = t.amount / max(ex["amount"], 1.0)
        amt_close = 0.5 <= ratio <= 2.0
        if same_cat:
            sc += 0.35
        if same_loc:
            sc += 0.25
        if near_hour:
            sc += 0.15
        if amt_close:
            sc += 0.25
        if same_cat and sc >= 0.6 and sc > similar:
            similar, best = sc, ex
    if best is not None:
        similar = clip(similar)
        reasons.append(Reason("SIMILAR_TO_REPORTED", "deviation",
                              f"Resembles a transaction you reported as not recognised ({best['merchant']}, {inr(best['amount'])})", similar))
    subs["similar_to_reported"] = similar

    # (f) location
    loc = 0.0
    if t.location and p.n_located >= 20:
        c = p.loc_counts.get(t.location, 0)
        share = c / p.n_located
        if c == 0:
            loc = 0.7
            reasons.append(Reason("NEW_LOCATION", "deviation", f"First transaction from {t.location}", 0.7))
        elif share < 0.03:
            loc = 0.35
            reasons.append(Reason("NEW_LOCATION", "deviation", f"{t.location} is a rare location for you ({share * 100:.1f}% of transactions)", 0.35))
    subs["location"] = loc

    vals = sorted(subs.values(), reverse=True)
    score = clip(vals[0] + 0.25 * vals[1])
    return Signal("deviation", score, {k: round(v, 3) for k, v in subs.items()}, reasons)
