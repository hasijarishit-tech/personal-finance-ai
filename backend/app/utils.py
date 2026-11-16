from __future__ import annotations


def inr(amount: float, decimals: int = 0) -> str:
    """Format using Indian digit grouping: 1234567 -> ₹12,34,567."""
    neg = amount < 0
    amount = abs(amount)
    s = f"{amount:.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts) + "," + tail
    out = "₹" + whole + (("." + frac) if frac else "")
    return "-" + out if neg else out


def clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def hour_label(h: int) -> str:
    h = int(h) % 24
    suffix = "AM" if h < 12 else "PM"
    return f"{(h % 12) or 12} {suffix}"


def ratio_label(r: float) -> str:
    return f"{r:.0f}x" if r >= 10 else f"{r:.1f}x"
