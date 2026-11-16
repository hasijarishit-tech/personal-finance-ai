"""Shared fixtures. Every test gets an isolated temp database; the real data dir is never touched."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("PFAI_AUTO_SEED", "0")

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_CSV = ROOT / "data" / "sample_transactions.csv"


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    monkeypatch.setenv("PFAI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PFAI_AUTO_SEED", "0")
    monkeypatch.delenv("PFAI_DATABASE_URL", raising=False)
    from app.db import database

    database.reset_engine()
    database.init_db()
    s = database.new_session()
    yield s
    s.close()
    database.reset_engine()


@pytest.fixture()
def client(db_session):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture()
def seeded_client(client):
    r = client.post("/api/ingest/sample")
    assert r.status_code == 200, r.text
    return client


@pytest.fixture(scope="session")
def sample_bytes() -> bytes:
    return SAMPLE_CSV.read_bytes()


def make_history_csv(days: int = 120, start: datetime = datetime(2026, 1, 1)) -> str:
    """Small, deterministic, regular spending history for unit tests."""
    lines = ["date,time,merchant,amount,direction,type,category,location"]
    for i in range(days):
        d = start + timedelta(days=i)
        lines.append(f"{d:%Y-%m-%d},13:{10 + i % 40:02d},Swiggy,{300 + (i % 5) * 40},Debit,UPI,Dining,Bengaluru")
        if i % 3 == 0:
            lines.append(f"{d:%Y-%m-%d},19:{10 + i % 40:02d},BigBasket,{900 + (i % 4) * 100},Debit,UPI,Groceries,Bengaluru")
        if i % 2 == 0:
            lines.append(f"{d:%Y-%m-%d},09:{10 + i % 40:02d},Uber,{150 + (i % 6) * 20},Debit,UPI,Transport,Bengaluru")
        if i % 7 == 0:
            lines.append(f"{d:%Y-%m-%d},16:{10 + i % 40:02d},Amazon,{1200 + (i % 3) * 300},Debit,Card,Shopping,Online")
        if i % 30 == 0:
            lines.append(f"{d:%Y-%m-%d},10:00,Landlord Rent,20000,Debit,Transfer,Rent,Bengaluru")
            lines.append(f"{d:%Y-%m-%d},09:00,ACME Salary,80000,Credit,Transfer,Income,Bengaluru")
    return "\n".join(lines) + "\n"


@pytest.fixture()
def history_csv() -> bytes:
    return make_history_csv().encode()
