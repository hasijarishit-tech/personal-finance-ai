"""Merchant cleaning + rule-based categorisation (transparent, no external calls)."""
from __future__ import annotations

import re
from typing import Optional

# canonical merchant name -> (keywords that identify it, category)
KNOWN_MERCHANTS = {
    "Swiggy": (["swiggy"], "Dining"),
    "Zomato": (["zomato"], "Dining"),
    "Starbucks": (["starbucks"], "Dining"),
    "Third Wave Coffee": (["third wave"], "Dining"),
    "Chai Point": (["chai point"], "Dining"),
    "Barbeque Nation": (["barbeque nation"], "Dining"),
    "McDonalds": (["mcdonald"], "Dining"),
    "Dominos": (["domino"], "Dining"),
    "BigBasket": (["bigbasket", "big basket"], "Groceries"),
    "Blinkit": (["blinkit", "grofers"], "Groceries"),
    "DMart": (["dmart", "d mart", "avenue supermarts"], "Groceries"),
    "Zepto": (["zepto"], "Groceries"),
    "Uber": (["uber"], "Transport"),
    "Ola": (["ola cabs", "olacabs", "ola money", " ola"], "Transport"),
    "Rapido": (["rapido"], "Transport"),
    "Namma Metro": (["namma metro", "bmrcl", "metro rail"], "Transport"),
    "Amazon": (["amazon", "amzn"], "Shopping"),
    "Flipkart": (["flipkart"], "Shopping"),
    "Myntra": (["myntra"], "Shopping"),
    "Decathlon": (["decathlon"], "Shopping"),
    "Netflix": (["netflix"], "Subscriptions"),
    "Spotify": (["spotify"], "Subscriptions"),
    "Apple iCloud": (["icloud", "apple.com/bill", "apple services"], "Subscriptions"),
    "YouTube Premium": (["youtube premium", "google youtube"], "Subscriptions"),
    "Cult.fit": (["cult.fit", "cultfit", "cult fit"], "Health"),
    "Apollo Pharmacy": (["apollo pharm", "apollo 24"], "Health"),
    "Practo": (["practo"], "Health"),
    "BookMyShow": (["bookmyshow", "book my show"], "Entertainment"),
    "PVR Cinemas": (["pvr", "inox"], "Entertainment"),
    "BESCOM Electricity": (["bescom", "electricity"], "Utilities"),
    "Jio Mobile": (["jio"], "Utilities"),
    "Airtel": (["airtel"], "Utilities"),
    "ACT Fibernet": (["act fibernet", "act fiber"], "Utilities"),
    "HP Petrol Pump": (["hp petrol", "hindustan petroleum", "hpcl"], "Fuel"),
    "Indian Oil": (["indian oil", "iocl"], "Fuel"),
    "Shell": (["shell"], "Fuel"),
    "IRCTC": (["irctc"], "Travel"),
    "IndiGo": (["indigo"], "Travel"),
    "MakeMyTrip": (["makemytrip", "make my trip"], "Travel"),
    "HDFC Life": (["hdfc life", "lic of india", "lic premium"], "Insurance"),
    "Zerodha": (["zerodha"], "Investments"),
    "Coursera": (["coursera"], "Education"),
    "Udemy": (["udemy"], "Education"),
    "ATM Cash Withdrawal": (["atm wdl", "atm cash", "atm withdrawal", "atm-"], "Cash Withdrawal"),
}

CATEGORY_KEYWORDS = [
    ("Income", ["salary", "payroll", "interest credit", "savings interest", "dividend", "stipend"]),
    ("Refund", ["refund", "reversal", "cashback"]),
    ("Rent", ["rent", "landlord", "housing society", "maintenance charges"]),
    ("Cash Withdrawal", ["atm", "cash withdrawal", "cash wdl"]),
    ("Dining", ["restaurant", "cafe", "coffee", "pizza", "burger", "bakery", "kitchen", "dhaba", "biryani", "diner", "bar &", "brew", "food"]),
    ("Groceries", ["supermarket", "grocery", "kirana", "mart", "provision", "fresh", "vegetable", "fruit"]),
    ("Transport", ["cab", "taxi", "metro", "bus", "auto ", "parking", "toll", "fastag"]),
    ("Fuel", ["petrol", "diesel", "fuel", "gas station", "filling"]),
    ("Health", ["pharmacy", "hospital", "clinic", "diagnostic", "medical", "doctor", "dental", "gym", "fitness", "lab"]),
    ("Utilities", ["electricity", "water bill", "broadband", "recharge", "postpaid", "prepaid", "dth", "gas bill", "internet"]),
    ("Subscriptions", ["subscription", "premium", "prime", "membership", "vpn"]),
    ("Entertainment", ["cinema", "movie", "concert", "gaming", "theatre", "theater", "tickets"]),
    ("Travel", ["airline", "flight", "hotel", "resort", "booking", "railway", "airways", "stay", "oyo", "airbnb"]),
    ("Insurance", ["insurance", "premium policy", "assurance"]),
    ("Education", ["school", "college", "tuition", "course", "academy", "university", "books"]),
    ("Electronics", ["electronics", "mobile store", "croma", "reliance digital", "gadget", "laptop"]),
    ("Jewellery", ["jewel", "jewell", "gold", "diamond", "tanishq", "watch boutique"]),
    ("Shopping", ["store", "mall", "fashion", "apparel", "retail", "shop", "market", "boutique"]),
    ("Investments", ["mutual fund", "sip", "stocks", "demat", "crypto", "exchange"]),
]

CATEGORY_SYNONYMS = {
    "food": "Dining", "food & drink": "Dining", "restaurants": "Dining", "restaurant": "Dining",
    "eating out": "Dining", "dining": "Dining", "grocery": "Groceries", "groceries": "Groceries",
    "supermarket": "Groceries", "transport": "Transport", "transportation": "Transport",
    "travel": "Travel", "fuel": "Fuel", "gas": "Fuel", "petrol": "Fuel", "shopping": "Shopping",
    "retail": "Shopping", "entertainment": "Entertainment", "utilities": "Utilities", "bills": "Utilities",
    "bills & utilities": "Utilities", "rent": "Rent", "housing": "Rent", "subscriptions": "Subscriptions",
    "subscription": "Subscriptions", "health": "Health", "healthcare": "Health", "medical": "Health",
    "health & fitness": "Health", "cash": "Cash Withdrawal", "cash withdrawal": "Cash Withdrawal",
    "atm": "Cash Withdrawal", "transfers": "Transfers", "transfer": "Transfers", "education": "Education",
    "insurance": "Insurance", "investments": "Investments", "investment": "Investments",
    "electronics": "Electronics", "jewellery": "Jewellery", "jewelry": "Jewellery", "income": "Income",
    "salary": "Income", "refund": "Refund", "other": "Other", "uncategorized": "", "uncategorised": "",
    "misc": "Other", "miscellaneous": "Other",
}

_PREFIX_RE = re.compile(
    r"^(upi|pos|ecom|ecomm|neft|imps|rtgs|ach|nach|ecs|atm|pur|purchase|payment to|paid to|txn|trf|transfer to|bil|bill pay)[\s/\-:*]+",
    re.I,
)
_NOISE_TOKEN_RE = re.compile(r"^(?=.*\d)[a-z0-9@._\-]{5,}$", re.I)
_TRAILING_RE = re.compile(r"[\s\-_/*#]+$")
_VPA_RE = re.compile(r"@[a-z]{2,}$", re.I)
_STOP_TAIL = {"order", "payment", "pvt", "ltd", "limited", "india", "private", "inc", "llp", "bangalore", "bengaluru", "mumbai", "delhi", "blr", "mum", "ind", "in"}


def canonical_known(text: str) -> Optional[str]:
    low = " " + text.lower() + " "
    for name, (keys, _cat) in KNOWN_MERCHANTS.items():
        if any(k in low for k in keys):
            return name
    return None


def clean_merchant(raw: str) -> str:
    """'UPI-SWIGGY*ORDER 48291 BLR' -> 'Swiggy'; unknown names are tidied + title-cased."""
    if raw is None:
        return "Unknown Merchant"
    text = str(raw).strip()
    if not text or text.lower() in {"nan", "none", "null", "-"}:
        return "Unknown Merchant"
    known = canonical_known(text)
    if known:
        return known
    text = _PREFIX_RE.sub("", text)
    text = _PREFIX_RE.sub("", text)  # e.g. "POS ECOM ..."
    text = text.split("*")[0] if "*" in text and len(text.split("*")[0].strip()) >= 3 else text.replace("*", " ")
    text = re.sub(r"[/|_]+", " ", text)
    tokens = [t for t in re.split(r"\s+", text) if t]
    kept = []
    for t in tokens:
        if _NOISE_TOKEN_RE.match(t) or t.isdigit():
            continue
        kept.append(t)
    # trim tokens like "BLR" / "Pvt" only at the tail, and only if something remains
    while len(kept) > 1 and kept[-1].lower().strip(".,") in _STOP_TAIL:
        kept.pop()
    text = _TRAILING_RE.sub("", " ".join(kept)).strip()
    text = _VPA_RE.sub("", text)
    if not text:
        return "Unknown Merchant"
    if text.isupper() and len(text) <= 4:
        pass  # keep short acronyms such as MTR, KFC
    elif text.isupper() or text.islower():
        text = text.title()
    return text[:80]


def normalise_category(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    v = str(value).strip()
    if not v or v.lower() == "nan":
        return None
    mapped = CATEGORY_SYNONYMS.get(v.lower())
    if mapped is not None:
        return mapped or None
    return v.title()


def infer_category(merchant: str, description: str = "", direction: str = "debit") -> str:
    known = canonical_known(merchant)
    if known and direction == "debit":
        return KNOWN_MERCHANTS[known][1]
    hay = f"{merchant} {description}".lower()
    if direction == "credit":
        for cat in ("Refund", "Income"):
            kws = dict(CATEGORY_KEYWORDS)[cat]
            if any(k in hay for k in kws):
                return cat
        return "Income"
    for cat, kws in CATEGORY_KEYWORDS:
        if cat in ("Income",):
            continue
        if any(k in hay for k in kws):
            return cat
    if known:
        return KNOWN_MERCHANTS[known][1]
    return "Other"
