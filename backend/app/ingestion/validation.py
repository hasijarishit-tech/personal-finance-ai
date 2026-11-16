"""Event validation - the first stage of the real-time pipeline.

Rejects malformed events *and* anything that looks like credentials. This application
must never receive bank passwords, UPI PINs, card CVVs, OTPs or tokens, so events/CSVs
carrying such fields are refused outright rather than silently ignored.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable

FORBIDDEN_FIELDS = {
    "password", "passwd", "pwd", "pin", "upi pin", "upipin", "mpin", "cvv", "cvc", "cvv2", "otp", "card number",
    "cardnumber", "card no", "pan", "secret", "token", "access token", "api key", "apikey", "credentials", "login",
    "username", "net banking password", "security answer",
}

MAX_MERCHANT = 200
MAX_DESCRIPTION = 500


class EventValidationError(ValueError):
    pass


def _canon(k: Any) -> str:
    return re.sub(r"[\s_\-]+", " ", str(k).strip().lower())


def assert_no_credentials(keys: Iterable[Any]) -> None:
    bad = sorted({str(k) for k in keys if _canon(k) in FORBIDDEN_FIELDS})
    if bad:
        raise EventValidationError(
            f"Refusing input that contains sensitive field(s): {', '.join(bad)}. "
            "Personal Finance AI never accepts passwords, PINs, CVVs, OTPs or tokens - send transaction data only."
        )


def validate_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Return a cleaned copy of ``event`` or raise ``EventValidationError``."""
    if not isinstance(event, dict):
        raise EventValidationError("Event must be a JSON object.")
    assert_no_credentials(event.keys())
    ev = {k: v for k, v in event.items()}
    keys = {_canon(k): k for k in ev}

    def get(*names: str) -> Any:
        for n in names:
            if n in keys:
                return ev[keys[n]]
        return None

    merchant = get("merchant", "payee", "name", "description", "narration")
    if merchant is None or not str(merchant).strip():
        raise EventValidationError("Event is missing a merchant (or description).")
    if len(str(merchant)) > MAX_MERCHANT:
        raise EventValidationError(f"Merchant name is too long (max {MAX_MERCHANT} characters).")
    amount = get("amount", "amt", "value")
    if amount is None:
        raise EventValidationError("Event is missing an amount.")
    try:
        amt = float(str(amount).replace(",", "").replace("₹", "").strip())
    except ValueError:
        raise EventValidationError(f"Amount '{amount}' is not a number.")
    if math.isnan(amt) or math.isinf(amt) or amt == 0:
        raise EventValidationError("Amount must be a non-zero finite number.")
    if abs(amt) >= 1e9:
        raise EventValidationError("Amount is implausibly large.")
    if get("date", "timestamp", "datetime", "transaction date", "txn date") is None:
        raise EventValidationError("Event is missing a date/timestamp.")
    desc = get("description", "narration", "memo")
    if desc is not None and len(str(desc)) > MAX_DESCRIPTION:
        raise EventValidationError(f"Description is too long (max {MAX_DESCRIPTION} characters).")
    return ev
