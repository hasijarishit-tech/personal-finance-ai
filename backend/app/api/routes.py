"""HTTP API. Thin layer: validation + delegation to services."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..db import repository as repo
from ..db.database import get_session
from ..db.models import Transaction
from ..detection.engine import RiskEngine, build_profile, normalise_weights
from ..domain import COMPONENT_DESCRIPTIONS, COMPONENT_LABELS, COMPONENTS
from ..features.engineering import compute_features
from ..ingestion.normaliser import NormalisationError
from ..ingestion.validation import EventValidationError
from ..ingestion.service import IngestionService
from ..ingestion.sources import CsvSource, EventSource, SimulatedStreamSource, SourceError
from ..ml.supervised import SupervisedFraudModel
from ..network.graph import analyse as analyse_network
from ..services import alerts as alert_service
from ..services.alert_engine import AlertEngine, alert_to_dict, open_pattern_alerts
from ..services.health import financial_health
from ..services.monitoring import monitoring_report
from ..services.profile_store import load_profile
from ..services.assistant import SUGGESTIONS, answer_question
from ..services.dashboard import build_dashboard
from ..services.feedback import FeedbackError, apply_feedback
from ..services.pipeline import RiskPipeline
from ..services.serializers import txn_to_dict
from . import schemas

router = APIRouter(prefix="/api")

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


@router.get("/health")
def health(session: Session = Depends(get_session)) -> Dict[str, Any]:
    n = len(repo.all_transactions(session))
    return {"status": "ok", "transactions": n}


# ------------------------------------------------------------------ ingestion
@router.post("/ingest/csv")
async def ingest_csv(file: UploadFile = File(...), replace: bool = Form(False), session: Session = Depends(get_session)):
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is too large (max 25 MB).")
    try:
        res = IngestionService(session).ingest(CsvSource(content, file.filename), replace=replace, filename=file.filename)
    except (SourceError, NormalisationError, EventValidationError) as e:
        raise HTTPException(422, str(e))
    if res.accepted == 0 and not res.duplicates:
        reasons = "; ".join(sorted({r["reason"] for r in res.rejected})[:3]) or "no valid rows"
        raise HTTPException(422, f"No transactions could be imported ({reasons}).")
    return res.summary()


@router.post("/ingest/sample")
def ingest_sample(session: Session = Depends(get_session)):
    path = config.sample_csv_path()
    if not path.exists():
        raise HTTPException(404, "Sample dataset not found. Run `python data/generate_sample.py`.")
    res = IngestionService(session).ingest(CsvSource(path.read_bytes(), path.name), replace=True, filename=path.name)
    return res.summary()


@router.post("/ingest/events")
def ingest_events(body: schemas.EventsRequest, session: Session = Depends(get_session)):
    """API/webhook-style ingestion: push JSON transaction events."""
    try:
        res = IngestionService(session).ingest(EventSource(list(body.events), "api"))
    except (SourceError, NormalisationError, EventValidationError) as e:
        raise HTTPException(422, str(e))
    if res.accepted == 0 and not res.duplicates:
        raise HTTPException(422, "No events could be processed: " + "; ".join(sorted({r["reason"] for r in res.rejected})[:3]))
    out = res.summary()
    out["transactions"] = [txn_to_dict(t, detail=True) for t in res.transactions[:50]]
    return out


@router.delete("/data")
def delete_data(session: Session = Depends(get_session)):
    repo.clear_transactions(session)
    return {"status": "cleared"}


# --------------------------------------------------------------- real-time demo
def _simulate(session: Session, event: Dict[str, Any], source: str) -> Dict[str, Any]:
    event = dict(event)
    event.setdefault("id", f"sim-{uuid.uuid4().hex[:12]}")  # every simulated event is unique
    try:
        res = IngestionService(session).ingest_event(event, source)
    except (NormalisationError, EventValidationError) as e:
        raise HTTPException(422, str(e))
    if not res.transactions:
        raise HTTPException(422, "Transaction could not be processed: " + "; ".join(r["reason"] for r in res.rejected))
    out = _detail(session, res.transactions[0])
    out["pipeline"] = res.trace
    out["new_alerts"] = [alert_to_dict(a) for a in res.alerts]
    out["processing_ms"] = round(sum(x["ms"] for x in res.trace), 1)
    return out


@router.post("/transactions/simulate")
def simulate_transaction(body: schemas.SimulateRequest, session: Session = Depends(get_session)):
    """Push a new transaction through the full real-time pipeline and return its risk assessment."""
    try:
        ts = datetime.fromisoformat(body.datetime) if body.datetime else datetime.now().replace(microsecond=0)
    except ValueError:
        raise HTTPException(422, "Invalid datetime; use ISO format like 2026-11-14T02:30.")
    event = {
        "date": ts.strftime("%Y-%m-%d"), "time": ts.strftime("%H:%M:%S"), "merchant": body.merchant.strip(),
        "amount": body.amount, "direction": body.direction.title(), "category": body.category or "",
        "type": body.type or "", "location": body.location or "", "description": "Simulated transaction",
    }
    return _simulate(session, event, "simulated")


@router.post("/stream/next")
def stream_next(session: Session = Depends(get_session)):
    """Simulated live feed: generate and ingest the next synthetic transaction."""
    rows = repo.all_transactions(session)
    last = rows[-1].ts if rows else None
    src = SimulatedStreamSource(last, seed=None)
    return _simulate(session, src.next_event(), "simulated")


# --------------------------------------------------------------- transactions
def _merchant_context(session: Session, t: Transaction) -> Dict[str, Any]:
    rows = repo.all_transactions(session)
    same = [r for r in rows if r.merchant == t.merchant and r.id != t.id and r.direction == t.direction]
    prior = [r for r in same if (r.ts, r.id) < (t.ts, t.id)]
    near = [r for r in rows if r.id != t.id and abs((r.ts - t.ts).total_seconds()) <= 6 * 3600]
    return {
        "previous_count": len(prior),
        "average_amount": round(sum(r.amount for r in prior) / len(prior), 2) if prior else None,
        "first_seen": min((r.ts for r in same + [t]), default=t.ts).isoformat(),
        "last_seen_before": max((r.ts for r in prior), default=None).isoformat() if prior else None,
        "total_count": len(same) + 1,
        "nearby": [txn_to_dict(r) for r in sorted(near, key=lambda r: r.ts)[:8]],
    }


def _similar(session: Session, t: Transaction, limit: int = 5) -> List[Dict[str, Any]]:
    scored = []
    for r in repo.all_transactions(session):
        if r.id == t.id or r.direction != t.direction:
            continue
        pts = 0
        pts += 3 if r.merchant == t.merchant else 0
        pts += 2 if r.category == t.category else 0
        ratio = r.amount / t.amount if t.amount else 0
        pts += 2 if 0.5 <= ratio <= 2.0 else 0
        pts += 1 if (r.location and r.location == t.location) else 0
        if r.has_time and t.has_time and min(abs(r.ts.hour - t.ts.hour), 24 - abs(r.ts.hour - t.ts.hour)) <= 2:
            pts += 1
        if pts >= 4:
            scored.append((pts, r.ts, r))
    scored.sort(key=lambda x: (-x[0], -x[1].timestamp()))
    out = []
    for pts, _ts, r in scored[:limit]:
        d = txn_to_dict(r)
        d["similarity"] = pts
        out.append(d)
    return out


def _comparison(session: Session, t: Transaction) -> Optional[Dict[str, Any]]:
    """Behaviour comparison: this transaction vs the user's normal."""
    if t.direction != "debit" or not t.analysis:
        return None
    f = {x["key"]: x for x in t.analysis.get("factors", [])}
    prof = load_profile(session) or {}
    amt = f.get("amount", {}).get("detail", {})
    normal = amt.get("typical_amount") or prof.get("median_amount")
    rows = []
    if normal:
        dev = (t.amount / normal - 1) * 100
        basis = {"merchant": f"your usual spend at {t.merchant}", "category": f"your usual {t.category} transaction",
                 "global": "your normal transaction"}.get(amt.get("reference") or "global", "your normal transaction")
        rows.append({"label": "Transaction amount", "this": t.amount, "normal": normal, "unit": "inr", "deviation_pct": round(dev, 1), "basis": basis})
    th = prof.get("typical_hours")
    if th and t.has_time:
        h = t.ts.hour
        rows.append({"label": "Time of day", "this": h, "normal": f"{th['from']}:00–{th['to'] + 1}:00", "unit": "hour",
                     "deviation_pct": None, "outside": not (th["from"] <= h <= th["to"]) and t.txn_type not in ("Auto-debit", "Transfer", "Cheque")})
    cat = f.get("category", {}).get("detail", {})
    if "category_share" in cat:
        rows.append({"label": f"{t.category} share of your transactions", "this": round(cat["category_share"] * 100, 1), "normal": "regular ≥ 8%",
                     "unit": "pct", "deviation_pct": None})
    m = f.get("merchant", {}).get("detail", {})
    rows.append({"label": "Previous transactions with merchant", "this": m.get("previous_transactions", 0), "normal": "5+ = familiar", "unit": "count", "deviation_pct": None})
    top_loc = (prof.get("locations") or [{}])[0].get("location")
    if t.location and top_loc:
        rows.append({"label": "Location", "this": t.location, "normal": top_loc, "unit": "text", "deviation_pct": None, "outside": t.location != top_loc})
    return {"rows": rows, "pipeline_version": "2.0"}


def _detail(session: Session, t: Transaction) -> Dict[str, Any]:
    d = txn_to_dict(t, detail=True)
    d["comparison"] = _comparison(session, t)
    d["similar"] = _similar(session, t)
    d["merchant_context"] = _merchant_context(session, t)
    d["alert"] = alert_service.alert_payload(t) if t.risk_score >= 31 and t.direction == "debit" else None
    return d


@router.get("/transactions")
def list_transactions(
    q: Optional[str] = None, level: Optional[str] = None, status: Optional[str] = None, category: Optional[str] = None,
    direction: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
    sort: str = "date", order: str = "desc", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
    session: Session = Depends(get_session),
):
    stmt = select(Transaction).where(Transaction.user_id == config.DEFAULT_USER)
    if q:
        like = f"%{q.lower()}%"
        from sqlalchemy import func, or_

        stmt = stmt.where(or_(func.lower(Transaction.merchant).like(like), func.lower(Transaction.description).like(like)))
    if level:
        stmt = stmt.where(Transaction.risk_level.in_([x.strip().capitalize() for x in level.split(",")]))
    if status:
        stmt = stmt.where(Transaction.status.in_(status.split(",")))
    if category:
        stmt = stmt.where(Transaction.category == category)
    if direction in ("debit", "credit"):
        stmt = stmt.where(Transaction.direction == direction)
    try:
        if date_from:
            stmt = stmt.where(Transaction.ts >= datetime.fromisoformat(date_from))
        if date_to:
            stmt = stmt.where(Transaction.ts <= datetime.fromisoformat(date_to + "T23:59:59" if len(date_to) == 10 else date_to))
    except ValueError:
        raise HTTPException(422, "Invalid date filter")
    cols = {"date": Transaction.ts, "amount": Transaction.amount, "risk": Transaction.risk_score, "merchant": Transaction.merchant,
            "category": Transaction.category}
    col = cols.get(sort, Transaction.ts)
    stmt = stmt.order_by(col.desc() if order == "desc" else col.asc(), Transaction.id.desc())
    rows = list(session.scalars(stmt))
    total = len(rows)
    start = (page - 1) * page_size
    return {"total": total, "page": page, "page_size": page_size,
            "items": [txn_to_dict(r) for r in rows[start:start + page_size]]}


@router.get("/transactions/meta")
def transactions_meta(session: Session = Depends(get_session)):
    rows = repo.all_transactions(session)
    return {"categories": sorted({r.category for r in rows}), "count": len(rows)}


@router.get("/transactions/{txn_id}")
def get_transaction(txn_id: int, session: Session = Depends(get_session)):
    t = session.get(Transaction, txn_id)
    if not t or t.user_id != config.DEFAULT_USER:
        raise HTTPException(404, "Transaction not found")
    return _detail(session, t)


@router.post("/transactions/{txn_id}/feedback")
def post_feedback(txn_id: int, body: schemas.FeedbackRequest, session: Session = Depends(get_session)):
    try:
        res = apply_feedback(session, txn_id, body.action)
    except FeedbackError as e:
        raise HTTPException(422, str(e))
    except LookupError:
        raise HTTPException(404, "Transaction not found")
    t = session.get(Transaction, txn_id)
    res["transaction"] = _detail(session, t)
    return res


# ------------------------------------------------------------ insights
@router.get("/alerts")
def get_alerts(session: Session = Depends(get_session)):
    rows = alert_service.open_alerts(session)
    patterns = open_pattern_alerts(session)
    return {"count": len(rows), "items": [alert_service.alert_payload(t) for t in rows],
            "pattern_count": len(patterns), "patterns": [alert_to_dict(a) for a in patterns]}


@router.post("/alerts/{alert_id}/dismiss")
def dismiss_alert(alert_id: int, session: Session = Depends(get_session)):
    if not AlertEngine(session).dismiss(alert_id):
        raise HTTPException(404, "Alert not found")
    return {"status": "dismissed"}


@router.get("/monitoring")
def monitoring(session: Session = Depends(get_session)):
    return monitoring_report(session)


@router.get("/network")
def network(session: Session = Depends(get_session)):
    return analyse_network(repo.all_transactions(session))


@router.get("/financial-health")
def health_score(month: Optional[str] = None, session: Session = Depends(get_session)):
    df = repo.transactions_df(session)
    from ..services.dashboard import recurring_payments
    rec = recurring_payments(df[df["direction"] == "debit"], df["ts"].max()) if not df.empty else []
    return financial_health(df, rec, month)


@router.get("/dashboard")
def dashboard(month: Optional[str] = None, session: Session = Depends(get_session)):
    return build_dashboard(session, month)


@router.get("/profile")
def profile(session: Session = Depends(get_session)):
    """The learned behavioural baseline."""
    cfg = repo.load_scoring_config(session)
    engine = RiskEngine(cfg)
    rows = repo.all_transactions(session)
    if not rows:
        return {"ready": False, "n_transactions": 0}
    prof = build_profile(engine, rows)  # always reflects the latest feedback
    out = prof.summary()
    stored = load_profile(session)
    out["persisted_at"] = stored["updated_at"] if stored else None
    out["feedback_events"] = {
        "trusted": len(prof.merch_user_trusted), "watched": len(prof.merch_reported),
    }
    return out


@router.post("/assistant")
def assistant(body: schemas.AssistantRequest, session: Session = Depends(get_session)):
    return answer_question(session, body.question)


@router.get("/assistant/suggestions")
def assistant_suggestions():
    return {"suggestions": SUGGESTIONS}


# ------------------------------------------------------------ configuration
def _methodology(cfg: Dict[str, Any]) -> Dict[str, Any]:
    w = normalise_weights(cfg["weights"])
    return {
        "weights": {k: round(w[k], 4) for k in COMPONENTS},
        "components": [{"key": k, "label": COMPONENT_LABELS[k], "description": COMPONENT_DESCRIPTIONS[k], "weight": round(w[k], 4)} for k in COMPONENTS],
        "curve_exponent": cfg["curve_exponent"], "alert_threshold": cfg["alert_threshold"], "ml_blend": cfg["ml_blend"],
        "ml_enabled": cfg["ml_enabled"], "min_history": cfg["min_history"], "floors": cfg.get("floors", {}),
        "levels": [{"level": "Low", "range": "0–30"}, {"level": "Medium", "range": "31–60"},
                   {"level": "High", "range": "61–80"}, {"level": "Critical", "range": "81–100"}],
        "defaults": {k: config.DEFAULT_SCORING["weights"][k] for k in COMPONENTS},
    }


@router.get("/config/scoring")
def get_scoring(session: Session = Depends(get_session)):
    return _methodology(repo.load_scoring_config(session))


@router.put("/config/scoring")
def update_scoring(body: schemas.ScoringUpdate, session: Session = Depends(get_session)):
    cfg = repo.load_scoring_config(session)
    if body.weights is not None:
        unknown = set(body.weights) - set(COMPONENTS)
        if unknown:
            raise HTTPException(422, f"Unknown weight(s): {sorted(unknown)}")
        if any(v < 0 for v in body.weights.values()):
            raise HTTPException(422, "Weights must be non-negative.")
        merged = {**cfg["weights"], **body.weights}
        try:
            normalise_weights(merged)
        except ValueError as e:
            raise HTTPException(422, str(e))
        cfg["weights"] = merged
    for k in ("curve_exponent", "alert_threshold", "ml_blend", "ml_enabled"):
        v = getattr(body, k)
        if v is not None:
            cfg[k] = v
    repo.set_setting(session, "scoring", cfg)
    n = RiskPipeline(session).rescore_all()
    out = _methodology(repo.load_scoring_config(session))
    out["rescored"] = n
    return out


@router.delete("/config/scoring")
def reset_scoring(session: Session = Depends(get_session)):
    repo.set_setting(session, "scoring", config.default_scoring())
    n = RiskPipeline(session).rescore_all()
    out = _methodology(config.default_scoring())
    out["rescored"] = n
    return out


@router.get("/ml/status")
def ml_status(session: Session = Depends(get_session)):
    rows = repo.all_transactions(session)
    labels = pd.Series([1 if r.feedback == "not_recognised" else 0 for r in rows if r.feedback in ("this_was_me", "not_recognised")], dtype=int)
    return {
        "primary": "Rule-based behavioural baseline (robust z-score, percentiles, rolling windows)",
        "unsupervised": {"model": "IsolationForest", "enabled": repo.load_scoring_config(session)["ml_enabled"],
                         "trained_on_debits": sum(1 for r in rows if r.direction == "debit"),
                         "note": "Supplementary: can raise a score modestly, never lowers it."},
        "supervised": {"model": "XGBoost / RandomForest", **SupervisedFraudModel.status(labels),
                       "note": "Only used when labelled data exists; personal CSVs have no fraud labels."},
    }
