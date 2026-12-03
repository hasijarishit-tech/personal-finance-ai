"""AI Financial Assistant.

Design principle: **every number comes from the user's own data**, computed
locally. The assistant is a deterministic intent router over the same tables the
dashboard uses, so it cannot hallucinate financial facts, and if a question cannot
be answered from the data it says so.

No transaction data leaves the machine. ``AnswerNarrator`` is the single extension
point where a developer could (explicitly, by configuration) plug in an external
LLM to *rephrase* an already-computed answer; the default narrator does nothing.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..utils import inr
from .dashboard import behaviour_changes, recurring_payments
from .health import financial_health

SUGGESTIONS = [
    "Show me my highest-risk transactions",
    "Why was my latest flagged transaction flagged?",
    "What does my normal spending look like?",
    "Has my spending behaviour changed?",
    "Which subscriptions increased in cost?",
    "Show me suspicious transactions",
    "Why did I spend more this month?",
    "What are my biggest spending categories?",
    "Which merchants have I never used before?",
    "Do I have any recurring subscriptions?",
    "What were my largest unusual transactions?",
    "How has my spending changed over the last 3 months?",
]

MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], 1)}


class AnswerNarrator:
    """Hook for optional LLM rephrasing. Disabled by default (data stays local)."""

    def narrate(self, question: str, computed_answer: str) -> str:  # pragma: no cover - trivial
        return computed_answer


class Ctx:
    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.df["month"] = self.df["ts"].dt.strftime("%Y-%m")
        self.debits = self.df[self.df["direction"] == "debit"]
        self.credits = self.df[(self.df["direction"] == "credit") & (self.df["category"] != "Refund")]
        self.months = sorted(self.df["month"].unique())
        self.ref = self.months[-1]
        self.end = self.df["ts"].max()
        self.start = self.df["ts"].min()
        self.last_day = int(self.df[self.df["month"] == self.ref]["ts"].max().day)

    def label(self, m: str) -> str:
        return pd.Timestamp(year=int(m[:4]), month=int(m[5:]), day=1).strftime("%B %Y")

    def prev(self, m: str) -> Optional[str]:
        i = self.months.index(m) - 1
        return self.months[i] if i >= 0 else None

    def month_debits(self, m: str, upto_day: Optional[int] = None) -> pd.DataFrame:
        d = self.debits[self.debits["month"] == m]
        return d[d["ts"].dt.day <= upto_day] if upto_day else d

    def footer(self) -> str:
        n = len(self.df)
        return f"Based on {n:,} transactions from {self.start.date().isoformat()} to {self.end.date().isoformat()}."


def _row_line(r: pd.Series) -> str:
    return f"{r['ts'].strftime('%d %b')} · {r['merchant']} · {inr(r['amount'])} · risk {int(round(r['risk_score']))} ({r['risk_level']})"


def _reasons_for(ids: List[int], session: Session, n: int = 2) -> Dict[int, List[str]]:
    from ..db.models import Transaction

    out: Dict[int, List[str]] = {}
    for i in ids:
        t = session.get(Transaction, i)
        if t and t.analysis:
            out[i] = [r["text"] for r in t.analysis.get("reasons", []) if r["code"] != "LEARNING"][:n]
    return out


def _scope_month(q: str, ctx: Ctx) -> Tuple[str, Optional[int], str]:
    """Return (month_key | 'all', upto_day, label)."""
    ql = q.lower()
    if any(k in ql for k in ("all time", "overall", "in total", "ever", "altogether", "so far this year", "all my")):
        return "all", None, "across all your data"
    if "last month" in ql or "previous month" in ql:
        p = ctx.prev(ctx.ref)
        return (p, None, ctx.label(p)) if p else (ctx.ref, None, ctx.label(ctx.ref))
    for name, num in MONTHS.items():
        if re.search(rf"\b{name}\b", ql):
            cands = [m for m in ctx.months if int(m[5:]) == num]
            if cands:
                m = cands[-1]
                return m, None, ctx.label(m)
            return "none:" + name.title(), None, name.title()
    partial = ctx.last_day < pd.Timestamp(ctx.end).days_in_month
    return ctx.ref, (ctx.last_day if partial else None), f"{ctx.label(ctx.ref)}" + (f" (through day {ctx.last_day})" if partial else "")


# ----------------------------------------------------------------- intents
def i_suspicious(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    d = ctx.debits[ctx.debits["risk_score"] >= 61].sort_values("ts", ascending=False)
    open_ = d[d["status"].isin(["needs_review", "review_later"])]
    if d.empty:
        return {"answer": "I don't see any transactions scoring as High or Critical risk against your normal behaviour. ✅", "data": None}
    show = (open_ if len(open_) else d).head(8)
    reasons = _reasons_for(show["id"].tolist(), s, 2)
    lines = [f"I found **{len(d)}** potentially suspicious transaction{'s' if len(d) != 1 else ''} (risk 61+), "
             f"of which **{len(open_)}** still need your review. These are anomalies versus *your* history — not confirmed fraud.", ""]
    for _, r in show.iterrows():
        lines.append("• " + _row_line(r))
        for t in reasons.get(int(r["id"]), []):
            lines.append("    ↳ " + t)
    lines.append("\nOpen the **Review** tab to mark each one as “This was me” or “I don't recognise this”.")
    return {"answer": "\n".join(lines), "data": {"transaction_ids": show["id"].tolist()}}


def i_largest_unusual(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    d = ctx.debits[ctx.debits["risk_score"] >= 31].sort_values("amount", ascending=False).head(6)
    if d.empty:
        return {"answer": "None of your transactions have been flagged as unusual, so there are no unusual large transactions to report.", "data": None}
    reasons = _reasons_for(d["id"].tolist(), s, 1)
    lines = ["Your largest transactions that were flagged as unusual for you:", ""]
    for _, r in d.iterrows():
        lines.append("• " + _row_line(r))
        for t in reasons.get(int(r["id"]), []):
            lines.append("    ↳ " + t)
    return {"answer": "\n".join(lines), "data": {"transaction_ids": d["id"].tolist()}}


def i_why_more(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    ref = ctx.ref
    prev = ctx.prev(ref)
    if not prev:
        return {"answer": "I only have one month of data, so I can't compare against a previous month yet.", "data": None}
    partial = ctx.last_day < pd.Timestamp(ctx.end).days_in_month
    day = ctx.last_day if partial else None
    cur, old = ctx.month_debits(ref, day), ctx.month_debits(prev, day)
    c_tot, o_tot = float(cur["amount"].sum()), float(old["amount"].sum())
    period = f"the first {ctx.last_day} days of {ctx.label(prev)}" if partial else ctx.label(prev)
    diff = c_tot - o_tot
    pct = (diff / o_tot * 100) if o_tot else 0
    head = (f"You've spent **{inr(c_tot)}** in {ctx.label(ref)}{' so far' if partial else ''} versus **{inr(o_tot)}** over {period} "
            f"— {'up' if diff > 0 else 'down'} **{inr(abs(diff))} ({abs(pct):.0f}%)**.")
    if diff <= 0:
        return {"answer": head + "\nYour spending is not higher than the previous period.", "data": None}
    cc = cur.groupby("category")["amount"].sum()
    oc = old.groupby("category")["amount"].sum()
    delta = (cc.sub(oc, fill_value=0)).sort_values(ascending=False)
    lines = [head, "", "**Biggest drivers by category:**"]
    for c, v in delta.head(4).items():
        if v > 0:
            lines.append(f"• {c}: +{inr(v)} ({inr(float(oc.get(c, 0)))} → {inr(float(cc.get(c, 0)))})")
    seen_before = set(ctx.debits[ctx.debits["month"] < ref]["merchant"])
    new_m = cur[~cur["merchant"].isin(seen_before)]
    if len(new_m):
        lines += ["", f"**{new_m['merchant'].nunique()} new merchant{'s' if new_m['merchant'].nunique() != 1 else ''}** appeared, totalling {inr(float(new_m['amount'].sum()))}."]
    big = cur.sort_values("amount", ascending=False).head(3)
    lines += ["", "**Largest transactions this month:**"] + ["• " + _row_line(r) for _, r in big.iterrows()]
    flagged = cur[cur["risk_score"] >= 61]
    if len(flagged):
        lines += ["", f"{len(flagged)} of this month's transactions ({inr(float(flagged['amount'].sum()))}) were flagged as potentially suspicious and account for part of the increase."]
    return {"answer": "\n".join(lines), "data": None}


def i_categories(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    m, day, label = _scope_month(q, ctx)
    if m.startswith("none:"):
        return {"answer": f"I have no transactions for {label}.", "data": None}
    d = ctx.debits if m == "all" else ctx.month_debits(m, day)
    if d.empty:
        return {"answer": "There are no spending transactions in that period.", "data": None}
    tot = float(d["amount"].sum())
    cat = d.groupby("category")["amount"].agg(["sum", "size"]).sort_values("sum", ascending=False).head(6)
    lines = [f"Your biggest spending categories {('in ' + label) if m != 'all' else label} (total {inr(tot)}):", ""]
    for c, r in cat.iterrows():
        lines.append(f"• {c}: {inr(float(r['sum']))} ({r['sum'] / tot * 100:.0f}%) across {int(r['size'])} transactions")
    return {"answer": "\n".join(lines), "data": {"categories": [{"category": c, "amount": float(r['sum'])} for c, r in cat.iterrows()]}}


def i_new_merchants(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    if re.search(r"how many", q.lower()):
        return i_new_merchant_count(q, ctx, s)
    ref = ctx.ref
    first = ctx.debits.groupby("merchant")["ts"].min()
    start_month = ctx.months[0]
    recent_start = pd.Timestamp(ctx.end) - pd.Timedelta(days=30)
    new = first[(first >= recent_start) & (first.dt.strftime("%Y-%m") != start_month)]
    if new.empty:
        return {"answer": "You haven't used any new merchants in the last 30 days of your data.", "data": None}
    rows = []
    for m, ts in new.sort_values(ascending=False).items():
        g = ctx.debits[ctx.debits["merchant"] == m]
        rows.append((m, ts, float(g["amount"].sum()), int(len(g)), int(g["risk_score"].max())))
    lines = [f"You've transacted with **{len(rows)} merchant{'s' if len(rows) != 1 else ''} for the first time** in the last 30 days (since {recent_start.date().isoformat()}):", ""]
    for m, ts, amt, n, risk in rows[:12]:
        lines.append(f"• {m} — first seen {ts.strftime('%d %b')}, {inr(amt)} over {n} transaction{'s' if n != 1 else ''}, highest risk {risk}")
    return {"answer": "\n".join(lines), "data": None}


def i_recurring(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    rec = recurring_payments(ctx.debits, pd.Timestamp(ctx.end))
    if not rec:
        return {"answer": "I couldn't find any payments that repeat on a regular schedule yet. I need at least three occurrences at a steady interval.", "data": None}
    monthly_cost = sum(r["annual_cost"] for r in rec if r["active"]) / 12
    lines = [f"I found **{len(rec)} recurring payments** (about **{inr(monthly_cost)}/month**, {inr(monthly_cost * 12)}/year for active ones):", ""]
    for r in rec[:12]:
        extra = f" ⚠ latest charge {inr(r['last_amount'])} is {r['price_change_pct']:+.0f}% vs usual" if r["price_change_pct"] else ""
        lines.append(f"• {r['merchant']} — {inr(r['amount'])} {r['cadence'].lower()}, next around {r['next_expected']}{extra}")
    return {"answer": "\n".join(lines), "data": None}


def i_trend(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    months = ctx.months[-4:]
    if len(months) < 2:
        return {"answer": "I need at least two months of data to describe a trend.", "data": None}
    partial = ctx.last_day < pd.Timestamp(ctx.end).days_in_month
    lines = ["Here is how your spending has moved:", ""]
    prev_total = None
    totals = {}
    for m in months:
        is_partial = partial and m == ctx.ref
        t = float(ctx.month_debits(m)["amount"].sum())
        totals[m] = t
        note = f" (partial, through day {ctx.last_day})" if is_partial else ""
        chg = ""
        if prev_total and not is_partial:
            chg = f" ({(t - prev_total) / prev_total * 100:+.0f}% vs previous month)"
        lines.append(f"• {ctx.label(m)}: {inr(t)}{note}{chg}")
        prev_total = t if not is_partial else prev_total
    last_full = [m for m in months if not (partial and m == ctx.ref)]
    if len(last_full) >= 2:
        a, b = last_full[0], last_full[-1]
        ca = ctx.month_debits(a).groupby("category")["amount"].sum()
        cb = ctx.month_debits(b).groupby("category")["amount"].sum()
        d = cb.sub(ca, fill_value=0).sort_values()
        lines += ["", f"**Category movement, {ctx.label(a)} → {ctx.label(b)}:**"]
        for c, v in list(d.tail(2)[::-1].items()) + list(d.head(2).items()):
            if abs(v) >= 1:
                lines.append(f"• {c}: {'+' if v > 0 else '-'}{inr(abs(float(v)))}")
    return {"answer": "\n".join(lines), "data": {"monthly": totals}}


def i_summary(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    m, day, label = _scope_month(q, ctx)
    if m.startswith("none:"):
        return {"answer": f"I have no transactions for {label}.", "data": None}
    d = ctx.debits if m == "all" else ctx.month_debits(m, day)
    c = ctx.credits if m == "all" else ctx.credits[ctx.credits["month"] == m]
    spend, inc = float(d["amount"].sum()), float(c["amount"].sum())
    lines = [f"**Summary {('for ' + label) if m != 'all' else label}:**", "",
             f"• Spending: {inr(spend)} across {len(d)} transactions (average {inr(float(d['amount'].mean()) if len(d) else 0)})",
             f"• Income: {inr(inc)}",
             f"• Net cash flow: {inr(inc - spend)}"]
    fl = d[d["risk_score"] >= 61]
    lines.append(f"• Potentially suspicious (risk 61+): {len(fl)}")
    return {"answer": "\n".join(lines), "data": None}


def i_entity(q: str, ctx: Ctx, s: Session) -> Optional[Dict[str, Any]]:
    ql = q.lower()
    merchants = sorted(set(ctx.debits["merchant"]), key=len, reverse=True)
    hit_m = next((m for m in merchants if len(m) >= 3 and re.search(rf"\b{re.escape(m.lower())}\b", ql)), None)
    cats = sorted(set(ctx.debits["category"]), key=len, reverse=True)
    hit_c = next((c for c in cats if re.search(rf"\b{re.escape(c.lower())}\b", ql)), None)
    if not hit_m and not hit_c:
        return None
    m, day, label = _scope_month(q, ctx)
    if m.startswith("none:"):
        return {"answer": f"I have no transactions for {label}.", "data": None}
    base = ctx.debits if m == "all" else ctx.month_debits(m, day)
    scope = label if m == "all" else f"in {label}"
    if hit_m:
        g = base[base["merchant"] == hit_m]
        life = ctx.debits[ctx.debits["merchant"] == hit_m]
        if g.empty:
            return {"answer": f"I don't see any transactions with **{hit_m}** {scope}. Overall you have {len(life)} with them.", "data": None}
        lines = [f"You spent **{inr(float(g['amount'].sum()))}** at **{hit_m}** {scope} across {len(g)} transaction{'s' if len(g) != 1 else ''} "
                 f"(average {inr(float(g['amount'].mean()))}, largest {inr(float(g['amount'].max()))}).",
                 f"All-time: {len(life)} transactions, first seen {life['ts'].min().strftime('%d %b %Y')}."]
        return {"answer": "\n".join(lines), "data": None}
    g = base[base["category"] == hit_c]
    if g.empty:
        return {"answer": f"I don't see any **{hit_c}** spending {scope}.", "data": None}
    top = g.groupby("merchant")["amount"].sum().sort_values(ascending=False).head(3)
    lines = [f"You spent **{inr(float(g['amount'].sum()))}** on **{hit_c}** {scope} across {len(g)} transactions "
             f"({float(g['amount'].sum()) / float(base['amount'].sum()) * 100:.0f}% of spending).",
             "Top merchants: " + ", ".join(f"{k} ({inr(float(v))})" for k, v in top.items())]
    return {"answer": "\n".join(lines), "data": None}


def i_stats(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    m, day, label = _scope_month(q, ctx)
    d = ctx.debits if m == "all" else ctx.month_debits(m, day)
    if d.empty:
        return {"answer": "No spending transactions in that period.", "data": None}
    return {"answer": f"In {label}: **{len(d)}** transactions, average **{inr(float(d['amount'].mean()))}**, median {inr(float(d['amount'].median()))}, largest {inr(float(d['amount'].max()))}.", "data": None}


# ----------------------------------------------------------------- V2 intents
def _txn_lines(d: pd.DataFrame, s: Session, n_reasons: int = 1) -> List[str]:
    reasons = _reasons_for(d["id"].tolist(), s, n_reasons)
    lines: List[str] = []
    for _, r in d.iterrows():
        lines.append("\u2022 " + _row_line(r))
        for t in reasons.get(int(r["id"]), []):
            lines.append("    \u21b3 " + t)
    return lines


def i_highest_risk(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    d = ctx.debits.sort_values(["risk_score", "ts"], ascending=[False, False]).head(7)
    d = d[d["risk_score"] > 0]
    if d.empty:
        return {"answer": "None of your transactions have a non-zero risk score yet.", "data": None}
    lines = ["Your highest-risk transactions (higher = more unusual for *you*; not confirmed fraud):", ""] + _txn_lines(d, s, 2)
    return {"answer": "\n".join(lines), "data": {"transaction_ids": d["id"].tolist()}}


def i_why_flagged(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    from ..db.models import Transaction

    ql = q.lower()
    merchants = sorted(set(ctx.debits["merchant"]), key=len, reverse=True)
    hit = next((m for m in merchants if len(m) >= 3 and re.search(rf"\b{re.escape(m.lower())}\b", ql)), None)
    flagged = ctx.debits[ctx.debits["risk_score"] >= 31]
    pool = flagged[flagged["merchant"] == hit] if hit else flagged
    if hit and pool.empty:
        return {"answer": f"I don't see any flagged transaction at **{hit}**.", "data": None}
    if pool.empty:
        return {"answer": "You have no flagged transactions, so there is nothing to explain.", "data": None}
    row = pool.sort_values(["risk_score", "ts"], ascending=[False, False]).iloc[0] if (hit or "highest" in ql) else pool.sort_values("ts").iloc[-1]
    t = s.get(Transaction, int(row["id"]))
    a = (t.analysis or {}) if t else {}
    lines = [f"**{row['merchant']}** \u00b7 {inr(row['amount'])} on {row['ts'].strftime('%d %b %Y, %I:%M %p').lstrip('0')} was scored **{int(row['risk_score'])}/100 ({row['risk_level']})**:", ""]
    for r in [x for x in a.get("reasons", []) if x["code"] != "LEARNING"]:
        lines.append("\u2022 " + r["text"])
    pts = [f for f in a.get("factors", []) if f["points"] >= 1]
    if pts:
        lines += ["", "**Score breakdown:** " + ", ".join(f"{f['label']} +{f['points']:.0f}" for f in sorted(pts, key=lambda f: -f["points"]))]
    return {"answer": "\n".join(lines), "data": {"transaction_ids": [int(row["id"])]}}


def i_similar_suspicious(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    flagged = ctx.debits[ctx.debits["risk_score"] >= 31].sort_values("ts")
    if flagged.empty:
        return {"answer": "You have no flagged transactions, so there are no similar ones either.", "data": None}
    ref = flagged.iloc[-1]
    ql = q.lower()
    for m in sorted(set(flagged["merchant"]), key=len, reverse=True):
        if re.search(rf"\b{re.escape(m.lower())}\b", ql):
            ref = flagged[flagged["merchant"] == m].iloc[-1]
            break
    others = flagged[flagged["id"] != ref["id"]]
    sim = others[(others["merchant"] == ref["merchant"]) | ((others["category"] == ref["category"]) & (others["location"] == ref["location"]))
                 | ((others["category"] == ref["category"]) & others["amount"].between(ref["amount"] * 0.5, ref["amount"] * 2))].tail(6)
    if sim.empty:
        return {"answer": f"I found no earlier flagged transactions similar to **{ref['merchant']}** ({inr(ref['amount'])}).", "data": None}
    lines = [f"Flagged transactions similar to **{ref['merchant']}** ({inr(ref['amount'])}, {ref['category']}):", ""] + _txn_lines(sim, s, 1)
    return {"answer": "\n".join(lines), "data": {"transaction_ids": sim["id"].tolist()}}


def i_new_merchant_count(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    m, day, label = _scope_month(q, ctx)
    if m == "all" or m.startswith("none:"):
        m, day, label = ctx.ref, None, ctx.label(ctx.ref)
    first = ctx.debits.groupby("merchant")["ts"].min()
    new = first[first.dt.strftime("%Y-%m") == m]
    if m == ctx.months[0]:
        return {"answer": "That is the first month of your data, so every merchant is new \u2014 I can't separate new from familiar ones.", "data": None}
    names = list(new.sort_values().index)
    prev_m = ctx.prev(m)
    prev_n = int((first.dt.strftime("%Y-%m") == prev_m).sum()) if prev_m else None
    lines = [f"You used **{len(names)} new merchant{'s' if len(names) != 1 else ''}** in {label}" + (f" (vs {prev_n} the month before)." if prev_n is not None else ".")]
    if names:
        lines.append("")
        for n in names[:10]:
            g = ctx.debits[ctx.debits["merchant"] == n]
            lines.append(f"\u2022 {n} \u2014 {inr(float(g['amount'].sum()))}, highest risk {int(g['risk_score'].max())}")
    return {"answer": "\n".join(lines), "data": None}


def i_normal_spending(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    from .profile_store import load_profile

    p = load_profile(s)
    if not p or not p.get("ready"):
        return {"answer": "I haven't built your behavioural profile yet.", "data": None}
    th = p.get("typical_hours")
    wd = p.get("weekday_pattern", {})
    cats = ", ".join(f"{c['category']} ({c['share_of_spend'] * 100:.0f}% of spend)" for c in p["categories"][:4])
    lines = ["**What normal looks like for you** (from your confirmed behaviour):", "",
             f"\u2022 Typical transaction: **{inr(p['median_amount'])}** (95% are under {inr(p['p95_amount'])})",
             f"\u2022 About **{p['avg_transactions_per_week']}** transactions a week, {p['avg_transactions_per_active_day']} on an active day",
             f"\u2022 Average monthly spending: {inr(p['avg_monthly_spend'])}",
             f"\u2022 Top categories: {cats}"]
    if th:
        lines.append(f"\u2022 You usually spend between {th['from']}:00 and {th['to'] + 1}:00")
    if wd:
        lines.append(f"\u2022 {wd['weekend_share_of_txns'] * 100:.0f}% of your transactions happen on weekends")
    lines.append(f"\u2022 {p['n_merchants']} known merchants; {p.get('new_merchants_last_30d', 0)} new in the last 30 days")
    return {"answer": "\n".join(lines), "data": None}


def i_unusual_for_me(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    cutoff = ctx.end - pd.Timedelta(days=30)
    d = ctx.debits[(ctx.debits["risk_score"] >= 31) & (ctx.debits["ts"] > cutoff)].sort_values("risk_score", ascending=False).head(8)
    if d.empty:
        return {"answer": "Nothing in the last 30 days looks unusual compared with your normal behaviour.", "data": None}
    lines = [f"Transactions in the last 30 days that are unusual *for you*:", ""] + _txn_lines(d, s, 1)
    return {"answer": "\n".join(lines), "data": {"transaction_ids": d["id"].tolist()}}


def i_behaviour_changed(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    ch = behaviour_changes(ctx.df)
    if not ch:
        return {"answer": "I need at least ~4 months of history to say whether your behaviour has changed.", "data": None}
    unit = {"inr": lambda v: inr(v), "pct": lambda v: f"{v:.0f}%", "count": lambda v: f"{v:.1f}"}
    notable = [c for c in ch if c["notable"]]
    lines = ["**Last 30 days vs the previous 90 days:**", ""]
    for c in ch:
        arrow = "" if c["change_pct"] is None else f" ({c['change_pct']:+.0f}%)"
        flag = " \u2190 notable" if c["notable"] else ""
        lines.append(f"\u2022 {c['label']}: {unit[c['unit']](c['current'])} vs {unit[c['unit']](c['baseline'])}{arrow}{flag}")
    lines.append("")
    lines.append(f"{len(notable)} measure{'s' if len(notable) != 1 else ''} moved by 25% or more." if notable else "Nothing moved by more than 25%: your behaviour is steady.")
    return {"answer": "\n".join(lines), "data": None}


def i_sub_increase(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    rec = recurring_payments(ctx.debits, pd.Timestamp(ctx.end))
    up = [r for r in rec if r["price_change_pct"] and r["price_change_pct"] > 0]
    if not up:
        return {"answer": "None of your recurring payments has gone up in price in the latest charge.", "data": None}
    lines = ["Recurring payments whose latest charge is higher than usual:", ""]
    for r in up:
        lines.append(f"\u2022 {r['merchant']}: {inr(r['last_amount'])} vs usual {inr(r['amount'])} ({r['price_change_pct']:+.0f}%) on {r['last_date']}")
    lines.append("\nIf you didn't expect a price rise, check with the provider.")
    return {"answer": "\n".join(lines), "data": None}


def i_category_increase(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    prev = ctx.prev(ctx.ref)
    if not prev:
        return {"answer": "I need two months of data to compare categories.", "data": None}
    partial = ctx.last_day < pd.Timestamp(ctx.end).days_in_month
    day = ctx.last_day if partial else None
    cc = ctx.month_debits(ctx.ref, day).groupby("category")["amount"].sum()
    oc = ctx.month_debits(prev, day).groupby("category")["amount"].sum()
    delta = cc.sub(oc, fill_value=0).sort_values(ascending=False)
    up = delta[delta > 0].head(5)
    if up.empty:
        return {"answer": "No category is higher than in the previous period.", "data": None}
    lines = [f"Categories that increased most in {ctx.label(ctx.ref)} vs {'the same days of ' if partial else ''}{ctx.label(prev)}:", ""]
    for c, v in up.items():
        o = float(oc.get(c, 0))
        lines.append(f"\u2022 {c}: +{inr(float(v))} ({inr(o)} \u2192 {inr(float(cc.get(c, 0)))})")
    return {"answer": "\n".join(lines), "data": None}


def i_spend_most(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    m, day, label = _scope_month(q, ctx)
    if m.startswith("none:"):
        return {"answer": f"I have no transactions for {label}.", "data": None}
    d = ctx.debits if m == "all" else ctx.month_debits(m, day)
    tot = float(d["amount"].sum())
    cat = d.groupby("category")["amount"].sum().sort_values(ascending=False).head(4)
    mer = d.groupby("merchant")["amount"].sum().sort_values(ascending=False).head(4)
    lines = [f"You're spending the most on ({label}, total {inr(tot)}):", "", "**Categories**"]
    lines += [f"\u2022 {c}: {inr(float(v))} ({v / tot * 100:.0f}%)" for c, v in cat.items()]
    lines += ["", "**Merchants**"] + [f"\u2022 {c}: {inr(float(v))}" for c, v in mer.items()]
    return {"answer": "\n".join(lines), "data": None}


def i_health(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    rec = recurring_payments(ctx.debits, pd.Timestamp(ctx.end))
    h = financial_health(ctx.df.drop(columns=["month"]), rec)
    if not h.get("ready"):
        return {"answer": "Not enough data to compute a financial health score.", "data": None}
    lines = [f"Your **financial health score is {h['score']}/100 ({h['label']})** \u2014 separate from fraud risk.", ""]
    lines += [f"\u2022 {c['label']}: {c['score']}/100 \u2014 {c['detail']}" for c in h["components"]]
    lines.append(f"\nBased on {', '.join(h['basis_months'])}: income {inr(h['income'])}/month, expenses {inr(h['expenses'])}/month.")
    return {"answer": "\n".join(lines), "data": None}


def i_patterns(q: str, ctx: Ctx, s: Session) -> Dict[str, Any]:
    from .alert_engine import open_pattern_alerts

    pats = open_pattern_alerts(s)
    if not pats:
        return {"answer": "No multi-transaction pattern alerts are open right now.", "data": None}
    lines = [f"**{len(pats)} open pattern alert{'s' if len(pats) != 1 else ''}:**", ""]
    for a in pats[:8]:
        lines.append(f"\u2022 [{a.level}] {a.title.replace('Pattern alert: ', '')} \u2014 {a.summary}")
    return {"answer": "\n".join(lines), "data": None}


INTENTS: List[Tuple[str, List[str], Callable[[str, Ctx, Session], Optional[Dict[str, Any]]]]] = [
    ("health", [r"financial health", r"health score", r"savings rate", r"am i saving"], i_health),
    ("patterns", [r"pattern", r"burst", r"rapid"], i_patterns),
    ("why_flagged", [r"why (was|is|were).*(flag|suspicious|risky|unusual|high)", r"explain.*(flag|risk|alert)"], i_why_flagged),
    ("similar_suspicious", [r"similar.*(suspicious|flagged|unusual)", r"(suspicious|flagged).*(before|similar|earlier)", r"have i had.*(suspicious|flagged)"], i_similar_suspicious),
    ("highest_risk", [r"highest.?risk", r"riskiest", r"most risky", r"top risk"], i_highest_risk),
    ("largest_unusual", [r"largest.*unusual", r"biggest.*unusual", r"unusual.*(largest|biggest)", r"largest.*(flagged|suspicious)"], i_largest_unusual),
    ("unusual_for_me", [r"unusual for me", r"what.*unusual", r"anything unusual"], i_unusual_for_me),
    ("sub_increase", [r"(subscription|recurring).*(increas|more expensive|price|cost|higher)", r"(increas|price).*(subscription|recurring)"], i_sub_increase),
    ("category_increase", [r"categor.*(increas|grew|up|more)", r"(increas|grew).*categor"], i_category_increase),
    ("spend_most", [r"spending the most", r"spend.*the most", r"where.*(spend|money).*(most|go)"], i_spend_most),
    ("behaviour", [r"behaviou?r", r"normal spending", r"what.*normal", r"typical spending", r"my usual"], None),  # resolved below
    ("why_more", [r"why.*(spend|spent).*more", r"spend.*(more|higher)", r"why.*(higher|increase)", r"spending.*(up|increase|jump)"], i_why_more),
    ("suspicious", [r"suspicious", r"flagged", r"fraud", r"alert", r"unusual transaction", r"anomal", r"don'?t recogni[sz]e", r"unauthori[sz]ed"], i_suspicious),
    ("new_merchants", [r"never used", r"new merchant", r"first time", r"haven'?t used", r"unfamiliar merchant", r"new (shop|store|vendor)"], i_new_merchants),
    ("recurring", [r"subscription", r"recurring", r"auto.?debit", r"standing", r"repeat(ing)? (payment|charge)"], i_recurring),
    ("trend", [r"last \d+ months", r"past \d+ months", r"changed", r"trend", r"over time", r"month over month", r"compare.*month"], i_trend),
    ("categories", [r"categor", r"where.*(money|spend).*go", r"biggest.*spend", r"top.*spend"], i_categories),
    ("summary", [r"summary", r"overview", r"income", r"cash ?flow", r"saved", r"savings", r"how am i doing", r"net "], i_summary),
    ("stats", [r"average", r"how many transactions", r"number of transactions", r"median"], i_stats),
]


def _behaviour_router(q: str, ctx: Ctx, s: Session) -> Optional[Dict[str, Any]]:
    ql = q.lower()
    if re.search(r"(chang|differ|shift|different)", ql):
        return i_behaviour_changed(q, ctx, s)
    return i_normal_spending(q, ctx, s)


INTENTS = [(n, p, (_behaviour_router if f is None else f)) for n, p, f in INTENTS]


def answer_question(session: Session, question: str, user_id: str = config.DEFAULT_USER) -> Dict[str, Any]:
    q = (question or "").strip()
    if not q:
        return {"answer": "Ask me something about your transactions — for example “Show me suspicious transactions”.", "intent": "empty",
                "suggestions": SUGGESTIONS, "data": None}
    df = repo.transactions_df(session, user_id)
    if df.empty:
        return {"answer": "There's no transaction data yet. Upload a CSV or load the sample dataset first and I can answer questions about it.",
                "intent": "no_data", "suggestions": [], "data": None}
    ctx = Ctx(df)
    ql = q.lower()
    result: Optional[Dict[str, Any]] = None
    intent = "unknown"
    for name, patterns, fn in INTENTS:
        if any(re.search(p, ql) for p in patterns):
            result, intent = fn(q, ctx, session), name
            break
    if result is None:
        result = i_entity(q, ctx, session)
        intent = "entity" if result else "unknown"
    if result is None:
        return {
            "answer": ("I can't answer that from your transaction data. I can only report on things I can compute from your uploaded transactions "
                       "— spending, categories, merchants, subscriptions, trends and risk alerts — and I won't guess beyond them.\n\nTry one of the suggestions below."),
            "intent": "unknown", "suggestions": SUGGESTIONS, "data": None, "source_note": ctx.footer(),
        }
    result.update(intent=intent, suggestions=[], source_note=ctx.footer())
    return result
