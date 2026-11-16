import pytest

from app.db import repository as repo
from app.ingestion.normaliser import NormalisationError
from app.ingestion.service import IngestionService
from app.ingestion.sources import CsvSource, EventSource, SimulatedStreamSource, SourceError
from conftest import FIXTURES


def test_csv_fixture_ingests_and_scores(db_session):
    res = IngestionService(db_session).ingest(CsvSource((FIXTURES / "sample_test_transactions.csv").read_bytes()))
    assert res.accepted == 5 and not res.rejected
    rows = repo.all_transactions(db_session)
    assert [r.direction for r in rows].count("credit") == 1
    by_merchant = {r.merchant: r for r in rows}
    assert "Swiggy" in by_merchant and by_merchant["Swiggy"].amount == 412.5
    assert by_merchant["Netflix"].txn_type == "Auto-debit"
    assert all(r.analysis is not None for r in rows)  # every row went through the risk engine


def test_semicolon_delimiter_and_signed_amounts(db_session):
    res = IngestionService(db_session).ingest(CsvSource((FIXTURES / "signed_amounts.csv").read_bytes()))
    assert res.accepted == 3


def test_bom_and_blank_lines(db_session):
    content = "﻿date,merchant,amount\n2025-01-01,Swiggy,100\n\n,,\n2025-01-02,Uber,50\n".encode("utf-8")
    res = IngestionService(db_session).ingest(CsvSource(content))
    assert res.accepted == 2


def test_empty_and_header_only_files(db_session):
    with pytest.raises(SourceError):
        list(CsvSource(b"").records())
    with pytest.raises(SourceError):
        list(CsvSource(b"   \n").records())
    res = IngestionService(db_session).ingest(CsvSource(b"date,merchant,amount\n"))
    assert res.accepted == 0


def test_missing_columns_raise(db_session):
    with pytest.raises(NormalisationError):
        IngestionService(db_session).ingest(CsvSource(b"foo,bar\n1,2\n"))


def test_reupload_is_idempotent(db_session, history_csv):
    svc = IngestionService(db_session)
    first = svc.ingest(CsvSource(history_csv))
    second = svc.ingest(CsvSource(history_csv))
    assert first.accepted > 100
    assert second.accepted == 0 and second.duplicates == first.accepted
    assert len(repo.all_transactions(db_session)) == first.accepted


def test_replace_clears_old_data(db_session, history_csv):
    svc = IngestionService(db_session)
    svc.ingest(CsvSource(history_csv))
    res = svc.ingest(CsvSource(b"date,merchant,amount\n2025-01-01,Swiggy,100\n"), replace=True)
    assert res.accepted == 1 and len(repo.all_transactions(db_session)) == 1


def test_genuine_duplicate_rows_in_one_file_are_kept(db_session):
    content = b"date,time,merchant,amount\n2026-01-01,10:00,Swiggy,486\n2026-01-01,10:00,Swiggy,486\n"
    res = IngestionService(db_session).ingest(CsvSource(content))
    assert res.accepted == 2  # a real double charge must not be silently dropped


def test_event_source_and_realtime_incremental_path(db_session, history_csv):
    svc = IngestionService(db_session)
    svc.ingest(CsvSource(history_csv))
    before = len(repo.all_transactions(db_session))
    res = svc.ingest_event({"date": "2026-06-01", "time": "03:15", "merchant": "Shady Gadgets", "amount": 45000,
                            "direction": "Debit", "category": "Electronics", "id": "evt-1"})
    assert res.accepted == 1 and len(repo.all_transactions(db_session)) == before + 1
    t = res.transactions[0]
    assert t.risk_score >= 61 and t.analysis["reasons"]


def test_event_idempotency_by_external_id(db_session, history_csv):
    svc = IngestionService(db_session)
    svc.ingest(CsvSource(history_csv))
    ev = {"date": "2026-06-01", "time": "12:00", "merchant": "Swiggy", "amount": 300, "direction": "Debit", "id": "same"}
    assert svc.ingest_event(dict(ev)).accepted == 1
    assert svc.ingest_event(dict(ev)).duplicates == 1


def test_simulated_stream_source_generates_valid_events():
    from datetime import datetime

    src = SimulatedStreamSource(datetime(2026, 1, 1), seed=1, anomaly_rate=0.5)
    last = datetime(2026, 1, 1)
    for _ in range(20):
        ev = src.next_event()
        assert ev["amount"] > 0 and ev["merchant"]
        ts = datetime.strptime(ev["date"] + " " + ev["time"], "%Y-%m-%d %H:%M")
        assert ts > last
        last = ts


def test_event_source_yields_rows():
    assert len(list(EventSource([{"a": 1}, {"a": 2}]).records())) == 2
