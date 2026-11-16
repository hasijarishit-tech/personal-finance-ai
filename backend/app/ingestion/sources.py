"""Transaction sources. Each source yields raw dict records; the rest of the
pipeline is identical regardless of where a transaction came from.

    CsvSource      - uploaded bank/card statement (MVP)
    EventSource    - API / webhook payloads (JSON events)
    SimulatedStreamSource - synthetic "live" feed for demos

A Kafka/SQS/bank-aggregator consumer would just be another ``TransactionSource``.
"""
from __future__ import annotations

import csv
import io
import random
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from typing import Any, Dict, Iterator, List, Optional


class SourceError(ValueError):
    pass


class TransactionSource(ABC):
    name: str = "unknown"

    @abstractmethod
    def records(self) -> Iterator[Dict[str, Any]]:
        ...


class CsvSource(TransactionSource):
    name = "csv"

    def __init__(self, content: bytes, filename: Optional[str] = None, max_rows: int = 200_000):
        self.content = content
        self.filename = filename
        self.max_rows = max_rows

    def records(self) -> Iterator[Dict[str, Any]]:
        if not self.content or not self.content.strip():
            raise SourceError("The file is empty.")
        try:
            text = self.content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = self.content.decode("latin-1")
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        if not reader.fieldnames:
            raise SourceError("Could not read a header row from the CSV.")
        for i, row in enumerate(reader, start=2):
            if i - 1 > self.max_rows:
                raise SourceError(f"File too large (more than {self.max_rows} rows).")
            if row is None or not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue  # blank line
            clean = {k: v for k, v in row.items() if k is not None}
            clean["__row__"] = i
            yield clean


class EventSource(TransactionSource):
    """Transactions pushed by an API client or webhook."""

    name = "api"

    def __init__(self, events: List[Dict[str, Any]], source_name: str = "api"):
        self.events = events
        self.name = source_name

    def records(self) -> Iterator[Dict[str, Any]]:
        for i, ev in enumerate(self.events, start=1):
            rec = dict(ev)
            rec["__row__"] = i
            yield rec


class SimulatedStreamSource(TransactionSource):
    """Generates one plausible 'live' transaction at a time (mostly normal,
    occasionally anomalous) continuing from the user's latest timestamp."""

    name = "simulated"

    NORMAL = [
        ("Swiggy", "Dining", "UPI", 180, 650, (12, 22)),
        ("Zomato", "Dining", "UPI", 200, 600, (12, 22)),
        ("Uber", "Transport", "UPI", 120, 420, (8, 21)),
        ("BigBasket", "Groceries", "UPI", 400, 2200, (9, 21)),
        ("Amazon", "Shopping", "Card", 500, 3000, (11, 23)),
        ("Starbucks", "Dining", "Card", 180, 450, (8, 19)),
        ("Namma Metro", "Transport", "Card", 40, 120, (8, 20)),
    ]
    ODD = [
        ("Lucky Spin Gaming", "Entertainment", "Card", 6000, 15000, (1, 4), "Online"),
        ("Gold Palace Jewellers", "Jewellery", "Card", 30000, 90000, (22, 23), "Dubai"),
        ("Nova Electronics Hub", "Electronics", "UPI", 15000, 60000, (2, 5), "Online"),
        ("Unknown Wallet Topup", "Other", "UPI", 5000, 20000, (0, 4), "Online"),
    ]

    def __init__(self, last_ts: Optional[datetime], seed: Optional[int] = None, anomaly_rate: float = 0.2):
        self.rng = random.Random(seed)
        self.last_ts = last_ts or datetime.now().replace(microsecond=0)
        self.anomaly_rate = anomaly_rate

    def next_event(self) -> Dict[str, Any]:
        rng = self.rng
        anomalous = rng.random() < self.anomaly_rate
        if anomalous:
            m, cat, typ, lo, hi, (h0, h1), loc = rng.choice(self.ODD)
        else:
            m, cat, typ, lo, hi, (h0, h1) = rng.choice(self.NORMAL)
            loc = "Bengaluru"
        base = self.last_ts + timedelta(hours=rng.randint(1, 20))
        ts = base.replace(hour=rng.randint(h0, h1), minute=rng.randint(0, 59), second=0)
        if ts <= self.last_ts:
            ts = self.last_ts + timedelta(minutes=rng.randint(5, 90))
        self.last_ts = ts
        return {
            "date": ts.strftime("%Y-%m-%d"), "time": ts.strftime("%H:%M"), "merchant": m,
            "amount": round(rng.uniform(lo, hi), 2), "direction": "debit", "type": typ,
            "category": cat, "location": loc, "description": f"Simulated stream event ({'unusual' if anomalous else 'routine'})",
        }

    def records(self) -> Iterator[Dict[str, Any]]:
        yield self.next_event()
