import io

import pytest

from conftest import FIXTURES


def upload(client, content: bytes, name="t.csv", replace=False):
    return client.post("/api/ingest/csv", files={"file": (name, io.BytesIO(content), "text/csv")}, data={"replace": str(replace).lower()})


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok", "transactions": 0}


def test_empty_state_endpoints(client):
    assert client.get("/api/dashboard").json() == {"empty": True}
    assert client.get("/api/transactions").json()["total"] == 0
    assert client.get("/api/alerts").json()["count"] == 0
    assert client.get("/api/profile").json()["ready"] is False
    ans = client.post("/api/assistant", json={"question": "show suspicious"}).json()
    assert ans["intent"] == "no_data"


def test_csv_upload_workflow(client):
    r = upload(client, (FIXTURES / "sample_test_transactions.csv").read_bytes())
    assert r.status_code == 200
    body = r.json()
    assert body["accepted"] == 5 and body["rejected"] == 0 and body["scored"] == 5
    assert client.get("/api/health").json()["transactions"] == 5
    # re-upload is idempotent
    again = upload(client, (FIXTURES / "sample_test_transactions.csv").read_bytes()).json()
    assert again["accepted"] == 0 and again["duplicates_skipped"] == 5


@pytest.mark.parametrize("content,needle", [
    (b"", "empty"),
    (b"foo,bar\n1,2\n", "date column"),
    (b"date,merchant,amount\ngarbage,x,abc\n", "No transactions could be imported"),
])
def test_csv_upload_errors_are_422_with_message(client, content, needle):
    r = upload(client, content)
    assert r.status_code == 422 and needle.lower() in r.json()["detail"].lower()


def test_csv_partial_rejection_reported(client):
    r = upload(client, b"date,merchant,amount\n2025-01-01,Swiggy,100\nbad,Uber,50\n2025-01-03,Zomato,xyz\n").json()
    assert r["accepted"] == 1 and r["rejected"] == 2 and {x["row"] for x in r["rejected_rows"]} == {3, 4}


def test_transactions_listing_filters_sorting_pagination(seeded_client):
    c = seeded_client
    all_ = c.get("/api/transactions?page_size=10").json()
    assert all_["total"] == 1028 and len(all_["items"]) == 10
    first = all_["items"][0]
    assert {"date", "merchant", "amount", "type", "category", "location", "risk_score", "risk_level", "status"} <= set(first)
    assert all_["items"][0]["date"] >= all_["items"][-1]["date"]
    high = c.get("/api/transactions?level=High,Critical&page_size=200").json()
    assert high["total"] > 5 and all(i["risk_level"] in ("High", "Critical") for i in high["items"])
    top = c.get("/api/transactions?sort=risk&order=desc&page_size=3").json()["items"]
    assert top[0]["risk_score"] >= top[1]["risk_score"] >= top[2]["risk_score"]
    q = c.get("/api/transactions?q=swiggy&page_size=200").json()
    assert q["total"] > 50 and all("swiggy" in i["merchant"].lower() for i in q["items"])
    d = c.get("/api/transactions?date_from=2026-11-01&date_to=2026-11-13&page_size=200").json()
    assert 0 < d["total"] < 100
    assert c.get("/api/transactions?date_from=nope").status_code == 422
    assert c.get("/api/transactions?page=0").status_code == 422


def test_transaction_detail_has_analysis_and_context(seeded_client):
    c = seeded_client
    item = c.get("/api/transactions?q=XYZ Store").json()["items"][0]
    d = c.get(f"/api/transactions/{item['id']}").json()
    assert d["risk_score"] >= 61 and d["analysis"]["headline"].lower().startswith("potentially suspicious")
    assert len(d["analysis"]["factors"]) == 6 and d["analysis"]["reasons"]
    assert d["merchant_context"]["previous_count"] == 0
    assert d["alert"]["actions"][1]["label"] == "I don't recognise this"
    assert "not a confirmation of fraud" in d["alert"]["disclaimer"]
    assert c.get("/api/transactions/999999").status_code == 404


def test_simulate_returns_realtime_risk_and_explanation(seeded_client):
    c = seeded_client
    r = c.post("/api/transactions/simulate", json={"merchant": "Mystery Gadgets", "amount": 8999, "datetime": "2026-11-14T02:47", "category": "Electronics"})
    assert r.status_code == 200
    d = r.json()
    assert d["risk_score"] >= 61 and d["status"] == "needs_review"
    texts = " ".join(x["text"] for x in d["analysis"]["reasons"])
    assert "First transaction with this merchant" in texts
    assert c.get("/api/health").json()["transactions"] == 1029
    # an ordinary purchase scores low
    ok = c.post("/api/transactions/simulate", json={"merchant": "Swiggy", "amount": 380, "datetime": "2026-11-14T13:10"}).json()
    assert ok["risk_level"] == "Low" and ok["category"] == "Dining"
    # simulating the same event twice creates two transactions (so duplicates can be demonstrated)
    again = c.post("/api/transactions/simulate", json={"merchant": "Swiggy", "amount": 380, "datetime": "2026-11-14T13:12"}).json()
    assert "DUPLICATE" in {x["code"] for x in again["analysis"]["reasons"]}


@pytest.mark.parametrize("payload", [
    {"merchant": "", "amount": 10}, {"merchant": "X", "amount": 0}, {"merchant": "X", "amount": -5},
    {"merchant": "X", "amount": 10, "datetime": "not-a-date"}, {"amount": 10}, {"merchant": "X", "amount": "abc"},
    {"merchant": "X", "amount": 10, "direction": "sideways"},
])
def test_simulate_validation(seeded_client, payload):
    assert seeded_client.post("/api/transactions/simulate", json=payload).status_code == 422


def test_simulate_on_empty_database_does_not_crash(client):
    r = client.post("/api/transactions/simulate", json={"merchant": "First", "amount": 100, "datetime": "2026-01-01T10:00"})
    assert r.status_code == 200 and r.json()["analysis"]["learning"] is True


def test_stream_next(seeded_client):
    d = seeded_client.post("/api/stream/next").json()
    assert d["source"] == "simulated" and 0 <= d["risk_score"] <= 100


def test_feedback_updates_status_and_profile(seeded_client):
    c = seeded_client
    sim = lambda t, a: c.post("/api/transactions/simulate", json={"merchant": "Mystery Gadgets", "amount": a, "datetime": t, "category": "Electronics"}).json()
    first = sim("2026-11-14T02:47", 8999)
    r = c.post(f"/api/transactions/{first['id']}/feedback", json={"action": "this_was_me"})
    assert r.status_code == 200 and r.json()["transaction"]["status"] == "verified"
    assert "Mystery Gadgets" in c.get("/api/profile").json()["user_trusted_merchants"]
    second = sim("2026-11-14T14:00", 9100)
    assert second["risk_score"] < first["risk_score"] - 20  # the profile learned


def test_feedback_not_recognised_and_review_later(seeded_client):
    c = seeded_client
    a = c.get("/api/transactions?q=Luxe").json()["items"][0]
    r = c.post(f"/api/transactions/{a['id']}/feedback", json={"action": "not_recognised"}).json()
    assert r["transaction"]["status"] == "reported" and "can't confirm" in r["message"]
    assert "Luxe Jewellers Dubai" in c.get("/api/profile").json()["watched_merchants"]
    b = c.get("/api/transactions?q=XYZ").json()["items"][0]
    assert c.post(f"/api/transactions/{b['id']}/feedback", json={"action": "review_later"}).json()["transaction"]["status"] == "review_later"
    ids = {x["transaction"]["id"] for x in c.get("/api/alerts").json()["items"]}
    assert b["id"] in ids and a["id"] not in ids  # reported alerts leave the queue; review-later stays


def test_feedback_validation(seeded_client):
    c = seeded_client
    assert c.post("/api/transactions/1/feedback", json={"action": "delete_everything"}).status_code == 422
    assert c.post("/api/transactions/999999/feedback", json={"action": "this_was_me"}).status_code == 404
    assert c.post("/api/transactions/1/feedback", json={}).status_code == 422


def test_alerts_queue(seeded_client):
    d = seeded_client.get("/api/alerts").json()
    assert d["count"] >= 5
    scores = [i["risk_score"] for i in d["items"]]
    assert scores == sorted(scores, reverse=True)
    a = d["items"][0]
    assert a["title"] == "Potentially suspicious transaction" and a["reasons"] and len(a["actions"]) == 3
    assert "fraud" not in a["title"].lower()


def test_dashboard_contents(seeded_client):
    d = seeded_client.get("/api/dashboard").json()
    o = d["overview"]
    assert o["month"] == "2026-11" and o["partial"] is True
    assert o["spending"] > 0 and o["income"] == 135000 and o["net_cash_flow"] == pytest.approx(o["income"] - o["spending"])
    assert o["suspicious_count"] >= 4 and 0 <= o["risk_score"] <= 100
    sp = d["spending"]
    assert sp["by_category"] and sp["top_merchants"] and sp["largest"] and len(sp["monthly"]) >= 12
    assert any(r["merchant"] == "Netflix" and r["price_change_pct"] for r in sp["recurring"])
    f = d["fraud"]
    assert f["flagged"] >= f["high"] + f["critical"] and f["top_reasons"] and f["trend_weekly"]
    prev = seeded_client.get("/api/dashboard?month=2026-10").json()
    assert prev["overview"]["month"] == "2026-10" and prev["overview"]["partial"] is False
    assert seeded_client.get("/api/dashboard?month=1999-01").json()["overview"]["month"] == "2026-11"


def test_profile_baseline(seeded_client):
    p = seeded_client.get("/api/profile").json()
    assert p["ready"] and p["median_amount"] > 0 and p["std_amount"] > 0 and p["typical_hours"]["from"] < p["typical_hours"]["to"]
    assert p["categories"][0]["share_of_transactions"] > 0 and p["merchants"]
    assert "Electronics" not in {c["category"] for c in p["categories"]}  # quarantined anomalies don't pollute the baseline


@pytest.mark.parametrize("question,intent,needle", [
    ("Show me suspicious transactions", "suspicious", "not confirmed fraud"),
    ("Why did I spend more this month?", "why_more", "up"),
    ("What are my biggest spending categories?", "categories", "Rent"),
    ("Which merchants have I never used before?", "new_merchants", "first time"),
    ("Do I have any recurring subscriptions?", "recurring", "Netflix"),
    ("What were my largest unusual transactions?", "largest_unusual", "Luxe Jewellers"),
    ("How has my spending changed over the last 3 months?", "trend", "October 2026"),
    ("How much did I spend at Swiggy last month", "entity", "Swiggy"),
    ("how much on groceries in october", "entity", "Groceries"),
])
def test_assistant_answers_from_data(seeded_client, question, intent, needle):
    r = seeded_client.post("/api/assistant", json={"question": question}).json()
    assert r["intent"] == intent and needle in r["answer"], r["answer"]
    assert "transactions from" in r["source_note"]


@pytest.mark.parametrize("q", ["What's the weather tomorrow?", "Will I be rich next year?", "What is my credit score?", "asdf qwer"])
def test_assistant_declines_unanswerable_questions(seeded_client, q):
    r = seeded_client.post("/api/assistant", json={"question": q}).json()
    assert r["intent"] == "unknown" and "can't answer" in r["answer"] and r["suggestions"]


def test_assistant_unknown_month_and_empty_question(seeded_client):
    r = seeded_client.post("/api/assistant", json={"question": "how much on groceries in march 2019"}).json()
    assert "Groceries" in r["answer"] or "no transactions" in r["answer"].lower()
    assert seeded_client.post("/api/assistant", json={"question": "   "}).json()["intent"] == "empty"
    assert seeded_client.post("/api/assistant", json={"question": "x" * 501}).status_code == 422


def test_scoring_config_roundtrip_and_rescore(seeded_client):
    c = seeded_client
    cfg = c.get("/api/config/scoring").json()
    assert cfg["weights"] == pytest.approx({"amount": .2, "merchant": .2, "category": .15, "time": .1, "velocity": .15, "deviation": .2})
    before = c.get("/api/alerts").json()["count"]
    r = c.put("/api/config/scoring", json={"weights": {"merchant": 0.0, "category": 0.0}})
    assert r.status_code == 200 and r.json()["weights"]["merchant"] == 0 and r.json()["rescored"] == 1028
    assert sum(r.json()["weights"].values()) == pytest.approx(1.0)
    assert c.get("/api/alerts").json()["count"] != before
    reset = c.delete("/api/config/scoring").json()
    assert reset["weights"]["merchant"] == pytest.approx(0.2)
    assert c.get("/api/alerts").json()["count"] == before  # deterministic


@pytest.mark.parametrize("payload", [
    {"weights": {"bogus": 1}}, {"weights": {"amount": -1}}, {"alert_threshold": 5}, {"curve_exponent": 99},
    {"weights": {k: 0 for k in ["amount", "merchant", "category", "time", "velocity", "deviation"]}},
])
def test_scoring_config_validation(seeded_client, payload):
    assert seeded_client.put("/api/config/scoring", json=payload).status_code == 422


def test_events_endpoint_api_ingestion(seeded_client):
    ev = [{"date": "2026-11-14", "time": "01:15", "merchant": "Odd Co", "amount": 12000, "direction": "debit", "category": "Other", "id": "e1"},
          {"date": "2026-11-14", "time": "13:15", "merchant": "Swiggy", "amount": 350, "direction": "debit", "id": "e2"}]
    r = seeded_client.post("/api/ingest/events", json={"events": ev}).json()
    assert r["accepted"] == 2 and len(r["transactions"]) == 2
    assert seeded_client.post("/api/ingest/events", json={"events": []}).status_code == 422
    assert seeded_client.post("/api/ingest/events", json={"events": [{"nothing": 1}]}).status_code == 422


def test_ml_status_and_delete_data(seeded_client):
    s = seeded_client.get("/api/ml/status").json()
    assert s["unsupervised"]["model"] == "IsolationForest" and s["supervised"]["can_train"] is False
    assert seeded_client.delete("/api/data").json()["status"] == "cleared"
    assert seeded_client.get("/api/health").json()["transactions"] == 0


def test_no_sensitive_fields_are_modelled(client):
    from app.db.models import Transaction

    cols = {c.name for c in Transaction.__table__.columns}
    assert not {"password", "pin", "cvv", "card_number", "upi_pin", "token", "secret"} & cols
