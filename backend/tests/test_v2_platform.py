"""V2: persistence, migrations, validation/security, real-time pipeline, alerts, monitoring, health, network, assistant."""
import io
import sqlite3
from datetime import datetime, timedelta

import pytest

from app.db import repository as repo
from app.db.models import Alert, BehaviouralProfileRecord, EngineRun, Subscription
from app.ingestion.service import IngestionService
from app.ingestion.sources import CsvSource
from app.ingestion.validation import EventValidationError, validate_event
from app.network.graph import analyse
from app.services.profile_store import load_profile
from conftest import FIXTURES


# ------------------------------------------------------------------ persistence & migrations
def test_batch_run_persists_profile_alerts_subscriptions_and_run(db_session, sample_bytes):
    IngestionService(db_session).ingest(CsvSource(sample_bytes), replace=True)
    prof = load_profile(db_session)
    assert prof and prof["n_transactions"] > 800 and prof["profile_version"] == 2 and "weekday_pattern" in prof
    assert db_session.query(BehaviouralProfileRecord).count() == 1
    assert db_session.query(Subscription).filter_by(merchant="Netflix").count() == 1
    assert db_session.query(Alert).filter_by(kind="transaction").count() >= 5
    runs = db_session.query(EngineRun).all()
    assert runs and runs[-1].kind == "batch" and runs[-1].n_scored > 800 and runs[-1].config["weights"]


def test_alert_rows_only_for_high_and_critical(db_session, sample_bytes):
    IngestionService(db_session).ingest(CsvSource(sample_bytes), replace=True)
    rows = {r.id: r for r in repo.all_transactions(db_session)}
    alerts = db_session.query(Alert).filter_by(kind="transaction").all()
    assert alerts and all(rows[a.transaction_id].risk_score >= 61 for a in alerts) and all(a.level in ("High", "Critical") for a in alerts)
    high = [r for r in rows.values() if r.direction == "debit" and r.risk_score >= 61]
    assert len(alerts) == len(high)


def test_migrations_upgrade_a_v1_database_in_place(tmp_path, monkeypatch):
    monkeypatch.setenv("PFAI_DATA_DIR", str(tmp_path))
    db = tmp_path / "finance.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE transactions (id INTEGER PRIMARY KEY, user_id VARCHAR(64), external_id VARCHAR(128), source VARCHAR(32),
          dedupe_key VARCHAR(64), ts DATETIME, has_time BOOLEAN, merchant VARCHAR(200), raw_merchant VARCHAR(300), description TEXT,
          amount FLOAT, direction VARCHAR(8), txn_type VARCHAR(32), category VARCHAR(64), location VARCHAR(120), risk_score FLOAT,
          risk_level VARCHAR(12), ml_score FLOAT, confidence FLOAT, analysis JSON, status VARCHAR(16), feedback VARCHAR(32),
          feedback_at DATETIME, created_at DATETIME);
        CREATE TABLE settings (key VARCHAR(64) PRIMARY KEY, value JSON);
        INSERT INTO transactions (id,user_id,source,dedupe_key,ts,has_time,merchant,raw_merchant,description,amount,direction,txn_type,category,risk_score,risk_level,confidence,status,created_at)
          VALUES (1,'default','csv','k1','2026-01-01 10:00:00',1,'Swiggy','Swiggy','',300,'debit','UPI','Dining',0,'Low',1,'clear','2026-01-01');
    """)
    con.commit(); con.close()
    from app.db import database
    database.reset_engine()
    database.init_db()
    tables = {r[0] for r in sqlite3.connect(db).execute("select name from sqlite_master where type='table'")}
    assert {"alerts", "behavioural_profiles", "subscriptions", "engine_runs", "schema_migrations"} <= tables
    versions = [r[0] for r in sqlite3.connect(db).execute("select version from schema_migrations order by version")]
    assert versions == [1, 2]
    s = database.new_session()
    assert s.query(repo.Transaction).count() == 1  # V1 data preserved
    assert repo.get_setting(s, "v2_backfill_pending") == {"pending": True}
    database.init_db()  # idempotent
    s.close(); database.reset_engine()


# ---------------------------------------------------------------- validation & security
@pytest.mark.parametrize("ev,needle", [
    ({"merchant": "X", "amount": 10}, "date"),
    ({"date": "2026-01-01", "amount": 10}, "merchant"),
    ({"date": "2026-01-01", "merchant": "X"}, "amount"),
    ({"date": "2026-01-01", "merchant": "X", "amount": "abc"}, "not a number"),
    ({"date": "2026-01-01", "merchant": "X", "amount": 0}, "non-zero"),
    ({"date": "2026-01-01", "merchant": "X", "amount": float("nan")}, "finite"),
    ({"date": "2026-01-01", "merchant": "X" * 300, "amount": 5}, "too long"),
])
def test_validate_event_rejects_bad_events(ev, needle):
    with pytest.raises(EventValidationError, match=needle):
        validate_event(ev)


@pytest.mark.parametrize("field", ["password", "cvv", "pin", "UPI PIN", "otp", "card_number", "token"])
def test_events_and_csvs_with_credentials_are_refused(client, field):
    r = client.post("/api/ingest/events", json={"events": [{"date": "2026-01-01", "merchant": "X", "amount": 5, field: "123"}]})
    assert r.status_code == 422 and "sensitive" in r.json()["detail"].lower()
    csv = f"date,merchant,amount,{field}\n2026-01-01,X,5,123\n".encode()
    r = client.post("/api/ingest/csv", files={"file": ("a.csv", io.BytesIO(csv), "text/csv")})
    assert r.status_code == 422 and "sensitive" in r.json()["detail"].lower()
    assert client.get("/api/health").json()["transactions"] == 0


def test_validate_event_accepts_good_event():
    ev = validate_event({"date": "2026-01-01", "merchant": "Swiggy", "amount": "1,250.50"})
    assert ev["merchant"] == "Swiggy"


# ------------------------------------------------------------ real-time ingestion + alerts
def test_realtime_event_returns_pipeline_trace_and_alert(seeded_client):
    r = seeded_client.post("/api/transactions/simulate", json={
        "merchant": "XYZ Electronics", "amount": 8999, "datetime": "2026-11-15T02:47", "category": "Electronics"}).json()
    stages = [s["stage"] for s in r["pipeline"]]
    assert stages == ["Validation", "Normalisation", "Feature engineering", "Behavioural analysis", "Risk engine", "Alert engine"]
    assert all(s["ms"] >= 0 and s["detail"] for s in r["pipeline"]) and r["processing_ms"] >= 0
    assert r["risk_score"] >= 61 and r["new_alerts"] and r["new_alerts"][0]["kind"] == "transaction"
    assert r["new_alerts"][0]["title"] == "Potentially suspicious transaction"
    assert any(a["transaction"]["id"] == r["id"] for a in seeded_client.get("/api/alerts").json()["items"])


def test_low_risk_event_creates_no_alert(seeded_client):
    r = seeded_client.post("/api/transactions/simulate", json={"merchant": "Swiggy", "amount": 380, "datetime": "2026-11-15T13:10"}).json()
    assert r["risk_level"] == "Low" and r["new_alerts"] == []


def test_realtime_pattern_alert_for_rapid_sequence(seeded_client):
    c = seeded_client
    last = None
    for i, (m, amt) in enumerate([(2, 7500), (5, 8200), (7, 6900), (9, 9100)]):
        last = c.post("/api/transactions/simulate", json={"merchant": f"Pay Shop {i}", "amount": amt,
                                                           "datetime": f"2026-11-15T10:{m:02d}", "category": "Shopping"}).json()
    pats = c.get("/api/alerts").json()["patterns"]
    rapid = [p for p in pats if p["pattern_type"] == "RAPID_TRANSACTIONS"]
    assert rapid and rapid[0]["detail"]["count"] >= 3 and "within" in rapid[0]["summary"]
    assert any(a["kind"] == "pattern" for a in last["new_alerts"])
    # dismiss
    assert c.post(f"/api/alerts/{rapid[0]['id']}/dismiss").status_code == 200
    assert all(p["id"] != rapid[0]["id"] for p in c.get("/api/alerts").json()["patterns"])
    assert c.post("/api/alerts/99999/dismiss").status_code == 404


def test_feedback_resolves_alert_and_reports_what_was_learned(seeded_client, db_session):
    c = seeded_client
    sim = c.post("/api/transactions/simulate", json={"merchant": "Mystery Gadgets", "amount": 8999, "datetime": "2026-11-15T02:47", "category": "Electronics"}).json()
    r = c.post(f"/api/transactions/{sim['id']}/feedback", json={"action": "this_was_me"}).json()
    assert r["learned"] and "trusted merchant" in r["learned"][0] and set(r["rescored"]) == {"changed", "lowered", "raised"}
    assert all(a["transaction"]["id"] != sim["id"] for a in c.get("/api/alerts").json()["items"])
    n = c.post("/api/transactions/simulate", json={"merchant": "Mystery Gadgets", "amount": 9100, "datetime": "2026-11-15T15:00", "category": "Electronics"}).json()
    assert n["risk_score"] < sim["risk_score"] - 20 and n["new_alerts"] == []
    bad = c.post("/api/transactions/simulate", json={"merchant": "Luxe Two", "amount": 60000, "datetime": "2026-11-15T03:00", "category": "Jewellery", "location": "Dubai"}).json()
    r2 = c.post(f"/api/transactions/{bad['id']}/feedback", json={"action": "not_recognised"}).json()
    assert "watch list" in r2["learned"][0] and "high-risk example" in r2["learned"][1]
    similar = c.post("/api/transactions/simulate", json={"merchant": "Gold House", "amount": 58000, "datetime": "2026-11-16T03:10", "category": "Jewellery", "location": "Dubai"}).json()
    assert "SIMILAR_TO_REPORTED" in {x["code"] for x in similar["analysis"]["reasons"]}


# ------------------------------------------------------------------ transaction detail
def test_transaction_detail_comparison_and_similar(seeded_client):
    c = seeded_client
    item = c.get("/api/transactions?q=Amazon&sort=amount&order=desc&page_size=1").json()["items"][0]
    d = c.get(f"/api/transactions/{item['id']}").json()
    amount_row = d["comparison"]["rows"][0]
    assert amount_row["label"] == "Transaction amount" and amount_row["this"] == item["amount"]
    assert amount_row["deviation_pct"] > 1000 and amount_row["normal"] < 3000
    assert d["similar"] and all(s["id"] != d["id"] and s["similarity"] >= 4 for s in d["similar"])
    credit = c.get("/api/transactions?direction=credit&page_size=1").json()["items"][0]
    assert c.get(f"/api/transactions/{credit['id']}").json()["comparison"] is None


# -------------------------------------------------------------------- monitoring / health / network
def test_monitoring_report(seeded_client):
    c = seeded_client
    m = c.get("/api/monitoring").json()
    assert m["transactions_processed"] == 1028 and m["debits_scored"] > 900
    assert sum(x["count"] for x in m["distribution"]) == m["debits_scored"] and 0 < m["high_risk_pct"] < 10
    assert m["alerts"]["transaction"] >= 5 and m["engine"]["version"] == "2.0" and m["engine"]["last_batch"]
    assert len(m["histogram"]) == 10 and sum(h["count"] for h in m["histogram"]) == m["debits_scored"]
    assert m["feedback"]["reviewed"] == 0 and m["feedback"]["alert_precision"] is None
    c.post("/api/transactions/simulate", json={"merchant": "Swiggy", "amount": 380, "datetime": "2026-11-15T13:10"})
    top = c.get("/api/transactions?sort=risk&order=desc&page_size=2").json()["items"]
    c.post(f"/api/transactions/{top[0]['id']}/feedback", json={"action": "this_was_me"})
    c.post(f"/api/transactions/{top[1]['id']}/feedback", json={"action": "not_recognised"})
    m2 = c.get("/api/monitoring").json()
    assert m2["feedback"]["false_positive_feedback"] == 1 and m2["feedback"]["confirmed_suspicious"] == 1
    assert m2["feedback"]["alert_precision"] == 0.5 and m2["engine"]["realtime_events"] >= 1
    assert m2["engine"]["realtime_latency_ms_avg"] is not None


def test_financial_health_is_separate_and_explainable(seeded_client):
    h = seeded_client.get("/api/financial-health").json()
    assert 0 <= h["score"] <= 100 and h["label"] in ("Excellent", "Good", "Fair", "Needs attention")
    assert {c["key"] for c in h["components"]} == {"savings", "cash_flow", "volatility", "recurring", "unusual"}
    assert sum(c["weight"] for c in h["components"]) == pytest.approx(1.0)
    for k in ("income", "expenses", "net_cash_flow", "savings_rate", "spending_volatility", "recurring_monthly", "unusual_spending", "financial_risk"):
        assert k in h
    assert h["income"] == pytest.approx(135000, rel=0.02) and h["net_cash_flow"] == pytest.approx(h["income"] - h["expenses"], abs=1)
    dash = seeded_client.get("/api/dashboard").json()
    assert dash["health"]["score"] == h["score"] and "risk_score" in dash["overview"]  # fraud risk kept separately
    assert dash["changes"]["spending"]["change_pct"] is not None and dash["changes"]["categories"] and dash["changes"]["behaviour"]


def test_financial_health_edge_cases(client):
    assert client.get("/api/financial-health").json() == {"ready": False}
    client.post("/api/ingest/csv", files={"file": ("a.csv", io.BytesIO(b"date,merchant,amount\n2026-01-01,Swiggy,100\n"), "text/csv")})
    h = client.get("/api/financial-health").json()
    assert h["ready"] and h["savings_rate"] is None and 0 <= h["score"] <= 100  # no income known -> neutral, no crash


class _R:
    def __init__(self, ts, merchant, amount, direction="debit", category="Transfers", location=None):
        self.ts, self.merchant, self.amount, self.direction, self.category, self.location = ts, merchant, amount, direction, category, location


def test_network_analysis_graph_patterns():
    d0 = datetime(2026, 3, 1)
    rows = [_R(d0 + timedelta(days=7 * i), "Rohan", 500) for i in range(4)]                           # repeated transfers, same amount
    rows += [_R(d0 + timedelta(days=3), "Priya", 2000), _R(d0 + timedelta(days=5), "Priya", 1500, "credit")]  # round trip
    rows += [_R(d0 + timedelta(days=i * 4), f"P{i}", 300) for i in range(6)]
    end = d0 + timedelta(days=40)
    rows += [_R(end, "New Payee", 90000)]                                                                # new + large
    rows += [_R(end, m, 400, category="Shopping", location="Singapore") for m in ("A1", "A2", "A3")]   # location hub
    n = analyse(rows)
    assert n["ready"] and n["nodes"] > 10
    assert n["repeated_transfers"][0]["name"] == "Rohan" and n["repeated_transfers"][0]["same_amount"]
    assert n["round_trips"][0]["name"] == "Priya" and n["round_trips"][0]["cycle"] == ["user", "Priya", "user"]
    assert n["unusual_relationships"][0]["name"] == "New Payee"
    assert n["location_hubs"][0]["location"] == "Singapore" and len(n["location_hubs"][0]["new_counterparties"]) == 3
    assert n["top_counterparties"][0]["name"] == "New Payee"
    assert analyse([]) == {"ready": False}


def test_network_endpoint(seeded_client):
    n = seeded_client.get("/api/network").json()
    assert n["ready"] and n["counterparties"] > 20 and "account identifiers" in n["note"]


# ------------------------------------------------------------------------------ assistant v2
@pytest.mark.parametrize("question,intent,needle", [
    ("Show me my highest-risk transactions.", "highest_risk", "QuickPay"),
    ("Why was this transaction flagged?", "why_flagged", "Score breakdown"),
    ("Why was the Luxe Jewellers Dubai transaction flagged?", "why_flagged", "Luxe Jewellers Dubai"),
    ("Have I had similar suspicious transactions before?", "similar_suspicious", "similar"),
    ("How many new merchants did I use this month?", "new_merchants", "5 new merchants"),
    ("What does my normal spending look like?", "behaviour", "Typical transaction"),
    ("What transactions are unusual for me?", "unusual_for_me", "unusual"),
    ("Has my spending behaviour changed?", "behaviour", "Last 30 days"),
    ("What recurring payments do I have?", "recurring", "Netflix"),
    ("Which subscriptions increased in cost?", "sub_increase", "Netflix"),
    ("What categories increased the most?", "category_increase", "Jewellery"),
    ("Where am I spending the most?", "spend_most", "Jewellery"),
    ("What is my financial health score?", "health", "/100"),
])
def test_assistant_v2_answers_use_real_data(seeded_client, question, intent, needle):
    r = seeded_client.post("/api/assistant", json={"question": question}).json()
    assert r["intent"] == intent and needle in r["answer"], r["answer"]


def test_assistant_values_match_the_database(seeded_client):
    c = seeded_client
    top = c.get("/api/transactions?sort=risk&order=desc&page_size=1").json()["items"][0]
    ans = c.post("/api/assistant", json={"question": "Show me my highest-risk transactions"}).json()["answer"]
    assert top["merchant"] in ans and f"risk {top['risk_score']}" in ans
    p = c.get("/api/profile").json()
    ans = c.post("/api/assistant", json={"question": "What does my normal spending look like?"}).json()["answer"]
    assert f"{p['median_amount']:,.0f}" in ans
    m = c.get("/api/dashboard").json()["overview"]
    ans = c.post("/api/assistant", json={"question": "Why did I spend more this month?"}).json()["answer"]
    assert f"{round(m['spending']):,}".replace(",", "") in ans.replace(",", "")


def test_assistant_why_flagged_for_unflagged_merchant_and_patterns(seeded_client):
    c = seeded_client
    items = c.get("/api/transactions?page_size=200&sort=risk&order=desc&direction=debit&date_from=2026-01-01").json()["items"]
    flagged = {i["merchant"] for i in items if i["risk_score"] >= 31}
    quiet = next(i["merchant"] for i in items if i["merchant"] not in flagged and len(i["merchant"]) > 3)
    r = c.post("/api/assistant", json={"question": f"Why was {quiet} flagged?"}).json()
    assert r["intent"] == "why_flagged" and "don't see any flagged transaction" in r["answer"]
    c.post("/api/transactions/simulate", json={"merchant": "Uber", "amount": 300, "datetime": "2026-11-15T13:10"})
    n = c.get("/api/alerts").json()["pattern_count"]
    ans = c.post("/api/assistant", json={"question": "any pattern alerts?"}).json()
    assert ans["intent"] == "patterns" and (f"**{n} open pattern alert" in ans["answer"] if n else "No multi-transaction pattern" in ans["answer"])
