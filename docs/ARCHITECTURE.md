# Architecture

## 1. The pipeline

```
 Transaction Source        CSV upload · API/webhook events · simulated stream  (· Kafka/bank aggregator later)
        │  raw dict records
        ▼
 Transaction Ingestion     ingestion/service.py     idempotent (dedupe keys), batch report, audit row
        ▼
 Normalisation             ingestion/normaliser.py  column mapping, amounts, dates, Dr/Cr, merchant clean-up
        │                  ingestion/categorizer.py rule-based category + payment type
        ▼
 Database                  db/models.py             transactions are persisted *before* scoring
        ▼
 Feature Engineering       features/engineering.py  point-in-time features for the ML layer
        ▼
 Behavioural Engine        detection/profile.py     incremental personal baseline (no look-ahead)
        ▼                  detection/signals.py     six explainable signals
 Risk Engine               detection/engine.py      weights → calibrated 0–100 score + explanation
        ▼                  ml/isolation_forest.py   supplementary unsupervised outlier score
 Alert Service             services/alerts.py       status = needs_review, alert card, wording
        ▼
 Database (scores, reasons, status) → API (api/routes.py) → Dashboard (frontend/)
```

Everything after "Transaction Source" is identical for every source — that is what makes the real-time upgrade cheap.

## 2. Two scoring paths, one engine

| Path | Trigger | Code | Cost |
|---|---|---|---|
| **Batch** | CSV upload, user feedback, weight change | `RiskPipeline.rescore_all()` → `run_history()` | one chronological pass, O(n) |
| **Real-time** | `POST /api/transactions/simulate`, `/api/ingest/events`, `/api/stream/next` (≤5 events, in time order) | `RiskPipeline.score_incoming()` | rebuilds the profile from stored rows, scores 1 txn |

Both call `RiskEngine.assess(profile, txn)`. The batch pass feeds the profile one transaction at a time *after* scoring it,
so every transaction is judged only against what was known before it happened (no leakage, same semantics as live traffic).
Out-of-order events (timestamp older than the newest stored row) automatically fall back to the full pass so history stays consistent.

## 3. Connecting a real transaction feed later

Implement `TransactionSource` (`ingestion/sources.py`) — one method, `records()`, yielding dicts with any of the supported
column names — and hand it to `IngestionService.ingest(source)`. Concretely:

* **API / webhook** — already there: `POST /api/ingest/events {"events":[{date,time,merchant,amount,direction,…,id}]}`.
  Provide an `id` for idempotency (a retried webhook is skipped via `dedupe_key`). Add signature verification in the route.
* **Streaming (Kafka/SQS/Pub-Sub)** — a consumer loop that batches events into `EventSource` and calls `ingest()`.
* **Bank aggregator (Account Aggregator / Plaid-style)** — a source that pages the provider API. Tokens belong in the
  deployment's secret store, never in this app's database.

To scale beyond one process: move `RiskPipeline.score_incoming` behind a queue worker and persist the profile snapshot
(`BehaviouralProfile` is plain Python state) per user instead of rebuilding it per event.

## 4. Module responsibilities

| Package | Responsibility | Depends on |
|---|---|---|
| `api/` | validation, HTTP status codes, response shaping | services, db |
| `ingestion/` | getting messy rows into `NormalisedTransaction` | domain |
| `features/` | vectorised, leak-free feature frames | pandas |
| `detection/` | **pure** behavioural + risk logic (no DB, no HTTP) | domain, numpy |
| `ml/` | Isolation Forest, optional supervised model | scikit-learn |
| `services/` | orchestration (pipeline), dashboard aggregates, assistant, feedback | all of the above |
| `db/` | ORM models and every SQL statement | SQLAlchemy |

`detection/` has no I/O, which is why it is unit-tested with hand-built profiles and is reusable in a streaming worker.

## 5. Data model (`db/models.py`)

* `transactions` — facts (`ts, merchant, amount>0, direction, txn_type, category, location, description`), provenance
  (`source, dedupe_key, external_id`), derived assessment (`risk_score, risk_level, ml_score, confidence, analysis JSON`),
  and review state (`status, feedback, feedback_at`). `analysis` stores the full explanation so history is auditable.
* `feedback_events` — append-only audit of "This was me" / "I don't recognise this" / "Review later".
* `ingestion_batches` — what was uploaded, accepted, rejected, deduplicated.
* `settings` — JSON scoring configuration (weights, curve, thresholds).

No credential, card-number, PIN or token column exists. SQLite is used by default; set `PFAI_DATABASE_URL` for PostgreSQL
(only portable types — `JSON`, `Float`, `DateTime` — are used).

Statuses: `clear` · `needs_review` (score ≥ alert threshold, default 61) · `verified` · `reported` · `review_later`.

## 6. Feedback loop

`apply_feedback()` stores the decision, then re-runs the chronological pass:

* **This was me** → the transaction is *trusted*: it joins the baseline statistics and its merchant is added to the user's
  trusted merchants (novelty → 0). Later transactions of that kind score lower. (Demonstrated by a test: 63 → 29.)
* **I don't recognise this** → excluded from the baseline, merchant put on a watch list (novelty = 1, reason shown).
* **Review later** → stays in the queue; not counted as normal.

## 7. Frontend

Vite + React + TypeScript. `lib/api.ts` is the only place that talks HTTP (Vite proxies `/api` → `:8000`;
in production FastAPI serves `frontend/dist`). Global UI state (refresh counter, drawer, modals, toasts) is in `context.tsx`;
every page refetches when `refreshKey` changes, so a simulated transaction or feedback click updates the whole app.

## 8. Testing strategy

`backend/tests` (200+ tests, ~80 s): unit tests for parsing/normalisation/features/signals, scenario tests that run the
sample dataset end-to-end and assert the injected anomalies are caught *and* that ordinary behaviour stays quiet,
and API tests via FastAPI's `TestClient` against an isolated temp database per test.


---

# V2 additions

## 9. Real-time event pipeline

```
Transaction Event ─▶ Validation ─▶ Normalisation ─▶ Feature Engineering ─▶ Behavioural Analysis ─▶ Risk Engine ─▶ Risk Score ─▶ Alert Engine ─▶ Dashboard
                     validation.py  normaliser.py    features/ + ML          profile.py             signals.py     engine.py      alert_engine.py   frontend
```

`RiskPipeline.score_incoming` records a trace `{stage, ms, detail}` per stage; `IngestionService` prepends Validation and Normalisation.
The trace is returned by `/api/transactions/simulate` and `/api/stream/next` (`pipeline`, `processing_ms`, `new_alerts`) and rendered in the UI, which is
what makes the simulated feed look like a real integration. `EngineRun` rows (latency, volume, alerts) feed model monitoring.

**Security stage.** `validate_event` rejects events whose keys look like credentials (`password, pin, upi pin, cvv, otp, token, card number …`);
`normalise_batch` applies the same check to CSV headers. Refusal is a 422, never a silent drop.

## 10. Alert engine (`services/alert_engine.py`)

| Alert kind | Created when | Key | Lifecycle |
|---|---|---|---|
| `transaction` | debit scores ≥ alert threshold (High/Critical) | `txn:{id}` | open → resolved on feedback (*This was me* / *I don't recognise this*); *Review later* keeps it open |
| `pattern` | `detect_patterns()` finds a multi-transaction behaviour | `pat:{pattern}:{anchor}` | open → dismissed by the user; an evolving cluster updates the same alert |

`sync_all()` rebuilds alerts after a full re-score while preserving resolved/dismissed decisions and deleting open alerts that no longer apply.

## 11. Pattern detection (`detection/patterns.py`)

Evaluated after each transaction is scored and *before* it joins the profile, against the user's own baseline:
`RAPID_TRANSACTIONS` (cluster of ≤15-minute gaps beyond the user's normal burst), `SPENDING_BURST` (≥3 non-routine debits in 24 h totalling ≥3× the heaviest typical day),
`NEW_MERCHANT_BURST` (≥4 never-seen merchants in 6 h, or ≥3 with an unfamiliar location), `CATEGORY_SHIFT` (7-day category spend ≥5× its weekly norm *and* >1.5× its heaviest prior week),
`DUPLICATE_CHARGES` (same merchant, ±2 % amount, ≤2 h). Recurring fixed payments (rent, SIPs, subscriptions) are excluded from burst totals. Patterns need a trained baseline (≥25 debits).

## 12. Persistence added in V2 (`db/models.py`, `db/migrations.py`)

`alerts`, `behavioural_profiles` (JSON snapshot refreshed after every batch re-score and every real-time event), `subscriptions` (recurring-payment detections incl. price-change %),
`engine_runs`. Existing tables are unchanged, so V1 databases upgrade in place; `run_migrations` applies ordered, idempotent steps recorded in `schema_migrations`.

## 13. Network layer (`network/graph.py`)

`User → Counterparty → Location` DiGraph. Reports top counterparties (weighted degree), repeated transfers, round-trips (`User→X→User`), new payees receiving unusually large transfers and
location hubs. The data model has no account identifiers, so multi-hop cycle/mule detection is a documented extension point (`nx.simple_cycles`) rather than a claim.

## 14. Financial health vs fraud risk

`services/health.py` produces a 0–100 *Financial Health Score* from savings rate (30 %), cash-flow consistency (15 %), spending stability (20 %), recurring-expense burden (15 %) and unusual spending (20 %),
using the last ≤3 complete months. It is deliberately independent of the transaction risk score.

## 15. Monitoring (`services/monitoring.py`)

Transactions processed, alerts (by kind/status), high-risk %, mean/median/p95 score, level distribution and histogram, feedback quality (false-positive feedback = *This was me* on a High/Critical alert; confirmed
suspicious; precision), real-time latency, last batch run, weekly average risk (drift check).
