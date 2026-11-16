import pytest

from app.ingestion.categorizer import clean_merchant, infer_category, normalise_category
from app.ingestion.normaliser import (
    NormalisationError, detect_dayfirst, map_columns, normalise_batch, parse_amount, parse_datetime,
)


@pytest.mark.parametrize("raw,expected", [
    ("SWIGGY*ORDER 48291 BLR", "Swiggy"),
    ("UPI-ZOMATO-FOOD ORDER", "Zomato"),
    ("POS AMAZON PAY INDIA", "Amazon"),
    ("NETFLIX.COM", "Netflix"),
    ("ATM WDL KORAMANGALA", "ATM Cash Withdrawal"),
    ("MTR 1924", "MTR"),
    ("UPI/Rohan Mehta/8827364/payment", "Rohan Mehta"),
    ("", "Unknown Merchant"),
    ("nan", "Unknown Merchant"),
    (None, "Unknown Merchant"),
])
def test_clean_merchant(raw, expected):
    assert clean_merchant(raw) == expected


@pytest.mark.parametrize("value,expected", [
    ("₹1,234.50", (1234.5, None)),
    ("Rs. 500", (500.0, None)),
    ("(500)", (-500.0, None)),
    ("-45.5", (-45.5, None)),
    ("1200 Cr", (1200.0, "credit")),
    ("1200.00 DR", (1200.0, "debit")),
    (99, (99.0, None)),
])
def test_parse_amount_valid(value, expected):
    assert parse_amount(value) == expected


@pytest.mark.parametrize("value", ["", "abc", None, "nan", "--", float("nan")])
def test_parse_amount_invalid(value):
    assert parse_amount(value) is None


def test_dayfirst_detection():
    assert detect_dayfirst(["25/12/2025", "01/02/2025"]) is True
    assert detect_dayfirst(["12/25/2025", "01/02/2025"]) is False
    assert detect_dayfirst(["01/02/2025"]) is True  # ambiguous -> day first (India)


def test_parse_datetime_formats_and_time():
    ts, has_time = parse_datetime("2025-11-03", "14:35", True)
    assert (ts.hour, ts.minute, has_time) == (14, 35, True)
    ts, has_time = parse_datetime("03/11/2025", None, True)
    assert (ts.month, ts.day, has_time) == (11, 3, False)
    ts, has_time = parse_datetime("03/11/2025 08:05", None, True)
    assert has_time and ts.hour == 8
    with pytest.raises(NormalisationError):
        parse_datetime("not a date", None, True)
    with pytest.raises(NormalisationError):
        parse_datetime("", None, True)


def test_column_mapping_aliases():
    m = map_columns(["Transaction Date", "Narration", "Withdrawal Amt.", "Deposit Amt.", "Txn Type"])
    assert m["date"] == "Transaction Date" and m["description"] == "Narration"
    assert "debit" in m and "credit" in m and m["type"] == "Txn Type"


def test_category_normalisation_and_inference():
    assert normalise_category("Food & Drink") == "Dining"
    assert normalise_category("uncategorized") is None
    assert normalise_category(None) is None
    assert infer_category("Swiggy") == "Dining"
    assert infer_category("Some Pharmacy") == "Health"
    assert infer_category("ACME", "salary for october", "credit") == "Income"
    assert infer_category("Totally Unknown Co") == "Other"


def test_normalise_debit_credit_columns():
    recs = [
        {"Date": "01/11/2025", "Narration": "SALARY", "Debit": "", "Credit": "50,000", "__row__": 2},
        {"Date": "02/11/2025", "Narration": "UPI-SWIGGY", "Debit": "320", "Credit": "", "__row__": 3},
    ]
    txns, rejected, _ = normalise_batch(recs)
    assert [t.direction for t in txns] == ["credit", "debit"]
    assert txns[1].merchant == "Swiggy" and txns[1].amount == 320 and txns[1].category == "Dining"
    assert txns[0].category == "Income"
    assert not rejected


def test_normalise_signed_amounts():
    recs = [{"date": "2025-12-01", "description": "SALARY", "amount": "50000"},
            {"date": "2025-12-02", "description": "UPI-SWIGGY", "amount": "-320.5"}]
    txns, _, _ = normalise_batch(recs)
    assert txns[0].direction == "credit" and txns[1].direction == "debit" and txns[1].amount == 320.5


def test_all_positive_amounts_default_to_debits_with_warning():
    recs = [{"date": "2025-12-01", "description": "STARBUCKS", "amount": "210"},
            {"date": "2025-12-02", "description": "Salary credited", "amount": "50000"}]
    txns, _, warnings = normalise_batch(recs)
    assert txns[0].direction == "debit" and txns[1].direction == "credit"
    assert warnings


def test_bad_rows_are_rejected_with_reasons():
    recs = [
        {"date": "2025-12-01", "merchant": "A", "amount": "10"},
        {"date": "garbage", "merchant": "B", "amount": "10", "__row__": 3},
        {"date": "2025-12-03", "merchant": "C", "amount": "abc", "__row__": 4},
        {"date": "2025-12-04", "merchant": "D", "amount": "0", "__row__": 5},
        {"date": "2025-12-05", "merchant": "", "amount": "5", "__row__": 6},
    ]
    txns, rejected, _ = normalise_batch(recs)
    assert len(txns) == 1
    assert {r["row"] for r in rejected} == {3, 4, 5, 6}
    assert all(r["reason"] for r in rejected)


@pytest.mark.parametrize("rec", [{"foo": 1, "bar": 2}, {"date": "2025-01-01", "merchant": "x"}, {"amount": "5", "merchant": "x"}])
def test_missing_required_columns_raise(rec):
    with pytest.raises(NormalisationError):
        normalise_batch([rec])


def test_identical_rows_get_distinct_dedupe_keys_but_are_stable():
    rec = {"date": "2025-12-01", "time": "10:00", "merchant": "Swiggy", "amount": "486", "direction": "Debit"}
    a, _, _ = normalise_batch([dict(rec), dict(rec)])
    b, _, _ = normalise_batch([dict(rec), dict(rec)])
    assert a[0].dedupe_key != a[1].dedupe_key
    assert [t.dedupe_key for t in a] == [t.dedupe_key for t in b]


def test_empty_batch():
    txns, rejected, warnings = normalise_batch([])
    assert txns == [] and warnings
