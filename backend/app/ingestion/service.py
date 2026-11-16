"""Transaction Ingestion service.

    Transaction Source -> Ingestion -> Normalisation -> (persist) -> Feature Eng. -> Behavioural Engine
        -> Risk Engine -> Alert Service -> Database -> Dashboard

Works identically for a CSV upload, an API/webhook push, or a simulated stream.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..db.models import Transaction
from ..domain import NormalisedTransaction
from ..services.pipeline import RiskPipeline
from .normaliser import NormalisationError, normalise_batch
from .sources import TransactionSource


@dataclass
class IngestionResult:
    source: str
    rows_read: int = 0
    accepted: int = 0
    duplicates: int = 0
    rejected: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    transactions: List[Transaction] = field(default_factory=list)
    scored: int = 0

    def summary(self) -> Dict[str, Any]:
        return {
            "source": self.source, "rows_read": self.rows_read, "accepted": self.accepted,
            "duplicates_skipped": self.duplicates, "rejected": len(self.rejected),
            "rejected_rows": self.rejected[:25], "warnings": self.warnings, "scored": self.scored,
        }


def _to_row(n: NormalisedTransaction, user_id: str) -> Transaction:
    return Transaction(
        user_id=user_id, external_id=n.external_id, source=n.source, dedupe_key=n.dedupe_key, ts=n.ts,
        has_time=n.has_time, merchant=n.merchant, raw_merchant=n.raw_merchant, description=n.description,
        amount=n.amount, direction=n.direction, txn_type=n.txn_type, category=n.category, location=n.location,
    )


class IngestionService:
    def __init__(self, session: Session, user_id: str = config.DEFAULT_USER):
        self.session = session
        self.user_id = user_id

    def ingest(self, source: TransactionSource, replace: bool = False, filename: Optional[str] = None) -> IngestionResult:
        res = IngestionResult(source=source.name)
        records = list(source.records())  # may raise SourceError
        res.rows_read = len(records)
        try:
            normalised, rejected, warnings = normalise_batch(records, source.name)
        except NormalisationError:
            raise
        res.rejected, res.warnings = rejected, warnings

        if replace:
            repo.clear_transactions(self.session, self.user_id)
        existing = repo.existing_dedupe_keys(self.session, self.user_id)
        latest_before = None
        if existing:
            existing_rows = repo.all_transactions(self.session, self.user_id)
            latest_before = existing_rows[-1].ts if existing_rows else None

        fresh = [n for n in normalised if n.dedupe_key not in existing]
        res.duplicates = len(normalised) - len(fresh)
        fresh.sort(key=lambda n: n.ts)
        rows = [_to_row(n, self.user_id) for n in fresh]
        self.session.add_all(rows)
        self.session.commit()
        res.accepted = len(rows)
        res.transactions = rows

        repo.record_batch(
            self.session, user_id=self.user_id, source=source.name, filename=filename, rows_read=res.rows_read,
            accepted=res.accepted, rejected=len(res.rejected), duplicates=res.duplicates,
        )
        if not rows:
            return res

        pipeline = RiskPipeline(self.session, self.user_id)
        in_order = latest_before is None or all(r.ts >= latest_before for r in rows)
        if len(rows) <= 5 and in_order and latest_before is not None:
            # real-time path: incremental scoring of each event
            for r in rows:
                pipeline.score_incoming(r)
            res.scored = len(rows)
        else:
            res.scored = pipeline.rescore_all()
        for r in rows:
            self.session.refresh(r)
        return res

    def ingest_event(self, event: Dict[str, Any], source_name: str = "api") -> IngestionResult:
        from .sources import EventSource

        return self.ingest(EventSource([event], source_name))
