"""Normalisation: messy bank/card rows -> clean ``NormalisedTransaction`` objects.

Handles different column names, debit/credit column pairs, signed amounts,
currency symbols/commas, Cr/Dr suffixes, mixed date formats and missing fields.
Rows that cannot be understood are *rejected with a reason* rather than silently
dropped.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from datetime import datetime, time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

from ..domain import NormalisedTransaction
from .categorizer import clean_merchant, infer_category, normalise_category
from .validation import assert_no_credentials

ALIASES = {
    "date": ["date", "transaction date", "txn date", "trans date", "value date", "posting date", "posted date", "booking date", "timestamp", "datetime", "date time"],
    "time": ["time", "txn time", "transaction time"],
    "merchant": ["merchant", "merchant name", "payee", "beneficiary", "vendor", "counterparty", "name"],
    "description": ["description", "narration", "details", "remarks", "particulars", "transaction details", "memo", "note"],
    "amount": ["amount", "transaction amount", "txn amount", "amt", "value"],
    "debit": ["debit", "withdrawal", "withdrawals", "debit amount", "withdrawal amt", "dr amount"],
    "credit": ["credit", "deposit", "deposits", "credit amount", "deposit amt", "cr amount"],
    "type": ["transaction type", "txn type", "type", "mode", "payment mode", "channel", "payment method"],
    "direction": ["dr/cr", "dr cr", "cr/dr", "debit/credit", "credit/debit", "direction", "dr or cr"],
    "category": ["category", "spending category", "txn category"],
    "location": ["location", "city", "place", "merchant location", "country"],
    "id": ["id", "transaction id", "txn id", "reference", "reference no", "ref no", "utr", "reference number"],
}

_DEBIT_WORDS = {"debit", "dr", "d", "withdrawal", "expense", "out", "spent"}
_CREDIT_WORDS = {"credit", "cr", "c", "deposit", "income", "in", "received"}

TYPE_SYNONYMS = {
    "upi": "UPI", "card": "Card", "credit card": "Card", "debit card": "Card", "pos": "Card", "ecom": "Card",
    "online": "Card", "net banking": "Net Banking", "netbanking": "Net Banking", "internet banking": "Net Banking",
    "atm": "ATM", "auto-debit": "Auto-debit", "auto debit": "Auto-debit", "autodebit": "Auto-debit",
    "nach": "Auto-debit", "ecs": "Auto-debit", "standing instruction": "Auto-debit", "si": "Auto-debit",
    "mandate": "Auto-debit", "neft": "Transfer", "imps": "Transfer", "rtgs": "Transfer", "transfer": "Transfer",
    "wire": "Transfer", "cash": "Cash", "cheque": "Cheque", "check": "Cheque",
}

MAX_REASONABLE_AMOUNT = 1e9


class NormalisationError(ValueError):
    pass


def _canon_col(c: Any) -> str:
    return re.sub(r"\s+", " ", str(c).replace("_", " ").replace("\ufeff", "").replace(".", "").strip().lower())


def map_columns(columns: Iterable[Any]) -> Dict[str, str]:
    """canonical field -> original column name (first alias match wins)."""
    cols = {_canon_col(c): c for c in columns}
    mapping: Dict[str, str] = {}
    for field, aliases in ALIASES.items():
        for a in aliases:
            if a in cols and cols[a] not in mapping.values():
                mapping[field] = cols[a]
                break
    return mapping


def parse_amount(value: Any) -> Optional[Tuple[float, Optional[str]]]:
    """Return (signed_amount, direction_hint) or None if empty/unparseable."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return float(value), None
    s = str(value).strip()
    if not s or s.lower() in {"nan", "none", "null", "-", "--"}:
        return None
    hint = None
    low = s.lower()
    m = re.search(r"(?:\s|\d|\))(cr|dr)\.?$", low)
    if m:
        hint = "credit" if m.group(1) == "cr" else "debit"
        low = low[: m.start(1)]
    negative = False
    if low.startswith("(") and low.endswith(")"):
        negative, low = True, low[1:-1]
    low = re.sub(r"(₹|rs\.?|inr|usd|\$|€|£)", "", low)
    low = low.replace(",", "").replace(" ", "")
    if low.startswith("-"):
        negative, low = True, low[1:]
    elif low.startswith("+"):
        low = low[1:]
    if low.endswith("-"):
        negative, low = True, low[:-1]
    try:
        val = float(low)
    except ValueError:
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return (-val if negative else val), hint


_DATE_PART_RE = re.compile(r"^\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})")
_TIME_IN_STRING_RE = re.compile(r"\d{1,2}:\d{2}")


def detect_dayfirst(date_strings: Iterable[str]) -> bool:
    """dd/mm vs mm/dd: decide from unambiguous values; default to day-first (India)."""
    first_gt12 = second_gt12 = False
    for s in date_strings:
        m = _DATE_PART_RE.match(str(s))
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        first_gt12 |= a > 12
        second_gt12 |= b > 12
    if second_gt12 and not first_gt12:
        return False
    return True


def parse_datetime(date_val: Any, time_val: Any, dayfirst: bool) -> Tuple[datetime, bool]:
    """Return (timestamp, has_time)."""
    if date_val is None or (isinstance(date_val, float) and math.isnan(date_val)) or str(date_val).strip() == "":
        raise NormalisationError("missing date")
    ds = str(date_val).strip()
    iso = bool(re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", ds))
    try:
        ts = pd.to_datetime(ds, dayfirst=(dayfirst and not iso), errors="raise")
    except Exception:
        raise NormalisationError(f"unparseable date '{ds}'")
    if pd.isna(ts):
        raise NormalisationError(f"unparseable date '{ds}'")
    ts = ts.to_pydatetime()
    if ts.tzinfo is not None:
        ts = ts.replace(tzinfo=None)
    has_time = bool(_TIME_IN_STRING_RE.search(ds))
    if time_val is not None and str(time_val).strip() and str(time_val).strip().lower() != "nan":
        try:
            t = pd.to_datetime(str(time_val).strip(), errors="raise")
            ts = datetime.combine(ts.date(), time(t.hour, t.minute, t.second))
            has_time = True
        except Exception:
            pass
    if ts.year < 1990 or ts.year > 2100:
        raise NormalisationError(f"implausible date '{ds}'")
    return ts, has_time


def infer_txn_type(explicit: Any, description: str, merchant: str) -> str:
    if explicit is not None and str(explicit).strip() and str(explicit).strip().lower() != "nan":
        key = str(explicit).strip().lower()
        if key in TYPE_SYNONYMS:
            return TYPE_SYNONYMS[key]
        for k, v in TYPE_SYNONYMS.items():
            if k in key:
                return v
    hay = f"{description} {merchant}".lower()
    for needle, label in (
        ("upi", "UPI"), ("atm", "ATM"), ("nach", "Auto-debit"), ("ecs", "Auto-debit"), ("ach d", "Auto-debit"),
        ("autopay", "Auto-debit"), ("neft", "Transfer"), ("imps", "Transfer"), ("rtgs", "Transfer"),
        ("pos ", "Card"), ("ecom", "Card"), ("card", "Card"),
    ):
        if needle in hay:
            return label
    return "Other"


def make_dedupe_key(ts: datetime, amount: float, merchant: str, direction: str, occurrence: int, external_id: Optional[str]) -> str:
    if external_id:
        raw = f"id:{external_id}"
    else:
        raw = f"{ts.isoformat()}|{amount:.2f}|{merchant.lower()}|{direction}|{occurrence}"
    return hashlib.sha1(raw.encode()).hexdigest()


def _clean_str(v: Any) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else s


def normalise_batch(
    records: List[Dict[str, Any]], source: str = "csv"
) -> Tuple[List[NormalisedTransaction], List[Dict[str, Any]], List[str]]:
    """Normalise a batch of raw dict records.

    Returns (transactions, rejected_rows, warnings).
    ``rejected_rows`` items look like ``{"row": 7, "reason": "missing amount"}``.
    """
    warnings: List[str] = []
    if not records:
        return [], [], ["No rows found"]

    assert_no_credentials([k for k in records[0].keys() if not str(k).startswith("__")])
    mapping = map_columns(records[0].keys())
    if "date" not in mapping:
        raise NormalisationError("Could not find a date column (expected something like 'Date' or 'Transaction Date').")
    if not any(k in mapping for k in ("amount", "debit", "credit")):
        raise NormalisationError("Could not find an amount column (expected 'Amount', or 'Debit'/'Credit').")
    if not any(k in mapping for k in ("merchant", "description")):
        raise NormalisationError("Could not find a merchant or description column.")

    def get(rec: Dict[str, Any], field: str) -> Any:
        col = mapping.get(field)
        return rec.get(col) if col else None

    dayfirst = detect_dayfirst(str(get(r, "date")) for r in records if get(r, "date") is not None)

    # pass 1: parse
    parsed: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for i, rec in enumerate(records, start=1):
        row_no = rec.get("__row__", i + 1)  # +1: header is row 1 for CSV
        try:
            ts, has_time = parse_datetime(get(rec, "date"), get(rec, "time"), dayfirst)
            signed: Optional[float] = None
            hint: Optional[str] = None
            if "amount" in mapping:
                pa = parse_amount(get(rec, "amount"))
                if pa:
                    signed, hint = pa
            if signed is None and ("debit" in mapping or "credit" in mapping):
                d = parse_amount(get(rec, "debit")) if "debit" in mapping else None
                c = parse_amount(get(rec, "credit")) if "credit" in mapping else None
                if d and abs(d[0]) > 0:
                    signed, hint = abs(d[0]), "debit"
                elif c and abs(c[0]) > 0:
                    signed, hint = abs(c[0]), "credit"
            if signed is None:
                raise NormalisationError("missing or unparseable amount")
            if signed == 0:
                raise NormalisationError("zero amount")
            if abs(signed) > MAX_REASONABLE_AMOUNT:
                raise NormalisationError("implausibly large amount")

            direction: Optional[str] = hint
            for fld in ("direction", "type"):
                v = _clean_str(get(rec, fld)).lower()
                if v in _DEBIT_WORDS and direction is None:
                    direction = "debit"
                elif v in _CREDIT_WORDS and direction is None:
                    direction = "credit"
            raw_merchant = _clean_str(get(rec, "merchant")) or _clean_str(get(rec, "description"))
            description = _clean_str(get(rec, "description"))
            if not raw_merchant:
                raise NormalisationError("missing merchant/description")
            parsed.append(
                dict(row=row_no, ts=ts, has_time=has_time, signed=signed, direction=direction,
                     raw_merchant=raw_merchant, description=description, rec=rec)
            )
        except NormalisationError as e:
            rejected.append({"row": row_no, "reason": str(e)})

    if not parsed:
        return [], rejected, warnings

    # pass 2: resolve direction using batch-level conventions
    unresolved = [p for p in parsed if p["direction"] is None]
    if unresolved:
        has_negative = any(p["signed"] < 0 for p in parsed)
        for p in unresolved:
            if has_negative:
                p["direction"] = "debit" if p["signed"] < 0 else "credit"
            else:
                # all positive: assume spending unless the narrative clearly says income
                hay = f"{p['raw_merchant']} {p['description']}".lower()
                cat = normalise_category(get(p["rec"], "category")) or ""
                income_like = cat in ("Income", "Refund") or any(
                    w in hay for w in ("salary", "payroll", "interest credit", "refund", "reversal", "credited", "cashback", "dividend")
                )
                p["direction"] = "credit" if income_like else "debit"
        warnings.append("No explicit debit/credit marker found; direction inferred from signs and descriptions.")

    # pass 3: build normalised transactions
    out: List[NormalisedTransaction] = []
    occurrences: Counter = Counter()
    for p in parsed:
        rec = p["rec"]
        merchant = clean_merchant(p["raw_merchant"])
        direction = p["direction"]
        amount = abs(p["signed"])
        category = normalise_category(get(rec, "category")) or infer_category(merchant, p["description"], direction)
        if direction == "credit" and category not in ("Income", "Refund", "Investments", "Transfers"):
            category = "Income" if category == "Other" else category
        txn_type = infer_txn_type(get(rec, "type"), p["description"], p["raw_merchant"])
        if _clean_str(get(rec, "type")).lower() in _DEBIT_WORDS | _CREDIT_WORDS:
            txn_type = infer_txn_type(None, p["description"], p["raw_merchant"])
        location = _clean_str(get(rec, "location")) or None
        ext = _clean_str(get(rec, "id")) or None
        base = (p["ts"], round(amount, 2), merchant.lower(), direction)
        occurrences[base] += 1
        out.append(
            NormalisedTransaction(
                ts=p["ts"], has_time=p["has_time"], merchant=merchant, raw_merchant=p["raw_merchant"][:300],
                description=p["description"][:500], amount=round(amount, 2), direction=direction,
                txn_type=txn_type, category=category, location=location, external_id=ext, source=source,
                dedupe_key=make_dedupe_key(p["ts"], amount, merchant, direction, occurrences[base] - 1, ext),
            )
        )
    return out, rejected, warnings
