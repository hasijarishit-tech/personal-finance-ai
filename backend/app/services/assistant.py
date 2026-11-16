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
from .dashboard import recurring_payments

SUGGESTIONS = [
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


INTENTS: List[Tuple[str, List[str], Callable[[str, Ctx, Session], Optional[Dict[str, Any]]]]] = [
    ("largest_unusual", [r"largest.*unusual", r"biggest.*unusual", r"unusual.*(largest|biggest)", r"largest.*(flagged|suspicious)"], i_largest_unusual),
    ("why_more", [r"why.*(spend|spent).*more", r"spend.*(more|higher)", r"why.*(higher|increase)", r"spending.*(up|increase|jump)"], i_why_more),
    ("suspicious", [r"suspicious", r"flagged", r"fraud", r"alert", r"unusual transaction", r"anomal", r"don'?t recogni[sz]e", r"unauthori[sz]ed"], i_suspicious),
    ("new_merchants", [r"never used", r"new merchant", r"first time", r"haven'?t used", r"unfamiliar merchant", r"new (shop|store|vendor)"], i_new_merchants),
    ("recurring", [r"subscription", r"recurring", r"auto.?debit", r"standing", r"repeat(ing)? (payment|charge)"], i_recurring),
    ("trend", [r"last \d+ months", r"past \d+ months", r"changed", r"trend", r"over time", r"month over month", r"compare.*month"], i_trend),
    ("categories", [r"categor", r"where.*(money|spend).*go", r"biggest.*spend", r"top.*spend"], i_categories),
    ("summary", [r"summary", r"overview", r"income", r"cash ?flow", r"saved", r"savings", r"how am i doing", r"net "], i_summary),
    ("stats", [r"average", r"how many transactions", r"number of transactions", r"median"], i_stats),
]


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
